"""Map a GTM work outcome to CRM audit without an additional work submission."""

from .actions import apply_prospect_action, local_day, outbound, set_schedule
from .apollo import matching_prospect, message_attribution

CRM_PHONE = {
    "crm_voicemail": "Voicemail", "crm_meeting": "Meeting booked", "crm_email_interest": "Slight interest / send email",
    "crm_negative": "Negative", "crm_dnc": "DNC", "crm_callback": "Callback", "crm_wrong_number": "Wrong number", "crm_other": "Other",
}


def project_operator_outcome(item, value, at, requested_at, touch, actor="", notes="", *, follow_up_at=None):
    enrollment = item.message.enrollment
    prospect = matching_prospect(enrollment.company_id, enrollment.slot.contact_id)
    if not prospect or not touch:
        return
    attribution = message_attribution(item.message_id)
    attribution.pop("variant", None)
    if item.channel == "call":
        disposition = CRM_PHONE.get(value) or {"no_answer": "No connection", "opt_out": "DNC"}.get(value) or "Other"
        if value in CRM_PHONE:
            apply_prospect_action(prospect, {
                "action": "phone", "value": disposition, "notes": notes,
                "date": follow_up_at.date() if value == "crm_callback" else local_day(requested_at) if requested_at else None,
                "_touch": {"touch": touch, "sync_status": "queued", **attribution},
            }, at, actor)
        else:
            outbound(prospect, "Phone", disposition, at, actor, response=disposition, notes=notes, touch=touch,
                     sync_status="queued", **attribution)
        if follow_up_at:
            set_schedule(prospect, "Follow Up", follow_up_at.date())
    else:
        outbound(prospect, "LinkedIn", "LinkedIn message" if value == "linkedin_sent" else "LinkedIn touch", at,
                 actor, touch=touch, sync_status="queued", **attribution)
    prospect.save()
