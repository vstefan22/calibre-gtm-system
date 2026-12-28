from collections import Counter
from datetime import timedelta
from random import SystemRandom

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from gtm.models import Company

from .models import Activity, Campaign, CopyAssignment, Deal, Experiment, Prospect

DEFAULT_OUTCOME_WINDOW_DAYS = 14
PRIMARY_METRICS = {
    "Email reply rate": "email_reply",
    "Positive email reply rate": "positive_email_reply",
    "Positive call outcomes": "positive_call",
    "LinkedIn connection acceptance rate": "linkedin_connection",
    "LinkedIn message reply rate": "linkedin_reply",
    "Positive LinkedIn reply rate": "positive_linkedin_reply",
    "Overall positive response rate across channels": "positive_response",
    "Meetings booked": "meetings_booked",
    "Meetings held": "meetings_held",
    "Qualified opportunities created": "qualified_opportunities",
    "Deals won": "won_deals",
    "First paid signature": "first_paid",
}
CLASSIFIERS = {"reply", "positive_reply", "meeting", "qualified"} | set(PRIMARY_METRICS.values())
COUNT_METRICS = {"positive_call", "meetings_booked", "meetings_held", "qualified_opportunities", "won_deals"}
EXPOSURE_CHANNELS = {
    "email_reply": "email", "positive_email_reply": "email", "positive_call": "phone",
    "linkedin_connection": "linkedin", "linkedin_reply": "linkedin", "positive_linkedin_reply": "linkedin",
}


def next_experiment_code():
    # The caller holds the shared intake lock, which also protects historical imports.
    codes = Experiment.objects.filter(code__iregex=r"^test-[0-9]+$").values_list("code", flat=True)
    latest = max((int(code[5:]) for code in codes), default=0)
    return f"test-{latest + 1:03d}"


def is_exposure(event, variant, classifier):
    if event.kind.casefold() != "outbound touch" or event.variant != variant:
        return False
    channel = EXPOSURE_CHANNELS.get(classifier)
    if channel and event.channel.casefold() != channel:
        return False
    detail = event.detail.casefold()
    if classifier == "linkedin_connection":
        return detail.startswith("connection request")
    if classifier in {"linkedin_reply", "positive_linkedin_reply"}:
        return detail.startswith(("opening message", "follow-up message", "inmail", "linkedin message"))
    return True


def is_outcome(event, classifier):
    kind, channel, response = event.kind.casefold(), event.channel.casefold(), event.response.casefold()
    reply = kind in {"reply", "reply received"}
    positive = response == "positive"
    positive_call = channel == "phone" and kind == "outbound touch" and response in {
        "positive", "meeting booked", "slight interest / send email",
    }
    return {
        "reply": reply,
        "positive_reply": reply and positive,
        "meeting": kind == "meeting booked",
        "email_reply": channel == "email" and reply,
        "positive_email_reply": channel == "email" and reply and positive,
        "positive_call": positive_call,
        "linkedin_connection": channel == "linkedin" and kind == "connection accepted",
        "linkedin_reply": channel == "linkedin" and reply,
        "positive_linkedin_reply": channel == "linkedin" and reply and positive,
        "positive_response": (reply and positive) or positive_call,
        "meetings_booked": kind == "meeting booked",
        "meetings_held": kind == "meeting held",
    }.get(classifier, False)


def milestone_outcomes(experiment, company_ids, assignments):
    classifiers = {experiment.classifier, *(assignment.frozen_classifier for assignment in assignments)}
    deals = Deal.objects.filter(experiment=experiment, company_id__in=company_ids)
    outcomes = {}
    won_events = {}
    if classifiers & {"qualified", "qualified_opportunities"}:
        outcomes["qualified"] = set(deals.exclude(qualified_date=None).values_list("company_id", "qualified_date"))
        outcomes["qualified_opportunities"] = outcomes["qualified"]
    if "won_deals" in classifiers:
        won = deals.filter(stage="Closed Won").exclude(decision_date=None)
        outcomes["won_deals"] = set(won.values_list("company_id", "decision_date"))
        for company_id, occurred_at in Activity.objects.filter(
            deal__in=won, kind="Opportunity milestone", detail="won", date=F("deal__decision_date"),
        ).exclude(occurred_at=None).values_list("company_id", "occurred_at"):
            won_events.setdefault(company_id, []).append(occurred_at)
    return outcomes, won_events


def eligible_experiments(campaign_id, day):
    if not campaign_id:
        return Experiment.objects.none()
    return Experiment.objects.filter(
        campaigns__pk=campaign_id, campaigns__status=Campaign.Status.ACTIVE, historical_reference=False, dialer_only=False,
        status=Experiment.Status.ACTIVE, enrollment_start__lte=day, enrollment_stop__gte=day,
    ).order_by("pk")


def assign_copy(prospect, day, at):
    if not prospect.company_id or prospect.test_group:
        return
    candidates = eligible_experiments(prospect.campaign_ref_id, day)
    if prospect.experiment_id:
        candidates = candidates.filter(pk=prospect.experiment_id)
    candidates = list(candidates[:2])
    if len(candidates) != 1:
        return
    experiment = Experiment.objects.select_for_update().get(pk=candidates[0].pk)
    if not eligible_experiments(prospect.campaign_ref_id, day).filter(pk=experiment.pk).exists():
        return
    assignment = assign_company_copy(prospect.company, experiment, at, historical_rows=prospect.__class__.objects.all())
    if assignment:
        prospect.experiment = experiment
        prospect.test_group = assignment.arm
    return assignment


def assign_company_copy(company, experiment, at, *, historical_rows=None):
    """The caller locks the experiment before allocating a company."""
    assignment = CopyAssignment.objects.filter(company=company, experiment=experiment).first()
    if assignment is None:
        prior = {}
        rows = historical_rows.filter(company__isnull=False, experiment=experiment).exclude(
            test_group="",
        ).values_list("company_id", "test_group") if historical_rows is not None else ()
        for company_id, arm in rows:
            prior.setdefault(company_id, set()).add(arm)
        historical = prior.get(company.pk, set())
        if historical and (len(historical) != 1 or not historical <= {"A", "B"}):
            return
        existing = dict(CopyAssignment.objects.filter(experiment=experiment).values_list("company_id", "arm"))
        counted = Counter(existing.values())
        for company_id, arms in prior.items():
            if company_id not in existing and len(arms) == 1 and arms <= {"A", "B"}:
                counted.update(arms)
        if historical:
            arm, = historical
            reason = "Unambiguous historical company assignment"
        elif counted["A"] == counted["B"]:
            arm = SystemRandom().choice(("A", "B"))
            reason = "Random tie between copy arms"
        else:
            arm = "A" if counted["A"] < counted["B"] else "B"
            reason = "Less-populated copy arm by company"
        assignment = CopyAssignment.objects.create(
            company=company, experiment=experiment, arm=arm, assigned_at=at,
            variant=experiment.variant_a if arm == "A" else experiment.variant_b, reason=reason,
            frozen_window_days=experiment.window_days, frozen_classifier=experiment.classifier,
        )
    return assignment


def experiment_results(experiment, at):
    assignments = list(experiment.copyassignment_set.order_by("created_at"))
    activities = Activity.objects.filter(experiment=experiment, company_id__in=[a.company_id for a in assignments]).order_by(
        "occurred_at", "id",
    )
    by_company = {}
    for event in activities:
        by_company.setdefault(event.company_id, []).append(event)
    arms = {"A": [], "B": []}
    milestones, won_events = milestone_outcomes(experiment, by_company, assignments)
    commercial = {"qualified_opportunities", "qualified", "first_paid"}
    if {experiment.classifier, *(a.frozen_classifier for a in assignments)} & commercial:
        from gtm.measurement.events import History
        history = History(at)
    supported = experiment.classifier in CLASSIFIERS and experiment.window_days is not None
    for assignment in assignments:
        events = [event for event in by_company.get(assignment.company_id, []) if event.test_group == assignment.arm
                  and event.occurred_at and (assignment.assigned_at or assignment.created_at) <= event.occurred_at <= at]
        window = assignment.frozen_window_days if assignment.assigned_at else experiment.window_days
        classifier = assignment.frozen_classifier if assignment.assigned_at else experiment.classifier
        measurable = classifier in CLASSIFIERS and window is not None
        first = next((e for e in events if is_exposure(e, assignment.variant, classifier)), None)
        cutoff = first.occurred_at + timedelta(days=window) if first and measurable else None
        assigned = assignment.assigned_at or assignment.created_at
        if measurable and classifier in commercial:
            cutoff = assigned + timedelta(days=window)
        mature = bool(cutoff and cutoff <= at)
        converted = False
        if mature and classifier in commercial:
            outcome = history.first(str(assignment.company_id), "first_paid" if classifier == "first_paid" else "qualified")
            converted = bool(outcome and assigned <= outcome.at <= cutoff)
        elif mature:
            observed = [e for e in events if first.occurred_at <= e.occurred_at <= cutoff]
            converted = any(is_outcome(event, classifier) for event in observed) or any(
                company == assignment.company_id and timezone.localdate(first.occurred_at) < day <= timezone.localdate(cutoff)
                for company, day in milestones.get(classifier, ())
            )
            if classifier == "won_deals" and not converted:
                converted = any(first.occurred_at <= stamp <= cutoff for stamp in won_events.get(assignment.company_id, ()))
        arms[assignment.arm].append({
            "company": str(assignment.company_id), "variant": assignment.variant, "reason": assignment.reason,
            "exposed": first.occurred_at.isoformat() if first else None, "cutoff": cutoff.isoformat() if cutoff else None,
            "mature": mature, "converted": converted if mature else None, "classifier": classifier,
            "window_days": window, "measurable": measurable,
        })
    counts = {}
    for arm, cohort in arms.items():
        measured = [row for row in cohort if not supported or row["classifier"] == experiment.classifier]
        mature = sum(row["mature"] for row in measured)
        converted = sum(row["converted"] is True for row in measured)
        arm_supported = supported or any(row["measurable"] for row in measured)
        counts[arm] = {
            "assigned": len(cohort), "exposed": sum(bool(row["exposed"]) for row in measured),
            "mature": mature if arm_supported else None, "converted": converted if arm_supported else None,
            "rate": converted / mature if mature else None, "cohort": cohort,
        }
    day = timezone.localdate(at)
    eligible = None
    if experiment.enrollment_start and experiment.enrollment_stop and experiment.campaigns.exists():
        eligible = Prospect.objects.filter(
            company__isnull=False, campaign_ref__in=experiment.campaigns.all(), date_added__lte=day,
        ).values("company_id").distinct().count()
    from gtm.measurement.stats import experiment_review, wilson
    for arm in counts.values():
        arm["interval"] = wilson(arm["converted"], arm["mature"]) if supported and arm["mature"] else None
    return {"review": experiment_review(counts, experiment.enrollment_stop, day),
            "arms": counts, "eligible": eligible, "supported": supported,
            "is_rate": experiment.classifier not in COUNT_METRICS}
