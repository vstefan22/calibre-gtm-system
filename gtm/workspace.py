from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import models, transaction

from .crm.work import CRM_PHONE, project_operator_outcome
from .eligibility import work_reason
from .models import Company, Hold, TouchEvent, WorkItem, WorkspacePreference
from .transitions import enforce_holds, enqueue, opt_out, update_work

OUTCOMES = {
    "no_answer": "No answer",
    "connected": "Connected",
    "wrong_person": "Wrong person",
    "opt_out": "Opted out",
    "needs_review": "Needs review",
    "linkedin_sent": "LinkedIn message sent",
    "follow_up": "Follow-up agreed",
    **{key: label for key, label in CRM_PHONE.items() if key != "crm_gatekeeper"},
}
CALL_OUTCOMES = {"no_answer", "connected", "wrong_person", "follow_up", *CRM_PHONE}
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
    if item.dial_attempts.filter(line_open=True).exists() or item.dial_attempts.filter(wrap_up=True).exists():
        return item, "Open the outstanding call in the dialer."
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
    saved = TouchEvent.objects.filter(
        message_id=item.message_id, key=f"work:{key}", kind="manual_outcome", details__outcome=value,
    ).values_list("details", flat=True).first()
    if saved is None:
        return False
    if "follow_up_at" in saved:
        stamp = saved.get("requested_at")
        requested = requested_at if value == "crm_meeting" else None
        return (datetime.fromisoformat(stamp) if stamp else None) == requested and saved.get("notes", "") == notes
    if value in CRM_PHONE:
        stamp = saved.get("requested_at")
        return (datetime.fromisoformat(stamp) if stamp else None) == requested_at and saved.get("notes", "") == notes
    if value != "follow_up":
        return True
    due_at = TouchEvent.objects.filter(key=f"follow-up:{item.pk}", kind="follow_up_requested").values_list(
        "details__due_at", flat=True,
    ).first()
    return bool(due_at and datetime.fromisoformat(due_at) == requested_at)


@transaction.atomic
def outcome(item_id, key, value, at, requested_at=None, actor="", notes="", *, user=None, operator_zone=None,
            dial_attempt=None, callback_zone="", enqueue_completion=True, sync_status="queued"):
    item = lock_item(item_id)
    event_key = f"work:{key}"
    if item.state == WorkItem.State.DONE:
        if previous_outcome_matches(item, key, value, requested_at, notes):
            return item, ""
        return item, "An outcome is already saved for this task."
    if dial_attempt is None and item.dial_attempts.filter(models.Q(line_open=True) | models.Q(wrap_up=True)).exists():
        return item, "Record the outcome from the dialer."
    if dial_attempt is None and item.state != WorkItem.State.STARTED:
        return item, item.reason or "Start this task before recording an outcome."
    if dial_attempt is None and key != action_key(item, "outcome"):
        return item, "The task changed. Review the current state."
    if dial_attempt is not None and dial_attempt.work_id != item.pk:
        return item, "The call is linked to a different work item."
    is_call = item.channel == "call"
    allowed = CALL_OUTCOMES if is_call else LINKEDIN_OUTCOMES
    if value not in allowed:
        return item, "Choose an outcome for this channel."
    if not is_call and value == "follow_up" and (requested_at is None or requested_at <= at):
        return item, "Enter a future follow-up date and time."
    if value == "crm_meeting" and requested_at is None:
        return item, "Enter the meeting date."
    follow_up_at = None
    if dial_attempt is not None and value == "crm_callback":
        follow_up_at = requested_at
    elif is_call and value != "crm_dnc":
        days = WorkspacePreference.objects.filter(user=user).values_list("follow_up_days", flat=True).first()
        follow_up_at = at.astimezone(operator_zone or ZoneInfo("Europe/Amsterdam")) + timedelta(
            days=days or WorkspacePreference.DEFAULT_FOLLOW_UP_DAYS,
        )
    if is_call and value != "crm_meeting" and not callback_zone:
        requested_at = None
    enrollment = item.message.enrollment
    company, contact = enrollment.company, enrollment.slot.contact
    event_fields = dict(company=company, contact=contact, message=item.message, occurred_at=at)
    details = {"outcome": value, "requested_at": requested_at.isoformat() if requested_at else None, "notes": notes}
    if is_call:
        details["follow_up_at"] = follow_up_at.isoformat() if follow_up_at else None
    if dial_attempt is not None:
        details.update(attempt=str(dial_attempt.pk), callback_zone=callback_zone)
    TouchEvent.objects.create(key=event_key, kind="manual_outcome", details=details, **event_fields)
    touch = None
    if value != "needs_review":
        touch = TouchEvent.objects.create(key=f"actual:{item.pk}", kind=f"actual_{item.channel}", **event_fields)
    item.outcome = value
    item.completed_at = at
    item.follow_up_at = follow_up_at
    item.save(update_fields=["outcome", "completed_at", "follow_up_at"])
    update_work(item, WorkItem.State.DONE)
    if enqueue_completion:
        enqueue("complete", enrollment, item)
    if value == "opt_out":
        opt_out(company, contact, "person", "all", "Operator recorded opt-out")
    elif value == "crm_dnc":
        opt_out(company, contact, "person", "call", "Operator recorded DNC")
    elif value == "follow_up" or callback_zone:
        due_at = follow_up_at or requested_at
        TouchEvent.objects.create(
            key=f"follow-up:{item.pk}", kind="follow_up_requested",
            details={"due_at": due_at.isoformat()}, **event_fields,
        )
        Hold.objects.get_or_create(company=company, reason="Follow-up agreed", until=due_at, released_at=None)
    elif value in {"connected", "needs_review", "wrong_person"}:
        Hold.objects.get_or_create(company=company, reason=OUTCOMES[value], released_at=None)
    project_operator_outcome(
        item, value, at, requested_at, touch, actor, notes, follow_up_at=follow_up_at,
        dial_attempt=dial_attempt, callback_zone=callback_zone, sync_status=sync_status,
    )
    enforce_holds(company, at)
    return item, ""
