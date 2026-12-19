import re
from calendar import monthrange
from datetime import UTC, timedelta
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from gtm.intake import serialize_intake

from .catalog import poll_catalog
from .models import Candidate, SearchAllowance, SearchAttempt, SearchHit, SearchRun
from .providers import PROVIDERS, SourceUnavailable, candidates, key_for, search
from .services import candidate_for, is_fixture_url, refresh, update_evidence

LEASE = timedelta(seconds=90)
FAILURES = ('"crashes"', '"data loss"', '"sync failed"', '"checkout failed"', '"stopped working"',
            '"cannot log in"', '"export failed"')
SOURCES = ("site:apps.apple.com", "site:play.google.com", "site:g2.com OR site:capterra.com OR site:trustpilot.com",
           "support forum bug report", "site:github.com issues")
FAILURE_HINT = re.compile(r"\b(crash\w*|data loss|fail\w*|error\w*|stopped working|cannot|broken|lost|doesn.t work)\b", re.I)
GAPS = ("bug report same issue", "customer reviews crash sync failed", "owner founder paying customers",
        "company team size product lead", "release notes fix customer report")


def discovery_queries():
    return [f"customer reported software {failure} {source}" for source in SOURCES for failure in FAILURES]


def daily_queries(day):
    queries = discovery_queries()
    offset = (day.toordinal() * 11) % len(queries)
    return queries[offset:] + queries[:offset]


def schedule(at):
    day = timezone.localdate(at)
    mode = "live" if settings.RESCUE_LIVE else "fixture"
    queries = daily_queries(day) if settings.RESCUE_LIVE else ["Synthetic Rescue support reports"]
    run, _ = SearchRun.objects.get_or_create(
        key=f"{mode}-{day}", defaults={"day": day, "mode": mode, "requests": [{"query": q} for q in queries]},
    )
    return run


def benchmark(at):
    day = timezone.localdate(at)
    mode = "benchmark" if settings.RESCUE_LIVE else "fixture_bm"
    return [SearchRun.objects.get_or_create(
        key=f"{mode}-{provider}-{day}", defaults={
            "day": day, "provider": provider, "mode": mode,
            "requests": [{"query": q} for q in discovery_queries()],
        },
    )[0] for provider in PROVIDERS]


@transaction.atomic
def claim(at, *, benchmarking=False):
    if benchmarking:
        mode = "benchmark" if settings.RESCUE_LIVE else "fixture_bm"
    else:
        mode = "live" if settings.RESCUE_LIVE else "fixture"
    run = (SearchRun.objects.select_for_update(skip_locked=True).filter(mode=mode).filter(
        Q(status="queued") | Q(status="running", lease_until__lte=at),
    ).order_by("day", "cursor", "created_at").first())
    if run:
        run.status, run.lease_until, run.claim_token = "running", at + LEASE, uuid4()
        run.save(update_fields=["status", "lease_until", "claim_token"])
    return run


@transaction.atomic
def reserve(run, provider, at):
    day = at.astimezone(UTC).date()
    # Each paid-capable request, including retries and timeouts, consumes a reservation before dispatch.
    if not key_for(provider):
        return None
    current = SearchRun.objects.select_for_update().get(pk=run.pk)
    if current.claim_token != run.claim_token or current.status != "running":
        return None
    month = day.strftime("%Y-%m")
    overall, _ = SearchAllowance.objects.get_or_create(key=month)
    overall = SearchAllowance.objects.select_for_update().get(pk=overall.pk)
    bucket, _ = SearchAllowance.objects.get_or_create(key=f"{month}:{provider}")
    bucket = SearchAllowance.objects.select_for_update().get(pk=bucket.pk)
    limit = 2000
    if run.mode == "live":
        limit = limit * day.day // monthrange(day.year, day.month)[1]
    if overall.used >= limit or bucket.used >= 1000:
        return None
    attempt, created = SearchAttempt.objects.get_or_create(run=run, position=run.cursor, provider=provider)
    if not created:
        return None
    for counter in (overall, bucket):
        counter.used += 1
        counter.last_used = at
        counter.save(update_fields=["used", "last_used"])
    return attempt


def fixture_rows(run):
    if run.cursor < len(discovery_queries()):
        return [{"url": f"https://support.{name}.example/thread/1", "title": "Sync failed and dropped invoices"}
                for name in ("rescue-studio", "rescue-books", "rescue-stock", "rescue-checkout")]
    return []


def all_candidates(rows, request):
    selected = None
    if candidate_id := request.get("candidate"):
        candidate = Candidate.objects.get(pk=candidate_id)
        selected = ([candidate.key], candidate.name, candidate.url)
    return [(*item, bool(FAILURE_HINT.search(" ".join(str(row.get(key) or "") for key in ("title", "description", "content")))))
            for row in rows for item in candidates(row, selected)]


def attempt_search(run, request, at):
    sequence = [run.provider] if run.provider else PROVIDERS
    last_error = "No approved search capacity is available."
    completed = False
    for provider in sequence:
        if run.mode.startswith("fixture"):
            return provider, all_candidates(fixture_rows(run), request), ""
        attempt = reserve(run, provider, at)
        if not attempt:
            continue
        try:
            found = all_candidates(search(provider, request["query"]), request)
        except SourceUnavailable as error:
            SearchAttempt.objects.filter(pk=attempt.pk).update(status="failed")
            last_error = str(error)
            continue
        SearchAttempt.objects.filter(pk=attempt.pk).update(status="complete")
        completed = True
        if found or run.provider:
            return provider, found, ""
    return "", [], "" if completed else last_error


def followups(run, limit):
    found = Candidate.objects.filter(hits__run=run, hits__promising=True).exclude(status__in=("recurring", "historical", "rejected")).distinct()
    proposed = []
    for candidate in found.order_by("created_at", "key")[:limit]:
        previous = any(
            any(request.get("candidate") == str(candidate.pk) for request in old.requests[len(discovery_queries()):old.cursor])
            for old in SearchRun.objects.filter(hits__candidate=candidate, mode=run.mode,
                                               day__gte=run.day - timedelta(days=7)).exclude(pk=run.pk).distinct()
        )
        if previous and not run.provider:
            continue
        # One initial failure query per distinct candidate before spending on other gaps.
        proposed.append(candidate)
    return [
        {"query": f'"{candidate.name}" {gap}', "candidate": str(candidate.pk)}
        for gap in GAPS for candidate in proposed
    ][:limit]


@transaction.atomic
def save_step(run, provider, found, error):
    serialize_intake()
    current = SearchRun.objects.select_for_update().get(pk=run.pk)
    if current.claim_token != run.claim_token:
        return
    for keys, name, url, source, promising in found:
        if run.mode.startswith("fixture") != is_fixture_url(source):
            continue
        if not all(len(key) <= 255 for key in keys):
            continue
        candidate = candidate_for(keys, name, url)
        if candidate:
            hit, _ = SearchHit.objects.get_or_create(
                run=run, candidate=candidate, provider=provider, url=source, defaults={"promising": promising},
            )
            if promising and not hit.promising:
                SearchHit.objects.filter(pk=hit.pk).update(promising=True)
        if candidate and run.mode == "fixture" and candidate.name == "rescue-studio" and not candidate.facts:
            seed_evidence(candidate, current.day)
    current.cursor += 1
    if current.cursor == len(current.requests) and current.cursor == len(discovery_queries()):
        current.requests.extend(followups(current, 15 if current.provider else 10))
    current.status = "queued" if current.cursor < len(current.requests) else "complete"
    if error:
        current.error = error
        if current.status == "complete":
            current.status = "partial"
    elif current.status == "complete" and current.provider and current.cursor < 50:
        current.status = "partial"
        current.error = "Fewer than 15 distinct follow-ups were available for promising products."
    elif current.status == "complete" and current.error:
        current.status = "partial"
    current.claim_token, current.lease_until = None, None
    current.save(update_fields=["requests", "cursor", "status", "error", "claim_token", "lease_until"])


def seed_evidence(candidate, day):
    from .fixtures import evidence

    facts, reports = evidence(day)
    update_evidence(candidate.pk, facts, reports, timezone.now())


def drain(at, *, benchmarking=False, limit=4):
    if not benchmarking:
        run = schedule(at)
        today = timezone.localdate(at)
        if settings.RESCUE_LIVE and run.cursor == 0 and run.status == "queued":
            try:
                poll_catalog(today)
            except SourceUnavailable:
                # A catalog outage does not stop failure-first search.
                pass
        for candidate_id in Candidate.objects.filter(fixture=not settings.RESCUE_LIVE).exclude(facts={}).filter(
            checked_on__lt=today,
        ).order_by("checked_on", "pk").values_list("pk", flat=True)[:limit]:
            refresh(candidate_id, at)
    for _ in range(limit):
        if not (run := claim(at, benchmarking=benchmarking)):
            return
        save_step(run, *attempt_search(run, run.requests[run.cursor], at))
