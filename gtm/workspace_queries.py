"""Batched read-side inputs. Actions still recheck eligibility under their locks."""

from django.db.models import Count, OuterRef, Q, Subquery
from django.utils import timezone

from .eligibility import (
    ROSTER_COUNTS, WORK_FEEDS, WorkChecks, active_holds, campaign_evidence_reason,
    fresh_feeds, fresh_roster, missing_feed_reason, role_or_hold_reason, roster_reason,
    suppression_channels, suppression_identities, work_reason,
)
from .intake import CURRENT_SCREEN_ORDER, current_import_screens
from .models import Message, Offer, RosterSlot, Screening, Suppression, WorkItem

CURRENT_WORK = WorkItem.objects.filter(message__enrollment__assignment__offer__in=Offer.values)
TASKS = CURRENT_WORK.select_related(
    "message__enrollment__company", "message__enrollment__assignment__screening__evidence",
    "message__enrollment__slot__contact",
)


def summary(at):
    day = timezone.localdate(at)
    due = Q(state__in=["ready", "started"], reason="", due_at__date__lte=day)
    done = Q(state__in=["done", "remote_done"], completed_at__date=day)
    counts = CURRENT_WORK.aggregate(
        queued=Count("pk", filter=Q(channel="call", state__in=["ready", "started"])),
        held=Count("pk", filter=Q(state="held")),
        completed=Count("pk", filter=Q(channel="call", state="done", completed_at__date=day)),
        due_calls=Count("pk", filter=due & Q(channel="call")),
        due_linkedin=Count("pk", filter=due & Q(channel="linkedin")),
        done_calls=Count("pk", filter=done & Q(channel="call")),
        done_linkedin=Count("pk", filter=done & Q(channel="linkedin")),
    )
    from .contacts.models import Settings
    target = Settings.objects.filter(pk=1).values_list("call_target",flat=True).first()
    target = 50 if target is None else target
    quota = {}
    for channel in ("calls", "linkedin"):
        completed, outstanding = counts.pop(f"done_{channel}"), counts.pop(f"due_{channel}")
        quota[channel] = {"completed": completed, "due": outstanding, "goal": min(target if channel=="calls" else 50, completed + outstanding)}
    quota["emails"] = {"sent": Message.objects.filter(sent_at__date=day, sent_at__lte=at).count()}
    return {**counts, "target": target, "quota": quota}


def campaign_reasons(assignments, at):
    if not assignments:
        return {}
    ids = assignments.keys()
    screens = {
        screen.company_id: screen for screen in current_import_screens().filter(company_id__in=ids)
        .select_related("evidence").order_by("company_id", *CURRENT_SCREEN_ORDER).distinct("company_id")
    }
    rosters = {
        counts["company_id"]: (counts["total"], counts["executives"])
        for counts in RosterSlot.objects.filter(fresh_roster(at), company_id__in=ids)
        .values("company_id").annotate(**ROSTER_COUNTS)
    }
    return {
        company_id: campaign_evidence_reason(screens.get(company_id), assignment.offer, at)
        or roster_reason(*rosters.get(company_id, (0, 0)))
        for company_id, assignment in assignments.items()
    }


def task_reasons(items, at):
    active = [item for item in items if not item.reason and item.state in (WorkItem.State.PENDING, WorkItem.State.READY)]
    reasons = {item.pk: item.reason for item in items}
    if not active:
        return reasons

    enrollments = [item.message.enrollment for item in active]
    assignments = {record.company_id: record.assignment for record in enrollments}
    identities_by_enrollment = {
        record.pk: suppression_identities(record.company, record.slot.contact) for record in enrollments
    }
    companies = {keys["company"] for keys in identities_by_enrollment.values()}
    people = {keys["person"] for keys in identities_by_enrollment.values()}
    addresses = {keys["address"] for keys in identities_by_enrollment.values()}
    suppressions = set(Suppression.objects.filter(
        Q(scope="company", key__in=companies) | Q(scope="person", key__in=people) | Q(scope="address", key__in=addresses),
    ).values_list("scope", "key", "channel"))
    holds = dict(active_holds(at).filter(company_id__in=assignments).order_by(
        "company_id", "-created_at",
    ).distinct("company_id").values_list("company_id", "reason"))
    campaigns = campaign_reasons(assignments, at)
    coverage = missing_feed_reason(set(fresh_feeds(at)), *WORK_FEEDS)
    for item in active:
        enrollment = item.message.enrollment
        identities = identities_by_enrollment[enrollment.pk]
        suppressed = any(
            (scope, key, channel) in suppressions
            for scope, key in identities.items() for channel in suppression_channels(item.channel)
        )
        relationship = (
            f"Suppressed for {item.channel}" if suppressed else
            role_or_hold_reason(enrollment.slot, at, holds.get(enrollment.company_id))
        )
        checks = WorkChecks(relationship, campaigns[enrollment.company_id], coverage)
        reasons[item.pk] = work_reason(item, at, require_window=True, checks=checks)
    return reasons


def screened_companies(search, offer, result, include_history=False):
    history = current_import_screens()
    latest = history.filter(company_id=OuterRef("company_id")).order_by(*CURRENT_SCREEN_ORDER, "pk")
    rows = Screening.objects.filter(reason__in=["import", "drupal"]) if include_history else history.filter(pk=Subquery(latest.values("pk")[:1]))
    rows = rows.filter(results__has_any_keys=Offer.values).select_related("company", "evidence__source_run")
    if search:
        rows = rows.filter(Q(company__name__icontains=search) | Q(company__domain__icontains=search)
                           | Q(evidence__excerpt__icontains=search))
    if result:
        matches = Q()
        for candidate in [offer] if offer else Offer.values:
            matches |= Q(**{f"results__{candidate}__status": result})
        rows = rows.filter(matches)
        if not offer and result == Screening.Result.FAIL:
            for candidate in Offer.values:
                rows = rows.exclude(Q(results__has_key=candidate) & Q(**{
                    f"results__{candidate}__status__in": [Screening.Result.PASS, Screening.Result.UNKNOWN, Screening.Result.CONFLICT],
                }))
    elif offer:
        rows = rows.filter(results__has_key=offer)
    return rows.order_by("-evidence__observed_at", "company__name", "pk")
