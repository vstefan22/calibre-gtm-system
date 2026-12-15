"""Map a GTM work outcome to CRM audit without an additional work submission."""

from zoneinfo import ZoneInfo

from .actions import activity, apply_prospect_action, local_day, outbound, set_schedule
from .apollo import matching_prospect, message_attribution

CRM_PHONE = {
    "crm_voicemail": "Voicemail", "crm_meeting": "Meeting booked", "crm_email_interest": "Slight interest / send email",
    "crm_negative": "Negative", "crm_dnc": "DNC", "crm_callback": "Callback", "crm_wrong_number": "Wrong number", "crm_other": "Other",
    "crm_gatekeeper": "Gatekeeper",
}


def project_operator_outcome(item, value, at, requested_at, touch, actor="", notes="", *, follow_up_at=None,
                             dial_attempt=None, callback_zone="", sync_status="queued"):
    enrollment = item.message.enrollment
    prospect = matching_prospect(enrollment.company_id, enrollment.slot.contact_id)
    if not touch:
        return
    if not prospect:
        if dial_attempt is not None:
            activity(None, "Outbound Touch", at, actor, touch=touch, company=enrollment.company,
                     contact=enrollment.slot.contact, company_label=enrollment.company.name,
                     contact_name=enrollment.slot.contact.name, channel="Phone", notes=notes, sync_status=sync_status,
                     campaign_ref_id=dial_attempt.context["campaign_id"], response=CRM_PHONE.get(value, value))
        return
    attribution = message_attribution(item.message_id)
    attribution.pop("variant", None)
    attribution.pop("message_variant_id", None)
    if dial_attempt is not None:
        attribution = {"campaign_ref_id": dial_attempt.context["campaign_id"], "experiment_id": None,
                       "test_group": "", "variant": ""}
    follow_up_day = follow_up_at.astimezone(ZoneInfo(callback_zone)).date() if callback_zone else (
        follow_up_at.date() if follow_up_at else None
    )
    if item.channel == "call":
        disposition = CRM_PHONE.get(value) or {"no_answer": "No connection", "opt_out": "DNC"}.get(value) or "Other"
        if value in CRM_PHONE and value != "crm_gatekeeper":
            apply_prospect_action(prospect, {
                "action": "phone", "value": disposition, "notes": notes,
                "date": follow_up_day if value == "crm_callback" else local_day(requested_at) if requested_at else None,
                "_touch": {"touch": touch, "sync_status": sync_status, **attribution},
            }, at, actor)
        else:
            outbound(prospect, "Phone", disposition, at, actor, response=disposition, notes=notes, touch=touch,
                     sync_status=sync_status, **attribution)
        if follow_up_at:
            set_schedule(prospect, "Follow Up", follow_up_day)
    else:
        outbound(prospect, "LinkedIn", "LinkedIn message" if value == "linkedin_sent" else "LinkedIn touch", at,
                 actor, touch=touch, sync_status=sync_status, **attribution)
    prospect.save()
