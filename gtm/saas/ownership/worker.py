from gtm.saas.ownership.decisions import RULE
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4
from django.db import transaction, connections
from django.db.models import Q
from django.utils.timezone import now
from ..models import OwnershipCheck, OwnershipSourceCache
from ..providers import scope
from .http import Reader
from .decisions import evaluate, ACTIVE
from .sources import website, registries

ADAPTERS = (website.run, registries.gleif, registries.sec, registries.companies_house, registries.wikidata)


@transaction.atomic
def claim(mode):
    job = (
        OwnershipCheck.objects.select_for_update(skip_locked=True)
        .filter(scope=scope(), mode=mode, state__in=ACTIVE, rule=RULE)
        .filter(Q(due__isnull=True) | Q(due__lte=now()))
        .order_by("created_at")
        .first()
    )
    if job:
        job.state = "researching"
        job.lease = uuid4()
        job.attempts += 1
        job.version += 1
        job.due = now() + timedelta(minutes=3)
        job.save()
    return job


def investigate(job):
    reader = Reader(job)
    facts = list(job.evidence.filter(cycle=job.cycle).values("source", "kind", "excerpt", "url"))
    seen = {(f["source"], f["kind"]) for f in facts}

    def emit(source, url, kind, text, effective=""):
        if (source, kind) in seen:
            return
        seen.add((source, kind))
        job.evidence.create(cycle=job.cycle, source=source, url=url, kind=kind, excerpt=text[:800], effective=effective)
        facts.append(dict(source=source, kind=kind, excerpt=text, url=url))

    c = job.claim
    if job.scope == "simulation" or not c.get("parent") or not c.get("domain"):
        return ("needs_review", "unverified", "Simulation or incomplete company and parent identity."), 0
    if job.attempts > 3:
        return ("needs_review", "unverified", "Research lease expired repeatedly."), 0
    for adapter in ADAPTERS:
        try:
            adapter(reader, c, emit)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, OverflowError) as exc:
            reader.record(adapter.__name__, "", error="Invalid public data · " + type(exc).__name__)
            emit(adapter.__name__, "", "ambiguous", "Could not parse source")
    decision = evaluate(c, facts)
    if reader.transient and job.attempts < 3 and reader.remaining and decision[1] == "unverified":
        return decision, max(reader.retry_after, (300, 1800)[job.attempts - 1])
    return decision, 0


@transaction.atomic
def finish(job, decision, retry):
    from gtm.intake import serialize_intake

    serialize_intake()
    current = (
        OwnershipCheck.objects.select_for_update()
        .filter(pk=job.pk, lease=job.lease, version=job.version, state="researching")
        .first()
    )
    if not current:
        return
    current.version += 1
    current.lease = None
    current.due = None
    current.state, current.relationship, current.reason = decision
    if retry:
        current.state = "retry_pending"
        current.due = now() + timedelta(seconds=retry)
        current.reason = "Temporary research failure. Retry scheduled."
    else:
        current.finding = current.state
        current.expires = now() + timedelta(days=90 if current.state == "confirmed_owned" else 7)
        if current.mode == "enforced":
            from .services import apply_finding

            apply_finding(current)
    current.save()


def process(job):
    try:
        try:
            decision, retry = investigate(job)
        except Exception as exc:
            job.requests.create(cycle=job.cycle, source="worker", url="", error=type(exc).__name__)
            decision, retry = ("needs_review", "unverified", "Investigation failed. Inspect request history."), 0
        finish(job, decision, retry)
    finally:
        connections.close_all()


def drain(mode, *, all_due=False):
    OwnershipSourceCache.objects.filter(expires__lte=now()).delete()
    count = 0
    with ThreadPoolExecutor(max_workers=3) as pool:
        while True:
            jobs = [job for _ in range(3) if (job := claim(mode))]
            if not jobs:
                break
            list(pool.map(process, jobs))
            count += len(jobs)
            if not all_due:
                break
    return count


@transaction.atomic
def replay_cached(job_id):
    """Re-evaluate immutable comparison inputs offline. Never apply an intake decision."""
    import zlib
    from hashlib import sha256

    job = OwnershipCheck.objects.select_for_update().get(pk=job_id, scope=scope(), mode="comparison", rule=RULE)
    if job.state in ACTIVE:
        return
    previous = job.cycle
    job.cycle += 1
    job.version += 1
    seen = set()
    facts = []

    def add(source, url, kind, text, effective=""):
        if (source, kind) in seen:
            return
        seen.add((source, kind))
        job.evidence.create(cycle=job.cycle, source=source, url=url, kind=kind, excerpt=text[:800], effective=effective)
        facts.append({"source": source, "url": url, "kind": kind, "excerpt": text})

    for fact in job.evidence.filter(cycle=previous).exclude(source__in=["company", "parent", "history"]):
        add(fact.source, fact.url, fact.kind, fact.excerpt, fact.effective)
    for req in job.requests.filter(status=200, source__in=["company", "parent"]).order_by("created_at"):
        if req.url.endswith(("robots.txt", ".xml")):
            continue
        key = sha256((job.scope + req.url).encode()).hexdigest()
        cache = OwnershipSourceCache.objects.filter(pk=key, expires__gt=now()).first()
        if not cache:
            add("history", "", "ambiguous", "Snapshot expired. Manual review required.")
            continue
        raw = zlib.decompress(bytes(cache.body))
        if sha256(raw).hexdigest() != req.digest:
            add("history", "", "ambiguous", "Snapshot has changed. Manual review required.")
            continue
        page = website.Page()
        page.feed(raw.decode(errors="replace").replace("\x00", ""))
        website.inspect(page, job.claim, req.source, req.url, add)
    add("history", "", "previous_result", job.state + " · " + job.reason)
    job.state, job.relationship, job.reason = evaluate(job.claim, facts)
    job.finding = job.state
    job.save()
