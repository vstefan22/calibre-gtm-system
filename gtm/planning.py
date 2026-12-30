from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Max

from .calendar import business_days, shift_months
from .eligibility import (
    ACTIVE_ENROLLMENTS, OPEN_ENROLLMENTS, SIMULATED_SEQUENCES, call_due, campaign_reason,
    feed_reason, relationship_reason, work_reason,
)
from .intake import latest_evidence, screen
from .models import Company, Enrollment, OutboxAction, Reentry, Screening, TouchEvent, WorkItem
from .transitions import enforce_holds, enqueue


def schedule(at):
    for company_id in Company.objects.filter(assignment__isnull=False).values_list("pk", flat=True):
        schedule_company(company_id, at)


@transaction.atomic
def schedule_company(company_id, at):
    company = Company.objects.select_for_update().get(pk=company_id)
    assignment = company.assignment
    enforce_holds(company, at)
    enrollments = Enrollment.objects.filter(company=company).select_related("slot__contact")
    current = enrollments.filter(state__in=OPEN_ENROLLMENTS).first()
    if current:
        plan_tasks(current, at)
        return
    if not company.domain.endswith(".example"):
        return
    if assignment.offer not in SIMULATED_SEQUENCES:
        return
    if OutboxAction.objects.filter(
        enrollment__company=company, operation="stop", state__in=["queued", "dispatching", "uncertain"],
    ).exists():
        return
    latest = enrollments.order_by("-round", "-created_at").first()
    if latest is None:
        if not campaign_reason(company, assignment, at):
            for slot in company.roster.filter(ended_at=None).order_by("recommendation__position","rank"):
                if enroll(company, assignment, slot, 1, at):
                    break
        return
    if latest.round == 1 and latest.finished_at:
        plan_handoff(company, assignment, latest, at)
    if not enrollments.filter(state__in=OPEN_ENROLLMENTS).exists():
        plan_reentry(company, assignment, enrollments, at)


def enroll(company, assignment, slot, round_number, at):
    if slot is None or not slot.contact.email or not slot.contact.email.endswith(".example"):
        return False
    from .contacts.rules import imported_role
    if not hasattr(slot,"recommendation") and not imported_role(assignment.offer,slot.role):
        return False
    buyer = getattr(slot, "recommendation", None)
    if buyer and (not buyer.job.released or buyer.job.workflow != "email_first" or buyer.excluded
                  or buyer.email_status != "verified" or not buyer.position):
        return False
    if relationship_reason(company, slot, "email", at) or feed_reason(at, "replies", "enrollments"):
        return False
    enrollment = Enrollment.objects.create(company=company, assignment=assignment, slot=slot, round=round_number)
    enqueue("enroll", enrollment)
    return True


def plan_handoff(company, assignment, latest, at):
    accelerated = TouchEvent.objects.filter(
        message__enrollment=latest, kind__in=("referral", "hard_bounce"), occurred_at=latest.finished_at,
    ).exists()
    due = latest.finished_at if accelerated else business_days(latest.finished_at, 2)
    if at < due or campaign_reason(company, assignment, at):
        return
    next_slots = company.roster.filter(ended_at=None).exclude(
        contact_id__in=Enrollment.objects.filter(company=company, round=1).values("slot__contact_id")
    ).order_by("recommendation__position","rank")
    if not hasattr(latest.slot, "recommendation"):
        next_slots = next_slots.filter(rank__gt=latest.slot.rank)
    for slot in next_slots:
        if enroll(company, assignment, slot, latest.round, at):
            break


def plan_reentry(company, assignment, enrollments, at):
    last_executive = enrollments.filter(slot__executive=True).order_by("-round", "-created_at").first()
    if not last_executive:
        last_executive = enrollments.order_by("-round", "-created_at").first()
    if not last_executive:
        return
    touches = TouchEvent.objects.filter(contact=last_executive.slot.contact, company=company).filter(
        kind__in=["sent", "actual_call", "actual_linkedin"],
    )
    last_touch = touches.aggregate(last=Max("occurred_at"))["last"]
    if not last_touch:
        return
    requested = TouchEvent.objects.filter(
        contact=last_executive.slot.contact, company=company, kind="follow_up_requested",
    ).order_by("-occurred_at").first()
    due = datetime.fromisoformat(requested.details["due_at"]) if requested else shift_months(last_touch, 3)
    entry, _ = Reentry.objects.get_or_create(enrollment=last_executive, defaults={"due_at": due})
    if entry.disposition == "Released":
        return
    entry.due_at = due
    if at < due:
        entry.save(update_fields=["due_at"])
        return
    round_number = last_executive.round + 1
    evidence = latest_evidence(company)
    entry.screening = screen(evidence, "reentry", round_number)
    result = entry.screening.results.get(assignment.offer, {})
    entry.disposition = (
        relationship_reason(company, last_executive.slot, "email", at)
        or ("Fresh reason to re-engage required" if not evidence.facts.get("reentry_reason") else "")
        or ("Assigned offer requires a passing re-screen" if result.get("status") != Screening.Result.PASS else "")
        or campaign_reason(company, assignment, at)
    )
    if not entry.disposition:
        released = enroll(company, assignment, last_executive.slot, round_number, at)
        entry.disposition = "Released" if released else "Waiting for channel eligibility and fresh coverage"
    entry.save(update_fields=["due_at", "screening", "disposition"])


def plan_tasks(enrollment, at):
    if enrollment.state not in ACTIVE_ENROLLMENTS or feed_reason(at, "sends", "replies", "tasks"):
        return
    message = enrollment.messages.filter(step=1, sent_at__isnull=False).order_by("sent_at").first()
    if not message:
        return
    local_due = call_due(message.sent_at, enrollment.slot.contact.timezone)
    linkedin_due = message.sent_at + timedelta(days=1)
    call = plan_task(enrollment, message, "call", local_due, at)
    if call and call.state == WorkItem.State.DONE and call.outcome in ("no_answer", "crm_voicemail") and call.follow_up_at:
        followup = plan_task(enrollment, message, "call", call.follow_up_at, at, attempt=2)
        if followup:
            call = followup
    if call and call.due_at.date() == linkedin_due.date():
        linkedin_due += timedelta(days=1)
    if call and call.state in (WorkItem.State.PENDING, WorkItem.State.READY, WorkItem.State.STARTED):
        return
    if call and enrollment.company.events.filter(message=message, kind="actual_call", occurred_at__date=at.date()).exists():
        return
    plan_task(enrollment, message, "linkedin", linkedin_due, at)


def plan_task(enrollment, message, channel, due, at, attempt=1):
    if not due or due > at:
        return None
    existing = message.work.filter(channel=channel, attempt=attempt).first()
    if existing:
        return existing
    item = WorkItem(message=message, channel=channel, due_at=due, attempt=attempt)
    if work_reason(item, at):
        return None
    item.save()
    enqueue("create_task", enrollment, item)
    return item
