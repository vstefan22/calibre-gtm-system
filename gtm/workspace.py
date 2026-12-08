from datetime import datetime

from django.db import transaction

from .crm.work import CRM_PHONE, project_operator_outcome
from .eligibility import work_reason
from .models import Company, Hold, TouchEvent, WorkItem
from .transitions import enforce_holds, enqueue, opt_out, update_work

OUTCOMES = {
    "no_answer": "No answer",
    "connected": "Connected",
    "wrong_person": "Wrong person",
    "opt_out": "Opted out",
    "needs_review": "Needs review",
    "linkedin_sent": "LinkedIn message sent",
    "follow_up": "Follow-up agreed",
    **CRM_PHONE,
}
CALL_OUTCOMES = {"no_answer", "connected", "wrong_person", "opt_out", "needs_review", "follow_up", *CRM_PHONE}
LINKEDIN_OUTCOMES = {"linkedin_sent", "connected", "wrong_person", "opt_out", "needs_review", "follow_up"}


def action_key(item, action, version=None):
    return f"{action}:{item.pk}:{item.version if version is None else version}"


def lock_item(item_id):
    company_id = WorkItem.objects.values_list("message__enrollment__company_id", flat=True).get(pk=item_id)
    Company.objects.select_for_update().get(pk=company_id)
    return WorkItem.objects.select_for_update().get(pk=item_id)


@transaction.atomic
def start(item_id, key, at):
    item = lock_item(item_id)
    if item.state == WorkItem.State.HELD:
        return item, item.reason
    if key != action_key(item, "start"):
        return item, "The task changed. Review the current state."
    if item.state != WorkItem.State.READY:
        return item, "The task is waiting for remote confirmation or is already closed."
    if reason := work_reason(item, at, require_window=True):
        return item, reason
    update_work(item, WorkItem.State.STARTED)
    return item, ""


def previous_outcome_matches(item, key, value, requested_at, notes):
    if item.outcome != value or key != action_key(item, "outcome", version=item.version - 1):
        return False
    if not TouchEvent.objects.filter(
        message_id=item.message_id, key=f"work:{key}", kind="manual_outcome", details__outcome=value,
    ).exists():
        return False
    if value in CRM_PHONE:
        saved = TouchEvent.objects.get(key=f"work:{key}").details
        stamp = saved.get("requested_at")
        return (datetime.fromisoformat(stamp) if stamp else None) == requested_at and saved.get("notes", "") == notes
    if value != "follow_up":
        return True
    due_at = TouchEvent.objects.filter(key=f"follow-up:{item.pk}", kind="follow_up_requested").values_list(
        "details__due_at", flat=True,
    ).first()
    return bool(due_at and datetime.fromisoformat(due_at) == requested_at)


@transaction.atomic
def outcome(item_id, key, value, at, requested_at=None, actor="", notes=""):
    item = lock_item(item_id)
    event_key = f"work:{key}"
    if item.state == WorkItem.State.DONE:
        if previous_outcome_matches(item, key, value, requested_at, notes):
            return item, ""
        return item, "An outcome is already saved for this task."
    if item.state != WorkItem.State.STARTED:
        return item, item.reason or "Start this task before recording an outcome."
    if key != action_key(item, "outcome"):
        return item, "The task changed. Review the current state."
    allowed = CALL_OUTCOMES if item.channel == "call" else LINKEDIN_OUTCOMES
    if value not in allowed:
        return item, "Choose an outcome for this channel."
    if value == "follow_up" and (requested_at is None or requested_at <= at):
        return item, "Enter a future follow-up date and time."
    if value in {"crm_meeting", "crm_callback"} and requested_at is None:
        return item, "Enter the meeting or callback date."
    if value in CRM_PHONE:
        from .crm.apollo import matching_prospect
        if not matching_prospect(item.message.enrollment.company_id, item.message.enrollment.slot.contact_id):
            return item, "Resolve the CRM prospect before using this disposition."
    enrollment = item.message.enrollment
    company, contact = enrollment.company, enrollment.slot.contact
    event_fields = dict(company=company, contact=contact, message=item.message, occurred_at=at)
    TouchEvent.objects.create(key=event_key, kind="manual_outcome", details={"outcome": value, "requested_at": requested_at.isoformat() if requested_at else None, "notes": notes}, **event_fields)
    touch = None
    if value != "needs_review":
        touch = TouchEvent.objects.create(key=f"actual:{item.pk}", kind=f"actual_{item.channel}", **event_fields)
    item.outcome = value
    item.completed_at = at
    item.save(update_fields=["outcome", "completed_at"])
    update_work(item, WorkItem.State.DONE)
    enqueue("complete", enrollment, item)
    if value == "opt_out":
        opt_out(company, contact, "person", "all", "Operator recorded opt-out")
    elif value == "follow_up":
        TouchEvent.objects.create(
            key=f"follow-up:{item.pk}", kind="follow_up_requested",
            details={"due_at": requested_at.isoformat()}, **event_fields,
        )
        Hold.objects.get_or_create(company=company, reason="Follow-up agreed", until=requested_at, released_at=None)
    elif value in {"connected", "needs_review", "wrong_person"}:
        Hold.objects.get_or_create(company=company, reason=OUTCOMES[value], released_at=None)
    project_operator_outcome(item, value, at, requested_at, touch, actor, notes)
    enforce_holds(company, at)
    return item, ""
