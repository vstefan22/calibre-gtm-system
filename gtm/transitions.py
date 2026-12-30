from datetime import datetime, timedelta
from django.db.models import F

from .eligibility import relationship_reason
from .models import (
    Enrollment, Hold, Message, Offer, OutboxAction, Suppression, TouchEvent, WorkItem,
)


def enqueue(operation, enrollment, work=None):
    if operation == "enroll":
        key = f"enroll:{enrollment.pk}:{enrollment.assignment.campaign_version}"
    elif operation == "create_task":
        key = f"task:{work.message.provider_id}:{work.channel}:{work.attempt}"
    else:
        key = f"{operation}:{work.pk if work else enrollment.pk}"
    return OutboxAction.objects.get_or_create(
        key=key, defaults={"operation": operation, "enrollment": enrollment, "work": work},
    )[0]


def update_work(item, state, reason=""):
    if (item.state, item.reason) != (state, reason):
        item.state = state
        item.reason = reason
        item.version += 1
        item.save(update_fields=["state", "reason", "version"])


def cancel_work(item, reason):
    if item.state == WorkItem.State.DONE:
        return
    update_work(item, WorkItem.State.HELD, reason)
    if item.remote_id:
        enqueue("skip", item.message.enrollment, item)


def stop_enrollment(enrollment):
    if enrollment.state in (Enrollment.State.STOPPED, Enrollment.State.FINISHED):
        return
    enrollment.state = Enrollment.State.STOPPING
    enrollment.save(update_fields=["state"])
    if enrollment.remote_id:
        enqueue("stop", enrollment)
        return
    canceled = OutboxAction.objects.filter(
        enrollment=enrollment, operation="enroll", state=OutboxAction.State.QUEUED,
    ).update(state=OutboxAction.State.CANCELED)
    if canceled:
        enrollment.state = Enrollment.State.STOPPED
        enrollment.save(update_fields=["state"])


def enforce_holds(company, at):
    assignment = getattr(company, "assignment", None)
    retired = assignment and assignment.offer not in Offer.values
    for enrollment in Enrollment.objects.filter(company=company).exclude(state="stopped").select_related("slot__contact"):
        if retired or relationship_reason(company, enrollment.slot, "email", at):
            stop_enrollment(enrollment)
    for item in WorkItem.objects.filter(message__enrollment__company=company).exclude(
        state__in=[WorkItem.State.DONE, WorkItem.State.HELD, WorkItem.State.REMOTE_DONE, WorkItem.State.REMOVED],
    ).select_related("message__enrollment__slot__contact"):
        slot = item.message.enrollment.slot
        if reason := ("Opening offer retired" if retired else relationship_reason(company, slot, item.channel, at)):
            cancel_work(item, reason)


def opt_out(company, contact, scope, channel, reason):
    key = {"company": company.identity_key, "person": contact.person_key, "address": contact.email.lower()}[scope]
    Suppression.objects.get_or_create(scope=scope, key=key, channel=channel, defaults={"reason": reason})


def apply_message_update(update, company, at):
    enrollment = Enrollment.objects.select_related("slot__contact").get(pk=update.enrollment_id)
    contact = enrollment.slot.contact
    message, _ = Message.objects.get_or_create(
        provider_id=update.provider_id, defaults={
            "enrollment": enrollment, "step": update.step, "revision": 0,
        },
    )
    if message.enrollment_id != enrollment.pk or message.step != update.step:
        raise ValueError(f"Conflicting simulator message binding: {update.provider_id}")
    TouchEvent.objects.get_or_create(
        key=f"message:{update.provider_id}:{update.revision}",
        defaults={
            "company": company, "contact": contact, "kind": update.kind,
            "occurred_at": update.occurred_at, "message": message, "details": update.details,
        },
    )
    message.revision = max(message.revision, update.revision)
    if update.kind == "sent" and message.sent_at is None:
        message.sent_at = update.occurred_at
    message.save(update_fields=["revision", "sent_at"])
    react_to_update(enrollment, company, contact, update, at)
    from .contacts.models import Discovery
    Discovery.objects.filter(assignment=enrollment.assignment,lease=None).update(
        due=at, ready=False if update.kind in ("reply","ambiguous_reply","opt_out","ooo","complete","referral","hard_bounce") else F("ready"))
    enforce_holds(company, at)


def react_to_update(enrollment, company, contact, update, at):
    kind = update.kind
    if kind == "opt_out":
        opt_out(company, contact, update.details.get("scope", "person"), update.details.get("channel", "all"), "Apollo opt-out")
    elif kind in ("reply", "ambiguous_reply"):
        Hold.objects.get_or_create(company=company, reason="Reply needs review", released_at=None)
    elif kind == "ooo":
        value = update.details.get("return_at")
        until = datetime.fromisoformat(value) if value else update.occurred_at + timedelta(days=7)
        if until > at:
            Hold.objects.get_or_create(company=company, reason="Out of office", until=until, released_at=None)
    elif kind in ("complete", "referral", "hard_bounce"):
        finish_for_handoff(enrollment, update)


def finish_for_handoff(enrollment, update):
    if enrollment.state not in ("active", "scheduled", "finished"):
        return
    if update.kind == "hard_bounce" and update.details.get("alternate_channel"):
        return
    if update.kind == "complete" and not enrollment.messages.filter(sent_at__isnull=False).exists():
        return
    if enrollment.finished_at is None or update.occurred_at < enrollment.finished_at:
        enrollment.finished_at = update.occurred_at
    enrollment.state = Enrollment.State.FINISHED
    enrollment.save(update_fields=["state", "finished_at"])
    if update.kind in ("referral", "hard_bounce") and enrollment.remote_id:
        enqueue("stop", enrollment)
    for item in WorkItem.objects.filter(message__enrollment=enrollment).exclude(
        state__in=[WorkItem.State.DONE, WorkItem.State.HELD, WorkItem.State.REMOTE_DONE, WorkItem.State.REMOVED],
    ):
        cancel_work(item, "Cadence ended")
