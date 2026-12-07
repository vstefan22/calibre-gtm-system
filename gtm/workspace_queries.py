"""Batched read-side inputs. Actions still recheck eligibility under their locks."""

from django.db.models import Count, Q
from django.utils import timezone

from .eligibility import (
    ROSTER_COUNTS, WORK_FEEDS, WorkChecks, active_holds, campaign_evidence_reason,
    fresh_feeds, fresh_roster, missing_feed_reason, role_or_hold_reason, roster_reason,
    suppression_channels, suppression_identities, work_reason,
)
from .intake import CURRENT_SCREEN_ORDER, current_import_screens
from .models import RosterSlot, Suppression, WorkItem

TASKS = WorkItem.objects.select_related(
    "message__enrollment__company", "message__enrollment__assignment__screening__evidence",
    "message__enrollment__slot__contact",
)


def summary(at):
    counts = WorkItem.objects.aggregate(
        queued=Count("pk", filter=Q(channel="call", state__in=["ready", "started"])),
        held=Count("pk", filter=Q(state="held")),
        completed=Count("pk", filter=Q(channel="call", state="done", completed_at__date=timezone.localtime(at).date())),
    )
    return {**counts, "target": 50}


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
