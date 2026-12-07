from collections import Counter
from datetime import timedelta
from random import SystemRandom

from django.db import transaction
from django.utils import timezone

from gtm.models import Company

from .models import Activity, CopyAssignment, Experiment

CLASSIFIERS = {"reply", "positive_reply", "meeting", "qualified"}


def eligible_experiments(campaign, day):
    return [
        experiment for experiment in Experiment.objects.filter(
            status__iexact="Running", enrollment_start__lte=day, enrollment_stop__gte=day,
        ).order_by("pk")
        if campaign and campaign in experiment.eligible_campaigns
    ]


def assign_copy(prospect, day):
    if not prospect.company_id or prospect.test or prospect.test_group:
        return
    candidates = eligible_experiments(prospect.campaign, day)
    if len(candidates) != 1:
        return
    experiment = Experiment.objects.select_for_update().get(pk=candidates[0].pk)
    if experiment.pk not in {record.pk for record in eligible_experiments(prospect.campaign, day)}:
        return
    assignment = CopyAssignment.objects.filter(company=prospect.company, experiment=experiment).first()
    if assignment is None:
        historical = set(prospect.__class__.objects.filter(
            company=prospect.company, test=experiment.code,
        ).exclude(test_group="").values_list("test_group", flat=True))
        if historical and (len(historical) != 1 or not historical <= {"A", "B"}):
            return
        counted = Counter(CopyAssignment.objects.filter(experiment=experiment).values_list("arm", flat=True))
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
            company=prospect.company, experiment=experiment, arm=arm,
            variant=experiment.variant_a if arm == "A" else experiment.variant_b, reason=reason,
        )
    prospect.test = experiment.code
    prospect.test_group = assignment.arm
    return assignment


def experiment_results(experiment, at):
    from .models import Deal, Prospect

    assignments = list(experiment.copyassignment_set.order_by("created_at"))
    activities = Activity.objects.filter(test=experiment.code, company_id__in=[a.company_id for a in assignments]).order_by(
        "occurred_at", "id",
    )
    by_company = {}
    for event in activities:
        by_company.setdefault(event.company_id, []).append(event)
    arms = {"A": [], "B": []}
    qualified = set(Deal.objects.filter(
        company_id__in=by_company, qualified_date__isnull=False,
    ).values_list("company_id", "qualified_date"))
    supported = experiment.classifier in CLASSIFIERS and experiment.window_days is not None
    for assignment in assignments:
        events = [event for event in by_company.get(assignment.company_id, []) if event.test_group == assignment.arm
                  and event.occurred_at and assignment.created_at <= event.occurred_at <= at]
        first = next((e for e in events if e.kind.casefold() == "outbound touch" and e.variant == assignment.variant), None)
        cutoff = first.occurred_at + timedelta(days=experiment.window_days) if first and supported else None
        mature = bool(cutoff and cutoff <= at)
        converted = False
        if mature:
            observed = [e for e in events if first.occurred_at <= e.occurred_at <= cutoff]
            if experiment.classifier == "qualified":
                converted = any(
                    company == assignment.company_id and timezone.localdate(first.occurred_at) < day <= timezone.localdate(cutoff)
                    for company, day in qualified
                )
            else:
                converted = any(
                    (experiment.classifier == "reply" and e.kind.casefold() == "reply")
                    or (experiment.classifier == "positive_reply" and e.kind.casefold() == "reply" and e.response.casefold() == "positive")
                    or (experiment.classifier == "meeting" and e.kind.casefold() == "meeting booked")
                    for e in observed
                )
        arms[assignment.arm].append({
            "company": str(assignment.company_id), "variant": assignment.variant, "reason": assignment.reason,
            "exposed": first.occurred_at.isoformat() if first else None, "cutoff": cutoff.isoformat() if cutoff else None,
            "mature": mature, "converted": converted if mature else None,
        })
    counts = {}
    for arm, cohort in arms.items():
        mature = sum(row["mature"] for row in cohort)
        converted = sum(row["converted"] is True for row in cohort)
        counts[arm] = {
            "assigned": len(cohort), "exposed": sum(bool(row["exposed"]) for row in cohort),
            "mature": mature if supported else None, "converted": converted if supported else None,
            "rate": converted / mature if mature else None, "cohort": cohort,
        }
    day = timezone.localdate(at)
    eligible = None
    if experiment.eligible_campaigns and experiment.enrollment_start and experiment.enrollment_stop:
        eligible = Prospect.objects.filter(
            company__isnull=False, campaign__in=experiment.eligible_campaigns, date_added__lte=day,
        ).values("company_id").distinct().count()
    return {"arms": counts, "eligible": eligible, "supported": supported}
