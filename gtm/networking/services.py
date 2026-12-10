import uuid
from datetime import datetime, timedelta
from time import monotonic
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from gtm.clock import now

from .evidence import eligible, identity_keys, merge_facts, normalize_listing
from .models import DiscoveryRun, EventIdentity, EventOccurrence, NetworkingSettings, ProviderAttempt, RunResult, SearchPass
from .planning import automatic_week, digest, pass_scopes, plan, upcoming_week
from .providers import DiscoveryError, FixtureProvider, OpenAIProvider, provider_name


ACTIVE = ("queued", "running")
MAX_ATTEMPTS = 2
RUN_SECONDS = 180
LEASE_SECONDS = RUN_SECONDS + 45
BUDGET_LOCK = 781350943


def config_for(owner):
    return NetworkingSettings.objects.get_or_create(owner=owner)[0]


@transaction.atomic
def queue(config_id, week, *, automatic=False, provider=None):
    config = NetworkingSettings.objects.select_for_update().get(pk=config_id)
    runs = DiscoveryRun.objects.filter(settings=config, week=week)
    snapshot = plan(config, week)
    fingerprint = digest(snapshot)
    scheduled = runs.filter(automatic=True).first() if automatic else None
    if scheduled:
        return scheduled
    active = runs.filter(status__in=ACTIVE).first()
    if active:
        if active.status == "queued" and active.fingerprint != fingerprint:
            active.status = "superseded"
            active.finished_at = timezone.now()
            active.save(update_fields=["status", "finished_at"])
        else:
            if automatic and active.fingerprint == fingerprint:
                active.automatic = True
                active.save(update_fields=["automatic"])
            return active
    provider = provider or provider_name()
    latest = runs.filter(fingerprint=fingerprint, provider=provider).exclude(status="superseded").first()
    reuse = {}
    if latest and latest.status in ("partial", "failed") and not automatic:
        reuse = {row.key: row for row in latest.passes.filter(status="success")}
    run = runs.create(
        settings=config, week=week, automatic=automatic, snapshot=snapshot, fingerprint=fingerprint,
        provider=provider, created_at=timezone.now(),
    )
    for scope in pass_scopes(snapshot):
        key = digest(scope)
        previous = reuse.get(key)
        run.passes.create(
            key=key, scope=scope, status="success" if previous else "queued",
            checked_at=previous.checked_at if previous else None,
            reused_from=(previous.reused_from or previous) if previous else None,
            summary=previous.summary if previous else {},
        )
    return run


def schedule_due(at, provider):
    for config in NetworkingSettings.objects.filter(auto_refresh=True, owner__is_active=True):
        if week := automatic_week(config, at):
            queue(config.pk, week, automatic=True, provider=provider)


@transaction.atomic
def claim(provider):
    at = timezone.now()
    run = (DiscoveryRun.objects.select_for_update(skip_locked=True).filter(provider=provider)
           .filter(Q(status="queued") | Q(status="running", lease_until__lte=at))
           .order_by("created_at", "pk").first())
    if not run:
        return None
    run.status = "running"
    run.started_at = run.started_at or at
    run.lease_until = at + timedelta(seconds=LEASE_SECONDS)
    run.claim_token = uuid.uuid4()
    run.save(update_fields=["status", "started_at", "lease_until", "claim_token"])
    return run


def current_claim(run):
    config = NetworkingSettings.objects.select_for_update().get(pk=run.settings_id)
    active = DiscoveryRun.objects.select_for_update().filter(
        pk=run.pk, claim_token=run.claim_token, status="running",
    ).first()
    if active and digest(plan(config, run.week)) != run.fingerprint:
        active.status = "superseded"
        active.finished_at = timezone.now()
        active.save(update_fields=["status", "finished_at"])
        return None
    return active


def mark_failed(row, message):
    row.status = "failed"
    row.error = message
    row.save(update_fields=["status", "error"])


@transaction.atomic
def reserve_attempt(run, row, deadline):
    if not current_claim(run):
        return None
    at = timezone.now()
    if monotonic() >= deadline or row.attempts.count() >= MAX_ATTEMPTS:
        mark_failed(row, "The search reached its retry or time limit. Retry this search.")
        return None
    if run.provider == "openai":
        if not settings.NETWORKING_API_KEY:
            mark_failed(row, "Metered networking search is not configured.")
            return None
        # Serialize reservations across owners and workers before any metered request.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [BUDGET_LOCK])
        used = ProviderAttempt.objects.filter(
            search_pass__run__provider="openai", started_at__gte=at.replace(hour=0, minute=0, second=0, microsecond=0),
        ).count()
        if used >= max(0, settings.NETWORKING_DAILY_PASSES):
            mark_failed(row, "The daily OpenAI search budget is exhausted. Retry when capacity is available.")
            return None
    return row.attempts.create(started_at=at)


def save_observation(run, row, facts):
    keys = list(identity_keys(facts))
    identities = {alias.key: alias.event for alias in EventIdentity.objects.filter(
        settings=run.settings, key__in=keys,
    ).select_related("event")}
    event = next((identities[key] for key in keys if key in identities), None)
    if not event:
        event = EventOccurrence.objects.create(settings=run.settings, date=facts["date"])
    for key in keys:
        if key not in identities:
            EventIdentity.objects.create(settings=run.settings, event=event, key=key)
    previous = RunResult.objects.filter(event=event, search_pass=row).first()
    if previous:
        previous.facts = merge_facts(previous.facts, facts)
        previous.save(update_fields=["facts"])
    else:
        RunResult.objects.create(search_pass=row, event=event, facts=facts)


@transaction.atomic
def finish_attempt(run, row, attempt, *, result=None, error=None):
    attempt.usage = error.usage if error else result.usage
    attempt.error = str(error) if error else ""
    attempt.save(update_fields=["usage", "error"])
    if not current_claim(run):
        return False
    if error:
        if not error.retryable or row.attempts.count() >= MAX_ATTEMPTS:
            mark_failed(row, str(error))
            return False
        return True
    checked_at = now()
    count = 0
    invalid = 0
    for record in result.records:
        if facts := normalize_listing(record, row.scope, run.snapshot, checked_at):
            save_observation(run, row, facts)
            count += 1
        else:
            invalid += 1
    row.status = "success"
    row.checked_at = checked_at
    row.summary = {"accepted": count, "excluded": invalid + result.rejected}
    row.save(update_fields=["status", "checked_at", "summary"])
    return False


@transaction.atomic
def finish_run(run):
    if not (active := current_claim(run)):
        return
    statuses = set(active.passes.values_list("status", flat=True))
    active.status = "success" if statuses == {"success"} else "partial" if "success" in statuses else "failed"
    active.finished_at = timezone.now()
    active.lease_until = None
    active.save(update_fields=["status", "finished_at", "lease_until"])


def drain(at, *, provider=None, adapter=None, schedule=True):
    provider = provider or provider_name()
    if schedule:
        schedule_due(at, provider)
    run = claim(provider)
    if not run:
        return
    adapter = adapter or (OpenAIProvider() if provider == "openai" else FixtureProvider())
    deadline = monotonic() + RUN_SECONDS
    for row in run.passes.filter(status="queued"):
        while attempt := reserve_attempt(run, row, deadline):
            try:
                result = adapter.search(row.scope, run.snapshot)
            except DiscoveryError as error:
                if not finish_attempt(run, row, attempt, error=error):
                    break
            else:
                finish_attempt(run, row, attempt, result=result)
                break
    finish_run(run)


def default_week(config):
    return upcoming_week(now().astimezone(ZoneInfo(config.zone)).date())


def run_payload(run):
    return {
        "id": run.pk, "week": run.week, "status": run.status, "provider": run.provider,
        "automatic": run.automatic,
        "passes": [{
            "scope": row.scope, "status": row.status, "error": row.error,
            "checked_at": row.checked_at, "summary": row.summary,
        } for row in run.passes.all()],
    }


def visible_passes(runs, latest):
    if not latest:
        return []
    history = SearchPass.objects.filter(
        run__in=runs.filter(provider=latest.provider).exclude(status="superseded").exclude(pk=latest.pk),
        status="success",
    ).select_related("reused_from").order_by("-run__created_at", "-run_id", "pk")
    if latest.status == "superseded":
        return [(row, True) for row in newest_passes(history)]
    current = list(latest.passes.select_related("reused_from"))
    prior = {row.key: row for row in newest_passes(history)}
    visible = [(row, False) if row.status == "success" else (prior.get(row.key), True) for row in current]
    if latest.status != "success":
        current_keys = {row.key for row in current}
        older_locations = [row for key, row in prior.items() if key not in current_keys and row.scope["kind"] == "physical"]
        missing = [row.scope for row in current if row.status != "success" and row.scope["kind"] == "physical"]
        visible += [(row, True) for row in older_locations if any(
            row.scope["start"] <= scope["end"] and scope["start"] <= row.scope["end"] for scope in missing
        )]
    return [(row, stale) for row, stale in visible if row]


def newest_passes(passes):
    newest = {}
    for row in passes:
        newest.setdefault(row.key, row)
    return list(newest.values())


def record_changes(facts, prior):
    if not prior:
        return
    for field in ("date", "time", "zone", "availability"):
        if prior[field] != facts[field]:
            facts["notes"].append(f"Published {field} changed from {prior[field] or 'unknown'} to {facts[field] or 'unknown'}.")
    if prior["sources"][0]["url"] != facts["sources"][0]["url"]:
        facts["notes"].append("Primary source changed since the previous search.")


def weekly(config, week):
    snapshot = plan(config, week)
    runs = DiscoveryRun.objects.filter(settings=config, week=week)
    latest = runs.first()
    stale_plan = bool(latest and latest.fingerprint != digest(snapshot))
    rows = visible_passes(runs, latest)
    earlier = runs.filter(provider=latest.provider).exclude(pk=latest.pk).exclude(status="superseded") if latest else runs.none()
    history = RunResult.objects.filter(search_pass__run__in=earlier).order_by("-search_pass__run__created_at", "-pk")
    previous = {}
    previous_dates = {}
    previously_visible = set()
    for result in history:
        previous.setdefault(result.event_id, result.facts)
        if result.facts["availability"] != "cancelled":
            previously_visible.add(result.event_id)
        for source in result.facts["sources"]:
            previous_dates.setdefault(source["url"], result.facts)
    findings = {}
    for row, stale in rows:
        for result in (row.reused_from or row).results.order_by("pk"):
            facts = result.facts
            key = result.event_id
            docs = findings.get(key)
            if docs:
                old_facts, old_stale = docs
                # A stale fallback cannot override a current status or conversion.
                if stale == old_stale:
                    facts = merge_facts(old_facts, facts)
                elif stale:
                    continue
            findings[key] = facts, stale
    events = []
    for key, (facts, stale) in findings.items():
        prior = previous.get(key)
        if facts["availability"] == "cancelled" and key not in previously_visible:
            continue
        if not prior:
            earlier = previous_dates.get(facts["sources"][0]["url"])
            if earlier and not facts["recurring"] and not earlier["recurring"]:
                prior = earlier
        if not stale:
            record_changes(facts, prior)
        segment = next(segment for segment in snapshot["locations"] if segment["start"] <= facts["date"] <= segment["end"])
        physical = not segment["uncertain"] and snapshot["format_filter"] != "online" and eligible(
            facts, {**segment, "kind": "physical"}, snapshot,
        )
        local_time = datetime.fromisoformat(facts["instant"]).astimezone(ZoneInfo(segment["zone"])) if facts["instant"] else None
        events.append({
            "id": key, **facts, "display_zone": segment["zone"], "in_person_eligible": physical,
            "agenda_date": local_time.date().isoformat() if local_time else facts["date"],
            "stale": stale or stale_plan,
        })
    # Explicit same listing ID with competing dates is a date conflict unless marked recurring.
    competing = {}
    for event in events:
        if not event["recurring"]:
            url = event["sources"][0]["url"]
            if event["event_id"]:
                listing = (url.split("/", 3)[2], event["event_id"])
                competing.setdefault(listing, []).append(event)
    removed = set()
    for related in competing.values():
        if len(related) < 2:
            continue
        updated = sorted((event for event in related if event["sources"][0]["organizer"] and event["updated_on"]),
                         key=lambda event: event["updated_on"], reverse=True)
        if updated and (len(updated) == 1 or updated[0]["updated_on"] > updated[1]["updated_on"]):
            removed.update(event["id"] for event in related if event is not updated[0])
            updated[0]["notes"].append("An updated organizer listing resolves a date change.")
        else:
            first = min(related, key=lambda event: event["date"])
            first["instant"] = None
            first["agenda_date"] = first["date"]
            first["notes"].append("Sources disagree on the occurrence date.")
            first["date_conflict"] = sorted({event["date"] for event in related})
            first["sources"] = list({source["url"]: source for event in related for source in event["sources"]}.values())
            removed.update(event["id"] for event in related if event is not first)
    events = [event for event in events if event["id"] not in removed]
    def agenda_order(event):
        clock = event["time"] or "99:99"
        if event["instant"]:
            local = datetime.fromisoformat(event["instant"]).astimezone(ZoneInfo(event["display_zone"]))
            clock = local.strftime("%H:%M")
        return event["agenda_date"], clock, event["title"].casefold()

    events.sort(key=agenda_order)
    last_checked = max((row.checked_at for row, _ in rows if row.checked_at), default=None)
    return {
        "week": week, "upcoming_week": default_week(config), "locations": snapshot["locations"],
        "filters": {key: snapshot[key] for key in ("city_filter", "region_filter", "format_filter")},
        "run": run_payload(latest) if latest else None, "events": events,
        "checked_at": last_checked, "preferences_stale": stale_plan,
        "stale": stale_plan or any(stale for _, stale in rows),
    }
