import logging
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import urlsplit

from django.conf import settings
from django.db import IntegrityError, connections, transaction
from django.db.models import F, Q
from django.utils import timezone

from gtm.clock import now
from gtm.crm.models import Campaign, Prospect
from gtm.intake import digest, evaluate, serialize_intake
from gtm.models import (
    Company,
    CompanyAlias,
    Evidence,
    Offer,
    OfferAssignment,
    Screening,
    SourceRun,
    Suppression,
)

from . import ai
from .imports import stage
from .models import Candidate, Config, Decision, Release
from .sites import Reader, Stop

ACTIVE = ["screening", "retry", "refresh", "imported"]
FRESH = timedelta(days=7)


def config():
    return Config.objects.get_or_create(mode=settings.DRUPAL_MODE)[0]


def candidates():
    return Candidate.objects.filter(batch__mode=settings.DRUPAL_MODE)


def domains(c):
    return sorted(
        {urlsplit(url).hostname.removeprefix("www.") for url in [c.url, c.final] if url}
    )


def check_identity(c):
    hosts = domains(c)
    keys = {key for h in hosts for key in (h, "domain:" + h, "www." + h, h + ".")}
    if c.identity:
        keys.add("drupal:" + c.identity)
    if Suppression.objects.filter(scope="company", key__in=keys).exists():
        raise Stop("Permanently suppressed", "excluded")
    matches = Company.objects.filter(
        Q(identity_key__in=keys) | Q(aliases__key__in=keys) | Q(domain__in=keys)
    ).distinct()
    if matches.exists():
        raise Stop("Already in Calibre", "excluded")
    for h in hosts:
        if Prospect.objects.filter(
            website__iregex=rf"^(https?://)?(www\.)?{re.escape(h)}\.?(:[0-9]+)?([/?#]|$)"
        ).exists():
            raise Stop("Existing CRM company", "excluded")
    if c.identity and (
        Company.objects.filter(name__iexact=c.name, country=c.country).exists()
        or Prospect.objects.filter(unresolved_company_name__iexact=c.name).exists()
    ):
        raise Stop("Review possible existing organization with another domain")


@transaction.atomic
def claim(limit):
    cfg = Config.objects.select_for_update().get(pk=settings.DRUPAL_MODE)
    if cfg.paused:
        return []
    clock = timezone.now()
    pool = candidates().filter(batch__cancelled=False)
    remaining = min(
        limit, cfg.concurrency - pool.filter(status="screening", due__gt=clock).count()
    )
    if remaining <= 0:
        return []
    jobs = list(
        pool.filter(status__in=ACTIVE)
        .filter(Q(due=None) | Q(due__lte=clock))
        .select_for_update(of=("self",), skip_locked=True)
        .order_by(F("qualified").asc(nulls_last=True), "created_at", "pk")[:remaining]
    )
    for c in jobs:
        c.status = "screening"
        c.lease = uuid.uuid4()
        c.due = clock + timedelta(minutes=10)
        c.version += 1
    Candidate.objects.bulk_update(jobs, ["status", "lease", "due", "version"])
    return jobs


def manual(c, at):
    values = {}
    for r in c.review_set.filter(action="correct").order_by("created_at"):
        if r.evidence["observed"] >= (at - FRESH).date().isoformat():
            values.update(r.evidence)
    return values


def classify(c, cfg, e, at):
    c.identity = ""
    check_identity(c)
    corrections = manual(c, at)
    e["manual"] = corrections
    pages = Reader(c, cfg).collect(e, corrections.get("property"))
    c.final = e["url"]
    if c.final != c.url:
        check_identity(c)
    assessment = ai.assess(c, cfg, pages, at)
    e["assessment"] = str(assessment.pk)
    r = assessment.result
    c.name = (corrections.get("name") or r.get("name") or "").strip()[:160]
    country = corrections.get("country") or r.get("country") or ""
    c.country = (
        country
        if re.fullmatch("[A-Z]{2}", country) and country not in ("XX", "ZZ", "UK")
        else ""
    )
    if r.get("conflict"):
        raise Stop("Conflicting organizational evidence")
    if r.get("formal_bid"):
        raise Stop("Formal bid. Use the buyer’s submission route.", "excluded")
    facts = {
        "country": c.country,
        "offers": {
            "drupal": dict(
                live=True,
                drupal7=True,
                organization=r.get("organization"),
                substantial=r.get("substantial"),
            )
        },
    }
    e["facts"] = facts
    result = e["result"] = evaluate(SimpleNamespace(facts=facts, pk=assessment.pk))[
        "drupal"
    ]
    if result["status"] == "fail":
        fields = [k for k, v in result["checks"].items() if v["status"] == "fail"]
        raise Stop("Failed " + ", ".join(fields), "rejected")
    if not c.name or result["status"] != "pass":
        raise Stop("Verify operator, headquarters or website content")
    c.identity = digest([cfg.mode, c.country, re.sub(r"\W+", "", c.name.casefold())])
    check_identity(c)
    return "qualified", "Verified Drupal 7 organization"


def record(c, status, reason, e):
    Decision.objects.create(
        candidate=c,
        attempt=c.lease,
        status=status,
        reason=reason,
        evidence=e,
        assessment_id=e.get("assessment"),
    )
    c.status = status
    c.reason = reason
    c.version += 1
    c.lease = None
    c.save()


def process(c, cfg, at):
    evidence = {"submitted": c.url}
    delay = 0
    try:
        status, reason = classify(c, cfg, evidence, at)
    except Stop as exc:
        status, reason, delay = exc.status, str(exc), exc.delay
    except (ValueError, UnicodeError, AssertionError):
        status, reason = "review", "Invalid website content or URL"
    except Exception:
        logging.getLogger(__name__).exception("Drupal job %s", c.pk)
        status, reason = "review", "Unexpected screening error. Check worker log."
    with transaction.atomic():
        current = Candidate.objects.select_for_update().get(pk=c.pk)
        if current.lease != c.lease or current.batch_id != c.batch_id:
            return
        c.due = None
        c.final = evidence.get("url", c.final)
        if status == "retry":
            if c.failures >= 3:
                status = "review"
            else:
                c.due = timezone.now() + timedelta(
                    seconds=max(delay, [900, 7200, 86400][c.failures])
                )
                c.failures += 1
        if status == "qualified":
            c.qualified = c.qualified or at
            c.checked = at
        record(c, status, reason, evidence)


def threaded(c, cfg, at):
    try:
        process(c, cfg, at)
    finally:
        connections.close_all()


def publish(c, day):
    decision = c.decision_set.latest("created_at")
    facts = decision.evidence["facts"]
    company = Company.objects.create(
        identity_key="drupal:" + c.identity,
        name=c.name,
        domain=urlsplit(c.final).hostname.removeprefix("www."),
        country=c.country,
        hq_verified=True,
    )
    for host in domains(c):
        CompanyAlias.objects.create(company=company, key=host)
    source = SourceRun.objects.create(
        key="drupal:" + str(decision.id),
        source="Drupal 7 CSV",
        content_hash=digest(decision.evidence),
        row_count=1,
    )
    evidence = Evidence.objects.create(
        company=company,
        source_run=source,
        url=c.final,
        observed_at=c.checked,
        content_hash=source.content_hash,
        facts={
            **facts,
            "property_id": str(c.pk),
            "decision": str(decision.pk),
            "markers": decision.evidence["markers"],
            "assessment": decision.assessment.result,
        },
        excerpt=decision.assessment.result.get("reason") or c.reason,
    )
    screen = Screening.objects.create(
        company=company,
        evidence=evidence,
        version=decision.version,
        input_hash=source.content_hash,
        reason="drupal",
        results=evaluate(evidence),
    )
    if screen.results["drupal"]["status"] != "pass":
        raise ValueError("Drupal evidence no longer passes")
    OfferAssignment.objects.create(
        company=company,
        offer=Offer.DRUPAL,
        screening=screen,
        reason="Drupal 7 screening",
        campaign_version=decision.version,
    )
    Prospect.objects.create(
        company=company,
        from_company_intake=True,
        website=c.final,
        country=c.country,
        status="New",
        software="Drupal 7",
        date_added=day,
        campaign_ref=Campaign.objects.get(built_in_offer=Offer.DRUPAL),
    )
    Release.objects.create(
        company=company,
        candidate=c,
        identity=c.identity,
        day=day,
        slot=Release.objects.filter(day=day).count() + 1,
    )
    record(c, "released", "Registered in Main CRM", {"company": str(company.pk)})


@transaction.atomic
def release(at, manual_run=False):
    local = at.astimezone(ai.CET)
    day = local.date()
    cfg = Config.objects.select_for_update().get(pk=settings.DRUPAL_MODE)
    if (
        local.weekday() > 4
        or cfg.paused
        or not (
            manual_run or cfg.requested == day or cfg.scheduled and local.hour >= 10
        )
    ):
        return 0
    serialize_intake()
    available = 10 - Release.objects.filter(day=day).count()
    if available <= 0:
        return 0
    pool = candidates().filter(batch__cancelled=False)
    # Initial processing of every imported row must finish before its batch can release.
    unfinished = pool.filter(
        status__in=["imported", "screening", "budget"], qualified=None
    ).values("batch_id")
    waiting = pool.filter(
        status__in=["refresh", "screening"], qualified__isnull=False
    ).count()
    count = 0
    for c in (
        pool.exclude(batch_id__in=unfinished)
        .filter(status="qualified", batch__processed=F("batch__total"))
        .select_for_update(of=("self",))
        .order_by("qualified", "created_at", "pk")[:100]
    ):
        if count + waiting >= available:
            break
        try:
            check_identity(c)
        except Stop as exc:
            record(c, exc.status, str(exc), {})
            continue
        if c.checked < at - FRESH:
            record(c, "refresh", "Refresh seven-day evidence", {})
            waiting += 1
        else:
            try:
                with transaction.atomic():
                    publish(c, day)
            except IntegrityError:
                c.refresh_from_db()
                record(c, "review", "Conflicting CRM identity or release", {})
            else:
                count += 1
    return count


def drain(limit=80):
    cfg = config()
    if cfg.paused:
        return
    if cfg.mode == "controlled" and settings.CALIBRE_PREVIEW_TIME:
        raise RuntimeError("Controlled Drupal screening requires the real clock.")
    stage()
    at = now()
    release(at)
    with ThreadPoolExecutor(max_workers=cfg.concurrency) as executor:
        while limit > 0:
            jobs = claim(limit)
            if not jobs:
                break
            cfg = config()
            list(executor.map(threaded, jobs, [cfg] * len(jobs), [now()] * len(jobs)))
            limit -= len(jobs)
    release(now())
