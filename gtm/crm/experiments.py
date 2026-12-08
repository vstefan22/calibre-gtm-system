from collections import Counter
from datetime import timedelta
from random import SystemRandom

from django.db import transaction
from django.utils import timezone

from gtm.models import Company

from .models import Activity, Campaign, CopyAssignment, Experiment

CLASSIFIERS = {"reply", "positive_reply", "meeting", "qualified"}


def eligible_experiments(campaign_id, day):
    if not campaign_id:
        return Experiment.objects.none()
    return Experiment.objects.filter(
        campaigns__pk=campaign_id, campaigns__status=Campaign.Status.ACTIVE, historical_reference=False,
        status__iexact="Running", enrollment_start__lte=day, enrollment_stop__gte=day,
    ).order_by("pk")


def assign_copy(prospect, day, at):
    if not prospect.company_id or prospect.experiment_id or prospect.test_group:
        return
    candidates = eligible_experiments(prospect.campaign_ref_id, day)
    candidates = list(candidates[:2])
    if len(candidates) != 1:
        return
    experiment = Experiment.objects.select_for_update().get(pk=candidates[0].pk)
    if not eligible_experiments(prospect.campaign_ref_id, day).filter(pk=experiment.pk).exists():
        return
    assignment = CopyAssignment.objects.filter(company=prospect.company, experiment=experiment).first()
    if assignment is None:
        prior = {}
        for company_id, arm in prospect.__class__.objects.filter(
            company__isnull=False, experiment=experiment,
        ).exclude(test_group="").values_list("company_id", "test_group"):
            prior.setdefault(company_id, set()).add(arm)
        historical = prior.get(prospect.company_id, set())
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
            company=prospect.company, experiment=experiment, arm=arm, assigned_at=at,
            variant=experiment.variant_a if arm == "A" else experiment.variant_b, reason=reason,
            frozen_window_days=experiment.window_days, frozen_classifier=experiment.classifier,
        )
    prospect.experiment = experiment
    prospect.test_group = assignment.arm
    return assignment


def experiment_results(experiment, at):
    from .models import Deal, Prospect

    assignments = list(experiment.copyassignment_set.order_by("created_at"))
    activities = Activity.objects.filter(experiment=experiment, company_id__in=[a.company_id for a in assignments]).order_by(
        "occurred_at", "id",
    )
    by_company = {}
    for event in activities:
        by_company.setdefault(event.company_id, []).append(event)
    arms = {"A": [], "B": []}
    qualified = set(Deal.objects.filter(
        experiment=experiment, company_id__in=by_company, qualified_date__isnull=False,
    ).values_list("company_id", "qualified_date"))
    supported = experiment.classifier in CLASSIFIERS and experiment.window_days is not None
    for assignment in assignments:
        events = [event for event in by_company.get(assignment.company_id, []) if event.test_group == assignment.arm
                  and event.occurred_at and (assignment.assigned_at or assignment.created_at) <= event.occurred_at <= at]
        first = next((e for e in events if e.kind.casefold() == "outbound touch" and e.variant == assignment.variant), None)
        window = assignment.frozen_window_days if assignment.assigned_at else experiment.window_days
        classifier = assignment.frozen_classifier if assignment.assigned_at else experiment.classifier
        measurable = classifier in CLASSIFIERS and window is not None
        cutoff = first.occurred_at + timedelta(days=window) if first and measurable else None
        mature = bool(cutoff and cutoff <= at)
        converted = False
        if mature:
            observed = [e for e in events if first.occurred_at <= e.occurred_at <= cutoff]
            if classifier == "qualified":
                converted = any(
                    company == assignment.company_id and timezone.localdate(first.occurred_at) < day <= timezone.localdate(cutoff)
                    for company, day in qualified
                )
            else:
                converted = any(
                    (classifier == "reply" and e.kind.casefold() in {"reply", "reply received"})
                    or (classifier == "positive_reply" and e.kind.casefold() in {"reply", "reply received"} and e.response.casefold() == "positive")
                    or (classifier == "meeting" and e.kind.casefold() == "meeting booked")
                    for e in observed
                )
        arms[assignment.arm].append({
            "company": str(assignment.company_id), "variant": assignment.variant, "reason": assignment.reason,
            "exposed": first.occurred_at.isoformat() if first else None, "cutoff": cutoff.isoformat() if cutoff else None,
            "mature": mature, "converted": converted if mature else None, "classifier": classifier,
            "window_days": window, "measurable": measurable,
        })
    counts = {}
    for arm, cohort in arms.items():
        mature = sum(row["mature"] for row in cohort)
        converted = sum(row["converted"] is True for row in cohort)
        arm_supported = supported or any(row["measurable"] for row in cohort)
        counts[arm] = {
            "assigned": len(cohort), "exposed": sum(bool(row["exposed"]) for row in cohort),
            "mature": mature if arm_supported else None, "converted": converted if arm_supported else None,
            "rate": converted / mature if mature else None, "cohort": cohort,
        }
    day = timezone.localdate(at)
    eligible = None
    if experiment.enrollment_start and experiment.enrollment_stop and experiment.campaigns.exists():
        eligible = Prospect.objects.filter(
            company__isnull=False, campaign_ref__in=experiment.campaigns.all(), date_added__lte=day,
        ).values("company_id").distinct().count()
    return {"arms": counts, "eligible": eligible, "supported": supported}
