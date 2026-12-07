from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Q

from .intake import latest_screen
from .models import FeedCoverage, Hold, Offer, Screening, Suppression

# These mappings are simulator-only. The four live mappings are pending.
SIMULATED_SEQUENCES = {
    Offer.FIT: "sim-fit", Offer.PREBUILT: "sim-prebuilt", Offer.ADOBE: "sim-adobe", Offer.DRUPAL: "sim-drupal",
}
OPEN_ENROLLMENTS = ("pending", "active", "scheduled", "stopping")
ACTIVE_ENROLLMENTS = ("active", "scheduled")
SEND_CHANNELS = ("email", "call", "linkedin")


def suppressed(company, contact, channel):
    return Suppression.objects.filter(
        Q(scope="company", key=company.identity_key)
        | Q(scope="person", key=contact.person_key)
        | Q(scope="address", key=contact.email.lower()),
        channel__in=["all", channel],
    ).exists()


def hold_reason(company, at):
    return Hold.objects.filter(company=company, released_at=None).filter(
        Q(until=None) | Q(until__gt=at),
    ).order_by("-created_at").values_list("reason", flat=True).first()


def relationship_reason(company, slot, channel, at):
    if suppressed(company, slot.contact, channel):
        return f"Suppressed for {channel}"
    if reason := hold_reason(company, at):
        return reason
    if slot.ended_at or slot.verified_at < at - timedelta(days=30):
        return "Current role verification required"
    return ""


def feed_reason(at, *feeds):
    fresh = set(FeedCoverage.objects.filter(
        feed__in=feeds, observed_at__gte=at - timedelta(minutes=15),
    ).values_list("feed", flat=True))
    missing = [feed for feed in feeds if feed not in fresh]
    return f"Waiting for fresh {', '.join(missing)} coverage" if missing else ""


def campaign_reason(company, assignment, at):
    screening = latest_screen(company)
    if not screening or screening.results.get(assignment.offer, {}).get("status") != Screening.Result.PASS:
        return "Assigned offer requires a passing screen"
    evidence = screening.evidence
    freshness = timedelta(days=7 if assignment.offer in (Offer.DRUPAL, Offer.ADOBE) else 30)
    if evidence.observed_at < at - freshness:
        return "Refresh company evidence"
    if evidence.facts.get("formal_bid"):
        return "Use the buyer's formal submission route"
    if len(company.roster.filter(ended_at=None, verified_at__gte=at - timedelta(days=30))) != 3:
        return "Three distinct current verified buyers required"
    if not company.roster.filter(ended_at=None, executive=True, verified_at__gte=at - timedelta(days=30)).exists():
        return "Verified owner, founder or CEO required"
    return ""


def enrollment_reason(enrollment, at):
    company, slot = enrollment.company, enrollment.slot
    return (
        relationship_reason(company, slot, "email", at)
        or campaign_reason(company, enrollment.assignment, at)
        or ("Simulator sequence mapping required" if enrollment.assignment.offer not in SIMULATED_SEQUENCES else "")
        or ("Apollo email required" if not slot.contact.email else "")
        or feed_reason(at, "replies", "enrollments")
    )


def work_reason(item, at, require_window=False, check_coverage=True):
    enrollment = item.message.enrollment
    company, slot = enrollment.company, enrollment.slot
    if reason := relationship_reason(company, slot, item.channel, at):
        return reason
    if reason := campaign_reason(company, enrollment.assignment, at):
        return reason
    if enrollment.state not in ACTIVE_ENROLLMENTS:
        return "Cadence is no longer active"
    if item.channel == "call":
        if company.country != "US" or not company.hq_verified:
            return "Verified US company HQ required"
        if not slot.contact.phone:
            return "Usable Apollo phone required"
        try:
            local = at.astimezone(ZoneInfo(slot.contact.timezone))
        except (ValueError, ZoneInfoNotFoundError):
            return "Verified local calling time required"
        if require_window and (local.weekday() >= 5 or not 9 <= local.hour < 17):
            return "Outside the local weekday calling window (09:00–17:00)"
    elif not slot.contact.linkedin:
        return "Verified LinkedIn profile required"
    if item.due_at > at:
        return "Work is not due yet"
    if check_coverage:
        return feed_reason(at, "sends", "replies", "tasks")
    return ""


def call_due(sent_at, timezone_name):
    try:
        local = (sent_at + timedelta(hours=2)).astimezone(ZoneInfo(timezone_name))
    except (ValueError, ZoneInfoNotFoundError):
        return None
    if local.hour >= 17:
        local = (local + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    elif local.hour < 9:
        local = local.replace(hour=9, minute=0, second=0, microsecond=0)
    while local.weekday() >= 5:
        local = (local + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    return local
