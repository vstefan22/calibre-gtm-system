import hashlib
import json
from datetime import date, timedelta
from random import SystemRandom

from django.db import connection, transaction
from django.db.models import Q

from .calendar import shift_months
from .models import (
    Company, CompanyAlias, Contact, Evidence, ExperimentPair, Offer, OfferAssignment,
    RosterSlot, Screening, SourceRun,
)

VERSION = "preview-3"
MARKETS = {"US", "GB", "CA", "AU"}
Result = Screening.Result
BASICS = {
    "market": "The company headquarters is in the United States, United Kingdom, Canada or Australia.",
}
RULES = {
    Offer.FIT: {
        "named_tool": "Apollo identifies the SaaS tool by name for this company.",
        "footprint": (
            "The evidence records a company-specific indicator of spending on the tool or workflow, "
            "such as a documented paid plan, paid seat count or contract value."
        ),
        "workflow": "The evidence names a workflow the company uses that could be investigated for custom replacement.",
        "owner": "The evidence identifies the person or role responsible for that workflow.",
    },
    Offer.PREBUILT: {
        "named_product": "The evidence identifies the target SaaS product by name for this company.",
    },
    Offer.ADOBE: {
        "live": "The storefront is publicly reachable and operating at the observed URL.",
        "operator": "The evidence identifies the company operating that storefront.",
        "adobe": "The evidence identifies the storefront edition as Adobe Commerce.",
    },
    Offer.DRUPAL: {
        "live": "The evidence verifies the live production site or subsite at the final URL after redirects.",
        "drupal7": "A direct marker or current owner documentation identifies Drupal 7 on that exact site or subsite.",
        "organization": "The site belongs to a business or organization.",
        "substantial": "The site contains substantive information beyond a placeholder or contact details.",
    },
    Offer.RESCUE: {
        "product": "The publisher operates a live software product outside the Shopify app ecosystem.",
        "operator": "The evidence identifies the company publishing that specific product.",
        "footprint": (
            "The evidence records a commercial signal tied to the product, such as paid plans, "
            "paying customers or a paid contract."
        ),
        "owner": "The evidence identifies a potential buyer for the affected product, such as the founder or product lead.",
        "impact": "The reported failure affects a core product workflow and identifies what users could not do.",
        "current": "At least one concrete failure was reported in the 90 days through the evidence date.",
        "persistent": (
            "The aggregate rating is 3.7 or lower. Bugs appear in at least 30% of deduplicated written "
            "1–3-star reviews with complete coverage for the measured window. Concrete failures were "
            "reported on at least two distinct dates in the last 12 calendar months, including at least "
            "one date in the last six calendar months."
        ),
    },
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def serialize_intake():
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [610721])


def rescue_signals(facts, observed_at):
    # The fixture contract supplies deduplicated reviews and concrete failure dates only.
    reports = {date.fromisoformat(value) for value in facts.get("failure_dates", [])}
    today = observed_at.date()
    current = any(today - timedelta(days=90) <= report <= today for report in reports)
    recent_reports = {report for report in reports if shift_months(today, -12) <= report <= today}
    total = facts.get("low_reviews")
    bugs = facts.get("bug_reviews")
    rating = facts.get("rating")
    full = facts.get("review_coverage") == "full" and total and rating is not None and bugs is not None
    persistent = None
    if full:
        persistent = (
            rating <= 3.7 and 0 <= bugs <= total and 10 * bugs >= 3 * total
            and len(recent_reports) >= 2 and max(recent_reports) >= shift_months(today, -6)
        )
    return {"current": current, "persistent": persistent}


def evaluate(evidence):
    facts = evidence.facts
    common = {"market": facts["country"] in MARKETS if facts["country"] else None}
    lanes = facts["offers"]
    results = {}
    applicable = set(lanes)
    if applicable & {Offer.FIT, Offer.PREBUILT}:
        applicable.update({Offer.FIT, Offer.PREBUILT})
    for offer in sorted(applicable):
        observations = {**common, **lanes.get(offer, {})}
        if offer == Offer.RESCUE:
            observations.update(rescue_signals(observations, evidence.observed_at))
        checks = {}
        for key, label in (BASICS | RULES[offer]).items():
            value = observations.get(key)
            status = {True: Result.PASS, False: Result.FAIL, "conflict": Result.CONFLICT}.get(value, Result.UNKNOWN)
            checks[key] = {"status": status, "label": label, "evidence": str(evidence.pk)}
        statuses = {check["status"] for check in checks.values()}
        if Result.CONFLICT in statuses:
            status = Result.CONFLICT
        elif offer == Offer.RESCUE and (
            all(checks[key]["status"] == Result.PASS for key in ("market", "product", "operator", "footprint", "owner", "impact"))
            and ((checks["current"]["status"] == Result.PASS) != (checks["persistent"]["status"] == Result.PASS))
        ):
            status = Result.UNKNOWN
        elif Result.FAIL in statuses:
            status = Result.FAIL
        elif Result.UNKNOWN in statuses:
            status = Result.UNKNOWN
        else:
            status = Result.PASS
        results[offer] = {"status": status, "checks": checks}
    return results


def screen(evidence, reason="import", round_number=0):
    return Screening.objects.get_or_create(
        company=evidence.company, version=VERSION, input_hash=evidence.content_hash,
        reason=reason, round=round_number, defaults={"evidence": evidence, "results": evaluate(evidence)},
    )[0]


CURRENT_SCREEN_ORDER = ("-evidence__observed_at", "-created_at")


def current_import_screens():
    return Screening.objects.filter(Q(reason="import", version=VERSION) | Q(reason="drupal"))


def latest_screen(company):
    return Screening.objects.filter(company=company).filter(
        Q(reason="import", version=VERSION) | Q(reason__in=["apollo_saas", "drupal"]),
    ).select_related("evidence").order_by(*CURRENT_SCREEN_ORDER).first()


def latest_evidence(company):
    return company.evidence.order_by("-observed_at", "-created_at").first()


def preview_route(screening):
    statuses = {offer: data["status"] for offer, data in screening.results.items()}
    if any(status in (Result.UNKNOWN, Result.CONFLICT) for status in statuses.values()):
        return []
    if screening.evidence.facts.get("formal_bid"):
        return []
    return sorted(offer for offer, status in statuses.items() if status == Result.PASS)


def allocate():
    pending = []
    companies = Company.objects.filter(assignment__isnull=True).order_by("created_at", "identity_key")
    for company in companies:
        screening = latest_screen(company)
        if not screening:
            continue
        offers = preview_route(screening)
        if len(offers) == 1:
            OfferAssignment.objects.create(company=company, screening=screening, offer=offers[0], reason="Single settled offer")
        elif offers == [Offer.FIT, Offer.PREBUILT]:
            pending.append((company, screening))
    for index in range(0, len(pending) - 1, 2):
        members = pending[index:index + 2]
        SystemRandom().shuffle(members)
        pair = ExperimentPair.objects.create()
        for (company, screening), offer in zip(members, (Offer.FIT, Offer.PREBUILT), strict=True):
            OfferAssignment.objects.create(
                company=company, screening=screening, offer=offer, pair=pair, reason="Balanced SaaS experiment pair",
            )


@transaction.atomic
def rescreen_existing():
    """Evaluate the latest stored observations under the current rules."""
    serialize_intake()
    for company in Company.objects.select_for_update().order_by("pk"):
        evidence = latest_evidence(company)
        if evidence and evidence.source_run.source not in {"Apollo Companies", "Simulated Apollo Companies", "Drupal 7 CSV"}:
            screen(evidence)
    allocate()


@transaction.atomic
def import_batch(rows, observed_at, batch_key):
    from .clock import now
    from .crm.intake import register_company_lead

    serialize_intake()
    entered_at = now()
    batch_hash = digest(rows)
    source, created = SourceRun.objects.get_or_create(
        key=batch_key, defaults={"source": "Synthetic fixture", "content_hash": batch_hash, "row_count": len(rows)},
    )
    if not created:
        if source.content_hash != batch_hash:
            raise ValueError("This batch key already identifies different source content.")
        return source
    for row in rows:
        identity_key = row["identity_key"]
        alias = CompanyAlias.objects.filter(key=identity_key).select_related("company").first()
        domain = row["domain"].lower().rstrip(".")
        if not domain.endswith(".example"):
            raise ValueError("Preview fixtures require reserved .example domains.")
        facts = row["facts"]
        company = alias.company if alias else Company.objects.get_or_create(
            identity_key=identity_key, defaults={"name": row["name"], "domain": domain},
        )[0]
        company = Company.objects.select_for_update().get(pk=company.pk)
        CompanyAlias.objects.get_or_create(key=company.identity_key, defaults={"company": company})
        for alias_key in row.get("aliases", []):
            matched, _ = CompanyAlias.objects.get_or_create(key=alias_key, defaults={"company": company})
            if matched.company_id != company.pk:
                raise ValueError(f"Unresolved company alias: {alias_key}")
        prior = latest_evidence(company)
        evidence, _ = Evidence.objects.get_or_create(
            company=company, content_hash=digest([row["url"], row["excerpt"], facts, observed_at.isoformat()]),
            defaults={
                "source_run": source, "url": row["url"], "observed_at": observed_at,
                "facts": facts, "excerpt": row["excerpt"],
            },
        )
        screen(evidence)
        if not prior or observed_at >= prior.observed_at:
            company.country = facts.get("country") or ""
            company.hq_verified = facts.get("hq_verified") is True
            company.save(update_fields=["country", "hq_verified"])
            if "roster" in row:
                refresh_roster(company, row["roster"], observed_at)
        register_company_lead(company, entered_at)
    allocate()
    return source


def refresh_roster(company, roster, observed_at):
    identities = [member["person_key"] for member in roster]
    ranks = [member["rank"] for member in roster]
    if len(set(identities)) != len(identities) or len(set(ranks)) != len(ranks):
        raise ValueError("Roster ranks and people must be distinct.")
    active = company.roster.filter(ended_at__isnull=True)
    desired = {(member["person_key"], member["rank"]) for member in roster}
    for slot in active.select_related("contact"):
        if (slot.contact.person_key, slot.rank) not in desired:
            slot.ended_at = observed_at
            slot.save(update_fields=["ended_at"])
    for member in roster:
        data = dict(member)
        person_key = data.pop("person_key")
        rank = data.pop("rank")
        role = data.pop("role")
        executive = data.pop("executive")
        source_url = data.pop("source_url")
        if data["email"] and not data["email"].endswith(".example"):
            raise ValueError("Preview contacts require reserved .example addresses.")
        contact, _ = Contact.objects.update_or_create(person_key=person_key, defaults=data)
        RosterSlot.objects.update_or_create(
            company=company, contact=contact, rank=rank, ended_at=None,
            defaults={"role": role, "executive": executive, "source_url": source_url, "verified_at": observed_at},
        )
