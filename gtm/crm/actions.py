from datetime import datetime

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from gtm.calendar import business_days
from gtm.intake import digest, serialize_intake
from gtm.eligibility import hold_reason, suppressed
from gtm.models import Company, Hold
from gtm.transitions import enforce_holds, opt_out

from .campaigns import planning_campaign
from .choices import NEXT_ACTIONS
from .experiments import assign_copy
from .importer import AMSTERDAM, domain_of
from .models import ActionReceipt, Activity, CopyAssignment, Deal, Prospect, ProspectVariant

STATES = ("New", "Active Outreach", "Engaged", "Converted to Opportunity", "Disqualified", "Paused")
CALLS = ("No connection", "Voicemail", "Meeting booked", "Slight interest / send email", "Negative", "DNC", "Callback", "Wrong number", "Other")
LINKEDIN = {
    "request": "Connection Request Sent - No Note", "request_with_note": "Connection Request Sent - With Note",
    "accepted": "Connection Accepted", "opening": "Opening Message Sent", "follow_up": "Follow-Up Message Sent", "inmail": "InMail Sent",
}
MILESTONES = {
    "fit_offered": ("Fit Check", "fit_offered_date"), "fit_accepted": ("Fit Check", "fit_accepted_date"),
    "fit_completed": ("Fit Check", "fit_completed_date"), "assessment_offered": ("Assessment", "assessment_offered_date"),
    "assessment_sold": ("Assessment", "assessment_sold_date"), "proposal_sent": ("Proposal", "proposal_date"),
    "decision": ("Decision", None), "won": ("Closed Won", "decision_date"), "lost": ("Closed Lost", "decision_date"),
}


class Conflict(ValidationError):
    pass


def business_on_or_after(day):
    return day if day.weekday() < 5 else business_days(day, 1)


def local_day(at):
    return at.astimezone(AMSTERDAM).date()


def time_fields(at, zone):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    if not zone:
        return {}
    try:
        local = at.astimezone(ZoneInfo(zone))
    except (ValueError, ZoneInfoNotFoundError):
        return {}
    hour = local.hour
    bucket = ("Before 08:00" if hour < 8 else "16:00+" if hour >= 16
              else f"{hour // 2 * 2:02d}:00–{hour // 2 * 2 + 2:02d}:00")
    return {"buyer_local_time": local.isoformat(), "time_bucket": bucket}


def activity(prospect, kind, at, actor, **details):
    fields = {}
    if prospect:
        fields = {
            "prospect": prospect, "company": prospect.company, "contact": prospect.contact,
            "company_label": prospect.company_name, "contact_name": prospect.contact_name,
            "campaign_ref_id": prospect.campaign_ref_id, "experiment_id": prospect.experiment_id, "test_group": prospect.test_group,
            "buyer_role": prospect.buyer_role, "buyer_zone": prospect.buyer_zone,
        }
        experiment_id = details.get("experiment_id", prospect.experiment_id)
        arm = details.get("test_group", prospect.test_group)
        if "variant" not in details and prospect.company_id and experiment_id and arm:
            variant = CopyAssignment.objects.filter(
                company_id=prospect.company_id, experiment_id=experiment_id, arm=arm,
            ).values_list("variant", flat=True).first()
            fields["variant"] = variant or ""
        if kind == "Outbound Touch":
            if details.get("message_text"):
                assignment = prospect.message_assignments.filter(
                    channel=details.get("channel"), assigned_at__lte=at, variant__copy=details["message_text"].strip(),
                ).select_related("variant").first()
                if assignment:
                    fields["message_variant"] = assignment.variant
                    if not details.get("variant") and not fields.get("variant"):
                        fields["variant"] = assignment.variant.name
            fields.update(time_fields(at, prospect.buyer_zone))
    base = {"date": local_day(at), "occurred_at": at, "kind": kind, "actor": actor, "source": "operator"}
    return Activity.objects.create(**(base | fields | details))


def execute_once(key, payload, callback):
    checksum = digest(payload)

    def verify(receipt):
        if receipt.digest != checksum:
            raise Conflict("Operation key already identifies different input.")
        return receipt.result

    existing = ActionReceipt.objects.filter(key=key).first()
    if existing:
        return verify(existing)
    # Reserve the key before executing an action. Concurrent replays wait on its unique insert.
    receipt, created = ActionReceipt.objects.get_or_create(key=key, defaults={"digest": checksum, "result": {}})
    if not created:
        return verify(receipt)
    receipt.result = callback()
    receipt.save(update_fields=["result"])
    return receipt.result


def initialize(prospect, at):
    day = local_day(at)
    for field, value in {
        "status": "New", "next_action": "Reach Out", "next_action_date": business_on_or_after(day),
        "date_added": day,
    }.items():
        if not getattr(prospect, field):
            setattr(prospect, field, value)
    assign_copy(prospect, day, at)
    prospect.save()


def set_schedule(prospect, action, day):
    prospect.next_action, prospect.next_action_date = action, day


def pause(prospect):
    prospect.status = "Paused"
    set_schedule(prospect, "No Action", None)


def outbound(prospect, channel, detail, at, actor, **extra):
    if prospect.status in ("", "New"):
        prospect.status = "Active Outreach"
    route = {"Phone": "call", "Email": "email", "LinkedIn": "linkedin"}.get(channel)
    blocked = prospect.company_id and (
        hold_reason(prospect.company, at) or (route and prospect.contact_id and suppressed(prospect.company, prospect.contact, route))
    )
    if not blocked and prospect.status not in ("Paused", "Disqualified", "Converted to Opportunity"):
        set_schedule(prospect, "Follow Up", business_days(local_day(at), 3))
    return activity(prospect, "Outbound Touch", at, actor, channel=channel, detail=detail, **extra)


def apply_opt_out(prospect, channel, at, actor, notes):
    from gtm.models import Suppression

    if channel not in {"Email", "Phone", "LinkedIn"}:
        raise ValidationError("Select Email, Phone or LinkedIn.")
    key = {"Email": "email", "Phone": "call", "LinkedIn": "linkedin"}[channel]
    if prospect.company_id and prospect.contact_id:
        opt_out(prospect.company, prospect.contact, "person", key, "CRM operator recorded opt-out")
        enforce_holds(prospect.company, at)
    elif channel == "Email" and prospect.email:
        Suppression.objects.get_or_create(
            scope="address", key=prospect.email.strip().lower(), channel="email",
            defaults={"reason": "CRM operator recorded opt-out"},
        )
        if prospect.company_id:
            enforce_holds(prospect.company, at)
    else:
        raise ValidationError("Resolve the affected contact before applying this opt-out.")
    activity(prospect, "Opt Out", at, actor, channel=channel, notes=notes)


def meeting(prospect, action, day, at, actor, notes, next_action=None):
    prospect.status = "Engaged"
    if action == "Meeting Booked":
        if not day:
            raise ValidationError("A meeting date is required.")
        set_schedule(prospect, "Attend a meeting", day)
    elif action in {"Meeting No-show", "Meeting Cancelled"}:
        set_schedule(prospect, "Book a meeting", business_on_or_after(local_day(at)))
    elif action == "Meeting Held" and next_action:
        set_schedule(prospect, next_action, day)
    elif action == "Meeting Held" and prospect.next_action == "Attend a meeting":
        set_schedule(prospect, "", None)
    if action == "Meeting Booked" and day:
        notes = f"Meeting on {day.isoformat()}" + ("\n" + notes if notes else "")
    return activity(prospect, action, at, actor, notes=notes)


def valid_linkedin(value):
    from urllib.parse import urlsplit

    try:
        url = urlsplit(value)
        return url.scheme == "https" and url.hostname in ("www.linkedin.com", "linkedin.com") and bool(
            url.path.startswith("/in/") and url.path.strip("/").count("/") == 1 and len(url.path.strip("/")) > 3
        )
    except ValueError:
        return False


def linkedin_action(prospect, action, data, at, actor):
    if action not in LINKEDIN or not valid_linkedin(prospect.linkedin):
        raise ValidationError("An in-scope LinkedIn action and personal profile URL are required.")
    text, notes = data.get("text", ""), data.get("notes", "")
    if action.startswith("request") and prospect.linkedin_status in ("Pending", "Connected"):
        raise Conflict("A request is already pending or accepted.")
    if action in ("opening", "follow_up") and prospect.linkedin_status != "Connected":
        raise ValidationError("This message requires a connected profile.")
    if action in ("request_with_note", "opening", "follow_up", "inmail") and not text.strip():
        raise ValidationError("Enter the exact message text.")
    if action == "accepted":
        prospect.linkedin_status = "Connected"
        activity(prospect, "Connection Accepted", at, actor, channel="LinkedIn", detail=LINKEDIN[action], notes=notes)
    else:
        if action.startswith("request"):
            prospect.linkedin_status = "Pending"
        extra = {"variant": data["variant"]} if data.get("variant") else {}
        outbound(prospect, "LinkedIn", LINKEDIN[action], at, actor, message_text=text, notes=notes, **extra)


def convert(prospect, at, actor):
    if not prospect.company_id:
        raise ValidationError("Resolve the buying company before conversion.")
    linked = list(Deal.objects.select_for_update().filter(company=prospect.company).order_by("id")[:2])
    if len(linked) > 1:
        raise Conflict("This company has multiple historical deals. Review Opportunities before conversion.")
    if linked:
        deal = linked[0]
        if prospect.status != "Converted to Opportunity" and not deal.campaign_ref_id and prospect.campaign_ref_id:
            deal.campaign_ref_id = prospect.campaign_ref_id
            deal.experiment_id = deal.experiment_id or prospect.experiment_id
            deal.save(update_fields=["campaign_ref", "experiment"])
    else:
        if Deal.objects.filter(company=None, company_label__iexact=prospect.company_name).exists():
            raise Conflict("Review the existing unlinked opportunity before converting this company.")
        deal = Deal.objects.create(
            company=prospect.company, legacy_slot=prospect.company, company_label=prospect.company_name,
            qualified_date=local_day(at), stage="Qualified", campaign_ref_id=prospect.campaign_ref_id,
            experiment_id=prospect.experiment_id, buyer_role=prospect.buyer_role,
        )
    if prospect.status != "Converted to Opportunity":
        prospect.status = "Converted to Opportunity"
        activity(prospect, "Converted to Opportunity", at, actor, deal=deal,
                 campaign_ref_id=deal.campaign_ref_id, experiment_id=deal.experiment_id)
    return deal


def apply_prospect_action(prospect, data, at, actor):
    command = data["action"]
    at = data.get("occurred_at") or at
    day, notes = data.get("date"), data.get("notes", "")
    if command == "initialize":
        initialize(prospect, at)
        activity(prospect, "Lead initialized", at, actor)
    elif command == "status":
        status = data.get("value")
        if status not in STATES:
            raise ValidationError("Choose a supported prospect status.")
        if status == "Converted to Opportunity":
            return convert(prospect, at, actor)
        prospect.status = status
        if status == "Disqualified":
            set_schedule(prospect, "No Action", None)
            if notes:
                prospect.disqualification_reason = notes
        activity(prospect, "Prospect status updated", at, actor, detail=status, notes=notes)
    elif command == "outbound":
        channel = data.get("channel")
        if channel not in {"Email", "Other"}:
            raise ValidationError("Use the channel-specific action for Phone or LinkedIn.")
        outbound(prospect, channel, "Email Sent" if channel == "Email" else data.get("value", "Other"),
                 at, actor, notes=notes, message_text=data.get("text", ""))
    elif command == "phone":
        disposition = data.get("value")
        if disposition not in CALLS or (disposition in {"Callback", "Meeting booked"} and not day):
            raise ValidationError("Select a phone disposition and provide the required date.")
        outbound(prospect, "Phone", disposition, at, actor, response=disposition, notes=notes, **data.get("_touch", {}))
        if disposition == "Meeting booked":
            meeting(prospect, "Meeting Booked", day, at, actor, notes)
        elif disposition == "Slight interest / send email":
            prospect.status = "Engaged"
            set_schedule(prospect, "Reach Out", business_on_or_after(local_day(at)))
        elif disposition in {"Negative", "DNC", "Wrong number"}:
            pause(prospect)
            if disposition == "DNC":
                apply_opt_out(prospect, "Phone", at, actor, notes)
        elif disposition == "Callback":
            set_schedule(prospect, "Follow Up", day)
    elif command == "reply":
        channel = data.get("channel")
        response = data.get("value")
        text = data.get("text", "")
        if channel not in {"Email", "Phone", "LinkedIn", "Inbound", "Other"} or not text.strip() or response not in {
            "Positive", "Neutral", "Referral", "Negative", "Other",
        } or (channel == "Other" and not notes.strip()):
            raise ValidationError("Enter the exact reply, type, and channel. Other requires the source in Notes.")
        if response in {"Positive", "Neutral", "Referral"}:
            prospect.status = "Engaged"
            if response in {"Positive", "Referral"}:
                set_schedule(prospect, "Book a meeting" if response == "Positive" else "Reach Out", business_on_or_after(local_day(at)))
        activity(prospect, "Reply Received", at, actor, channel=channel, response=response, message_text=text, notes=notes)
        if prospect.company_id:
            Hold.objects.get_or_create(company=prospect.company, reason="CRM reply needs review", released_at=None)
            enforce_holds(prospect.company, at)
    elif command == "opt_out":
        apply_opt_out(prospect, data.get("channel"), at, actor, notes)
    elif command == "meeting":
        action = data.get("value")
        next_action = data.get("next_action")
        if action not in {"Meeting Booked", "Meeting Held", "Meeting No-show", "Meeting Cancelled"} or (
            next_action and next_action not in NEXT_ACTIONS
        ):
            raise ValidationError("Choose a supported meeting disposition or next action.")
        meeting(prospect, action, day, at, actor, notes, next_action)
    elif command == "linkedin":
        linkedin_action(prospect, data.get("value"), data, at, actor)
    elif command == "note":
        if not notes.strip():
            raise ValidationError("Enter a note before saving.")
        activity(prospect, "Note added", at, actor, notes=notes.strip())
    else:
        raise ValidationError("Choose a supported CRM action.")
    return None


@transaction.atomic
def prospect_command(pk, data, key, at, actor):
    def execute():
        reference = Prospect.objects.get(pk=pk)
        if reference.company_id:
            Company.objects.select_for_update().get(pk=reference.company_id)
        prospect = Prospect.objects.select_for_update().get(pk=pk)
        deal = apply_prospect_action(prospect, data, at, actor)
        if data["action"] != "note":
            prospect.save()
        return {"prospect": str(pk), "deal": str(deal.pk) if deal else None}

    return execute_once(key, {"prospect": str(pk), "actor": actor, **{k: str(v) if isinstance(v, datetime) or hasattr(v, "isoformat") else v
                         for k, v in data.items()}}, execute)


@transaction.atomic
def deal_command(pk, action, notes, key, at, actor):
    if action not in MILESTONES:
        raise ValidationError("Choose a supported milestone.")
    if action == "lost" and not notes.strip():
        raise ValidationError("A lost reason is required.")
    def execute():
        deal = Deal.objects.select_for_update().get(pk=pk)
        stage, field = MILESTONES[action]
        if field and getattr(deal, field) is None:
            setattr(deal, field, local_day(at))
        deal.stage = stage
        if action == "lost":
            deal.lost_reason = notes
        deal.save()
        activity(None, "Opportunity milestone", at, actor, deal=deal, company=deal.company,
                 company_label=deal.company_label, campaign_ref_id=deal.campaign_ref_id,
                 experiment_id=deal.experiment_id, detail=action, notes=notes)
        return {"deal": str(pk), "notice": "Contracted revenue is unknown." if action == "won" and deal.contracted_revenue is None else ""}
    return execute_once(key, {"deal": str(pk), "action": action, "notes": notes, "actor": actor}, execute)


@transaction.atomic
def edit_prospect(pk, changes, key, at, actor, *, connection_sent=False):
    from .importer import company_contact

    def execute():
        reference = Prospect.objects.filter(pk=pk).first() if pk else None
        if reference and reference.company_id:
            Company.objects.select_for_update().get(pk=reference.company_id)
        prospect = Prospect.objects.select_for_update().get(pk=pk) if pk else Prospect()
        previous_linkedin = prospect.linkedin
        if "status" in changes and changes["status"] in {"Disqualified", "Converted to Opportunity"}:
            raise ValidationError("Use the controlled status action for Disqualified or Converted to Opportunity.")
        campaign = changes.get("campaign_ref")
        if "campaign_ref" in changes and getattr(campaign, "pk", None) != prospect.campaign_ref_id:
            if campaign:
                planning_campaign(campaign.pk)
            if prospect.experiment_id and not prospect.experiment.campaigns.filter(pk=getattr(campaign, "pk", None)).exists():
                prospect.experiment = None
                prospect.test_group = ""
        explicit_experiment = "experiment" in changes
        experiment = changes.get("experiment")
        new_campaign_id = getattr(campaign, "pk", None) if "campaign_ref" in changes else prospect.campaign_ref_id
        experiment_changed = explicit_experiment and getattr(experiment, "pk", None) != prospect.experiment_id
        if experiment_changed and experiment and not experiment.campaigns.filter(pk=new_campaign_id).exists():
            raise ValidationError("Choose an experiment configured for the lead’s campaign.")
        if experiment_changed:
            prospect.test_group = ""
        for field, value in changes.items():
            setattr(prospect, field, value)
        if not pk and not any((prospect.contact_name, prospect.website, prospect.email, prospect.linkedin)):
            raise ValidationError("Enter a contact name, email, website or LinkedIn URL.")
        if not pk or not prospect.company_id or not prospect.contact_id:
            company, contact, _ = company_contact(
                {**prospect.__dict__, "company_label": prospect.unresolved_company_name},
                str(prospect.company_id or ""),
            )
            if not prospect.company_id or prospect.company_id == getattr(company, "pk", None):
                prospect.company, prospect.contact = company, contact
                if company:
                    prospect.unresolved_company_name = ""
        if not pk:
            initialize(prospect, at)
        elif (explicit_experiment and experiment) or ("campaign_ref" in changes and not explicit_experiment):
            assign_copy(prospect, local_day(at), at)
        if pk and "campaign_ref" in changes:
            ProspectVariant.objects.filter(prospect=prospect, variant__campaign__isnull=False).exclude(
                variant__campaign_id=prospect.campaign_ref_id,
            ).update(variant=None)
        prospect.save()
        if (connection_sent and prospect.linkedin_autolog and not previous_linkedin and prospect.linkedin
                and prospect.status in {"New", "Active Outreach"} and prospect.linkedin_status in {"", "Not Sent"}):
            linkedin_action(prospect, "request", {}, at, actor)
            prospect.save()
        activity(prospect, "Prospect edited" if pk else "Lead initialized", at, actor)
        return {"prospect": str(prospect.pk)}
    return execute_once(key, {"id": str(pk), "actor": actor, "changes": {k: str(v) for k, v in changes.items()},
                              "connection_sent": connection_sent}, execute)


AI_FIELDS = {"contact_name", "buyer_role", "linkedin", "personalization", "industry",
             "employee_count", "country", "software", "email"}


def validate_ai(prospect, changes):
    from .forms import ProspectForm

    accepted = {}
    if not isinstance(changes, list) or not changes:
        raise ValidationError("Supply at least one reviewed field with its expected value.")
    for entry in changes:
        if not isinstance(entry, dict) or set(entry) != {"field", "expected", "value"}:
            raise ValidationError("Each change needs field, expected and value.")
        field = entry["field"]
        if field not in AI_FIELDS or field in accepted:
            raise ValidationError("Field is outside the preview allowlist or is repeated.")
        if getattr(prospect, field) != entry["expected"]:
            raise Conflict("Prospect changed since the proposal was prepared.")
        if field == "email" and (prospect.email or not prospect.contact or not prospect.contact.apollo_id
                                 or prospect.contact.email.lower() != str(entry["value"]).lower()):
            raise ValidationError("Email requires an empty field and matching saved Apollo contact evidence.")
        accepted[field] = entry["value"]
    form = ProspectForm(data=accepted, partial=True)
    if not form.is_valid():
        raise ValidationError(form.errors)
    return form.validated_data


@transaction.atomic
def review_ai(pk, company_id, changes, key, at, actor, *, apply=False):
    def validate():
        reference = Prospect.objects.filter(pk=pk).first() if pk else None
        if reference and reference.company_id:
            Company.objects.select_for_update().get(pk=reference.company_id)
        prospect = Prospect.objects.select_for_update().get(pk=pk) if pk else Prospect(id=None)
        if str(prospect.company_id or "") != (company_id or ""):
            raise Conflict("Prospect identity changed.")
        return validate_ai(prospect, changes)

    if not apply:
        accepted = validate()
        return {"preview": True, "fields": list(accepted)}

    def execute():
        accepted = validate()
        # This is explicit operator approval. The normal initializer and audit run only during apply.
        from uuid import uuid5
        result = edit_prospect(pk, accepted, uuid5(key, "reviewed-ai"), at, actor)
        return {**result, "fields": list(accepted)}
    return execute_once(key, {"id": str(pk), "company_id": company_id, "changes": changes, "actor": actor}, execute)
