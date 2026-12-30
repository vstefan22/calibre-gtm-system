from dataclasses import dataclass
from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import Count, Q

from .intake import latest_screen
from .models import FeedCoverage, Hold, Offer, Screening, Suppression

# These mappings are simulator-only. The three live mappings are pending.
SIMULATED_SEQUENCES = {
    Offer.FIT: "sim-fit", Offer.PREBUILT: "sim-prebuilt", Offer.DRUPAL: "sim-drupal",
}
OPEN_ENROLLMENTS = ("pending", "active", "scheduled", "stopping")
ACTIVE_ENROLLMENTS = ("active", "scheduled")
SEND_CHANNELS = ("email", "call", "linkedin")


def suppression_identities(company, contact):
    return {"company": company.identity_key, "person": contact.person_key, "address": contact.email.lower()}


def suppression_channels(channel):
    return ("all", channel)


def suppressed(company, contact, channel):
    identities = suppression_identities(company, contact)
    return Suppression.objects.filter(
        Q(scope="company", key=identities["company"])
        | Q(scope="person", key=identities["person"])
        | Q(scope="address", key=identities["address"]),
        channel__in=suppression_channels(channel),
    ).exists()


def active_holds(at):
    return Hold.objects.filter(released_at=None).filter(Q(until=None) | Q(until__gt=at))


def hold_reason(company, at):
    return active_holds(at).filter(company=company).order_by("-created_at").values_list("reason", flat=True).first()


def relationship_reason(company, slot, channel, at):
    if hasattr(slot, "recommendation"):
        from .contacts.services import allowed
        if slot.recommendation.excluded or not allowed(company,slot.contact,channel):
            return f"Suppressed for {channel}"
    if suppressed(company, slot.contact, channel):
        return f"Suppressed for {channel}"
    return role_or_hold_reason(slot, at, hold_reason(company, at))


def role_or_hold_reason(slot, at, hold):
    if hold:
        return hold
    if slot.ended_at or slot.verified_at < at - timedelta(days=30):
        return "Current role verification required"
    return ""


def fresh_feeds(at):
    return FeedCoverage.objects.filter(observed_at__gte=at - timedelta(minutes=15)).values_list("feed", flat=True)


def missing_feed_reason(fresh, *feeds):
    missing = [feed for feed in feeds if feed not in fresh]
    return f"Waiting for fresh {', '.join(missing)} coverage" if missing else ""


def feed_reason(at, *feeds):
    return missing_feed_reason(set(fresh_feeds(at)), *feeds)


def fresh_roster(at):
    return Q(ended_at=None, verified_at__gte=at - timedelta(days=30))


ROSTER_COUNTS = {"total": Count("pk")}
WORK_FEEDS = ("sends", "replies", "tasks")


def campaign_evidence_reason(screening, offer, at):
    if offer not in Offer.values:
        return "Opening offer retired"
    if not screening or screening.results.get(offer, {}).get("status") != Screening.Result.PASS:
        return "Assigned offer requires a passing screen"
    evidence = screening.evidence
    freshness = timedelta(days=7 if offer == Offer.DRUPAL else 30)
    if screening.reason != "apollo_saas" and evidence.observed_at < at - freshness:
        return "Refresh company evidence"
    if evidence.facts.get("formal_bid"):
        return "Use the buyer's formal submission route"
    return ""


def roster_reason(total):
    if not total:
        return "A current verified decision-maker is required"
    return ""


def campaign_reason(company, assignment, at):
    if reason := campaign_evidence_reason(latest_screen(company), assignment.offer, at):
        return reason
    return roster_reason(**company.roster.filter(fresh_roster(at)).aggregate(**ROSTER_COUNTS))


def enrollment_reason(enrollment, at):
    company, slot = enrollment.company, enrollment.slot
    return (
        relationship_reason(company, slot, "email", at)
        or campaign_reason(company, enrollment.assignment, at)
        or ("Simulator sequence mapping required" if enrollment.assignment.offer not in SIMULATED_SEQUENCES else "")
        or ("Apollo email required" if not slot.contact.email else "")
        or feed_reason(at, "replies", "enrollments")
    )


@dataclass(frozen=True)
class WorkChecks:
    relationship: str
    campaign: str
    coverage: str


def work_reason(item, at, require_window=False, check_coverage=True, checks=None):
    enrollment = item.message.enrollment
    company, slot = enrollment.company, enrollment.slot
    relationship = checks.relationship if checks else relationship_reason(company, slot, item.channel, at)
    if relationship:
        return relationship
    campaign = checks.campaign if checks else campaign_reason(company, enrollment.assignment, at)
    if campaign:
        return campaign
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
        return checks.coverage if checks else feed_reason(at, *WORK_FEEDS)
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
