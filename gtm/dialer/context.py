from django.db.models import Count, Q

from gtm.crm.apollo import matching_prospect, message_attribution
from gtm.crm.experiments import assign_company_copy
from gtm.crm.models import Campaign, CopyAssignment, Experiment

from .config import DialerError
from .models import Attempt, CallScript


PREVIEW_OPENER = "How are you handling appointment scheduling today?"
PREVIEW_SCRIPT = (
    "Introduce Calibre and ask about the current workflow.\n"
    "Discovery: Who owns scheduling and where does it break down?\n"
    "Objections: If now is a bad time, ask for a callback."
)


def current_script(scope, campaign, mode):
    scripts = CallScript.objects.filter(scope=scope, campaign=campaign, enabled=True)
    if mode == "simulation":
        return scripts.order_by("-preview_only").first()
    return scripts.filter(preview_only=False).first()


def dial_context(item, scope, mode, at, *, allocate=False, override=""):
    enrollment = item.message.enrollment
    company, contact = enrollment.company, enrollment.slot.contact
    prospect = matching_prospect(company.pk, contact.pk)
    attributed = message_attribution(item.message_id).get("campaign_ref_id")
    current = prospect.campaign_ref_id if prospect else None
    if current and attributed and attributed != current:
        raise DialerError("The contact and outreach message have conflicting campaign mappings.")
    campaign = Campaign.objects.filter(pk=current or attributed).first()
    script = current_script(scope, campaign, mode)
    if script is None:
        if mode != "simulation":
            raise DialerError("Map this task to a campaign with an approved call script.")
        script = CallScript(version="synthetic-v1", opener=PREVIEW_OPENER, script=PREVIEW_SCRIPT)
    if mode != "simulation" and campaign.status != Campaign.Status.ACTIVE:
        raise DialerError("The mapped call campaign is not active.")
    assignment = None
    experiment = script.experiment
    if experiment:
        if allocate:
            experiment = Experiment.objects.select_for_update().get(pk=experiment.pk)
        if not experiment.dialer_only or not experiment.campaigns.filter(pk=campaign.pk).exists():
            raise DialerError("The opener experiment is not assigned to this campaign.")
        assignment = CopyAssignment.objects.filter(company=company, experiment=experiment).first()
        day = at.date()
        eligible = (experiment.status == Experiment.Status.ACTIVE and not experiment.historical_reference
                    and experiment.enrollment_start and experiment.enrollment_stop
                    and experiment.enrollment_start <= day <= experiment.enrollment_stop)
        if allocate and eligible and assignment is None:
            assignment = assign_company_copy(company, experiment, at)
    return {
        "company": company.name, "buyer": contact.name, "role": enrollment.slot.role,
        "work": str(item.pk), "buyer_zone": contact.timezone,
        "campaign": campaign.name if campaign else enrollment.assignment.get_offer_display(),
        "campaign_id": str(campaign.pk) if campaign else None,
        "evidence": enrollment.assignment.screening.evidence.excerpt,
        "evidence_at": enrollment.assignment.screening.evidence.observed_at.isoformat(),
        "prepared_at": at.isoformat(),
        "script_version": script.version, "script": script.script, "disclosure": script.disclosure,
        "experiment_id": str(experiment.pk) if experiment else None,
        "assignment_id": str(assignment.pk) if assignment else None,
        "arm": assignment.arm if assignment else "",
        "assigned_opener": assignment.variant if assignment else script.opener,
        "opener": script.opener if override else assignment.variant if assignment else script.opener,
        "override": override,
        "activity": [
            {"kind": kind, "at": when.isoformat()}
            for kind, when in company.events.order_by("-occurred_at").values_list("kind", "occurred_at")[:8]
        ],
    }


def opener_counts(attempts):
    return list(
        attempts.exclude(context__assignment_id=None).values("context__experiment_id", "context__arm").annotate(
            assigned=Count("pk", filter=Q(authorized_at__isnull=False)),
            target=Count("pk", filter=Q(outcome_receipt__target=True)),
            exposure=Count("pk", filter=Q(outcome_receipt__heard=True)),
            continuation=Count("pk", filter=Q(outcome_receipt__continued=True)),
            meetings=Count("pk", filter=Q(outcome_receipt__value="crm_meeting")),
            no_answer=Count("pk", filter=Q(outcome_receipt__value="no_answer")),
            voicemail=Count("pk", filter=Q(outcome_receipt__value="crm_voicemail")),
            gatekeeper=Count("pk", filter=Q(outcome_receipt__value="crm_gatekeeper")),
        ).order_by("context__experiment_id", "context__arm")
    )
