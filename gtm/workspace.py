from django.db import transaction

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
}
CALL_OUTCOMES = {"no_answer", "connected", "wrong_person", "opt_out", "needs_review", "follow_up"}
LINKEDIN_OUTCOMES = {"linkedin_sent", "connected", "wrong_person", "opt_out", "needs_review", "follow_up"}


def action_key(item, action):
    return f"{action}:{item.pk}:{item.version}"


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


@transaction.atomic
def outcome(item_id, key, value, at, requested_at=None):
    item = lock_item(item_id)
    event_key = f"work:{key}"
    if item.outcome == value and TouchEvent.objects.filter(key=event_key).exists():
        return item, ""
    if item.state != WorkItem.State.STARTED:
        return item, item.reason or "Start this task before recording an outcome."
    if key != action_key(item, "outcome"):
        return item, "The task changed. Review the current state."
    allowed = CALL_OUTCOMES if item.channel == "call" else LINKEDIN_OUTCOMES
    if value not in allowed:
        return item, "Choose an outcome for this channel."
    if value == "follow_up" and (requested_at is None or requested_at <= at):
        return item, "Enter a future follow-up date and time."
    enrollment = item.message.enrollment
    company, contact = enrollment.company, enrollment.slot.contact
    event_fields = dict(company=company, contact=contact, message=item.message, occurred_at=at)
    TouchEvent.objects.create(key=event_key, kind="manual_outcome", details={"outcome": value}, **event_fields)
    if value != "needs_review":
        TouchEvent.objects.create(key=f"actual:{item.pk}", kind=f"actual_{item.channel}", **event_fields)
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
    enforce_holds(company, at)
    return item, ""
