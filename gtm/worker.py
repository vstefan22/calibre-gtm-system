from datetime import timedelta

from django.db import transaction
from django.db.models import Case, IntegerField, Value, When
from django.db.models.functions import Coalesce

from .crm.apollo import log_sync, prepare_personalization, project_message_event, pull_tasks
from .crm.staging import drain_stages
from .blog.jobs import drain as drain_blog
from .linkedin.jobs import drain as drain_editorial
from .networking.services import drain as drain_networking
from .networking.providers import provider_name
from .eligibility import enrollment_reason, feed_reason, work_reason
from .models import Company, Enrollment, FeedCoverage, OutboxAction, SimulatedApolloUpdate, WorkItem
from .planning import schedule
from .simulator import SimulatedApollo, UncertainWrite
from .transitions import apply_message_update, cancel_work, enqueue, stop_enrollment, update_work

State = OutboxAction.State
SEND_UPDATES = ("sent", "complete", "hard_bounce", "scheduled")


def refresh_events(adapter, at):
    updates = SimulatedApolloUpdate.objects.filter(processed_at=None, occurred_at__lte=at)
    if "sends" not in adapter.coverage:
        updates = updates.exclude(kind__in=SEND_UPDATES)
    if "replies" not in adapter.coverage:
        updates = updates.filter(kind__in=SEND_UPDATES)
    for update_id in updates.order_by("provider_id", "revision").values_list("pk", flat=True):
        ingest_update(update_id, at)
    for feed in adapter.coverage:
        FeedCoverage.objects.update_or_create(feed=feed, defaults={"observed_at": at})


@transaction.atomic
def ingest_update(update_id, at):
    update = SimulatedApolloUpdate.objects.select_related("enrollment").get(pk=update_id)
    company = Company.objects.select_for_update().get(pk=update.enrollment.company_id)
    update.refresh_from_db()
    if update.processed_at:
        return
    apply_message_update(update, company, at)
    project_message_event(update)
    if update.kind == "scheduled":
        Enrollment.objects.filter(pk=update.enrollment_id, state=Enrollment.State.ACTIVE).update(
            state=Enrollment.State.SCHEDULED,
        )
    update.processed_at = at
    update.save(update_fields=["processed_at"])


def prepare_action(action, at):
    if action.operation == "update_contact":
        return not feed_reason(at, "contacts") and prepare_personalization(action)
    enrollment = action.enrollment
    if action.operation == "enroll":
        if enrollment.state != Enrollment.State.PENDING:
            return False
        return not enrollment_reason(enrollment, at)
    if action.operation == "create_task":
        item = action.work
        if item.state != WorkItem.State.PENDING:
            return False
        if reason := work_reason(item, at, check_coverage=False):
            cancel_work(item, reason)
            return False
        return not feed_reason(at, "sends", "replies", "tasks")
    return True


@transaction.atomic
def claim(action_id, company_id, at):
    # All company mutations take the company lock before the action row.
    if not Company.objects.select_for_update(skip_locked=True).filter(pk=company_id).first():
        return None
    action = OutboxAction.objects.select_for_update(skip_locked=True).filter(pk=action_id, state=State.QUEUED).first()
    if not action:
        return None
    if not prepare_action(action, at):
        if action.operation == "create_task" and action.work.state == WorkItem.State.HELD:
            action.state = State.CANCELED
            action.save(update_fields=["state"])
        return None
    action.state = State.DISPATCHING
    action.lease_until = at + timedelta(minutes=2)
    action.attempts += 1
    action.save(update_fields=["state", "lease_until", "attempts"])
    return action


@transaction.atomic
def confirm(action_id, company_id, remote, at):
    Company.objects.select_for_update().get(pk=company_id)
    action = OutboxAction.objects.select_for_update().get(pk=action_id)
    if action.state not in (State.DISPATCHING, State.UNCERTAIN):
        return
    action.state = State.CONFIRMED
    action.remote_id = remote.remote_id
    action.lease_until = None
    if action.payload.get("dialer_binding"):
        action.payload = {**action.payload, "dialer_result": "removed" if remote.status == "deleted" else "confirmed"}
    action.save(update_fields=["state", "remote_id", "lease_until", "payload"])
    if action.operation in {"update_contact", "complete", "skip"}:
        log_sync(action, at, "simulated_removed" if remote.status == "deleted" else "simulated_confirmed")
    enrollment = action.enrollment
    if action.operation == "enroll":
        enrollment.remote_id = remote.remote_id
        stale = enrollment.state == Enrollment.State.STOPPING or enrollment_reason(enrollment, at)
        enrollment.state = Enrollment.State.STOPPING if stale else Enrollment.State.ACTIVE
        enrollment.save(update_fields=["remote_id", "state"])
        if stale:
            stop_enrollment(enrollment)
    elif action.operation == "create_task":
        item = action.work
        item.remote_id = remote.remote_id
        item.save(update_fields=["remote_id"])
        reason = item.reason if item.state == WorkItem.State.HELD else work_reason(item, at, check_coverage=False)
        if reason:
            cancel_work(item, reason)
        else:
            update_work(item, WorkItem.State.READY)
    elif action.operation == "stop" and enrollment.state != Enrollment.State.FINISHED:
        enrollment.state = Enrollment.State.STOPPED
        enrollment.save(update_fields=["state"])


def reconcile(adapter, at):
    OutboxAction.objects.filter(state=State.DISPATCHING, lease_until__lte=at).exclude(
        payload__contains={"dialer_binding": {"provider": "apollo"}},
    ).update(
        state=State.UNCERTAIN, lease_until=None,
    )
    for action in OutboxAction.objects.filter(state=State.UNCERTAIN).exclude(
        payload__contains={"dialer_binding": {"provider": "apollo"}},
    ).select_related("enrollment"):
        feed = "contacts" if action.operation == "update_contact" else "tasks" if action.work_id else "enrollments"
        if feed not in adapter.coverage:
            continue
        if remote := adapter.lookup(action):
            confirm(action.pk, action.scoped_company_id or action.enrollment.company_id, remote, at)


def dispatch(adapter, at):
    candidates = OutboxAction.objects.filter(state=State.QUEUED).exclude(
        payload__contains={"dialer_binding": {"provider": "apollo"}},
    ).annotate(priority=Case(
        When(operation__in=["stop", "skip"], then=Value(0)),
        default=Value(1), output_field=IntegerField(),
    ), company_id=Coalesce("scoped_company_id", "enrollment__company_id")).order_by("priority", "created_at")
    for action_id, company_id in candidates.values_list("pk", "company_id"):
        action = claim(action_id, company_id, at)
        if not action:
            continue
        try:
            remote = adapter.perform(action)
        except UncertainWrite:
            OutboxAction.objects.filter(pk=action.pk, state=State.DISPATCHING).update(
                state=State.UNCERTAIN, lease_until=None,
            )
        else:
            confirm(action.pk, company_id, remote, at)


def run_worker(at, adapter=None):
    adapter = adapter or SimulatedApollo()
    refresh_events(adapter, at)
    pull_tasks(adapter, at)
    reconcile(adapter, at)
    drain_stages(at)
    drain_editorial(at)
    drain_blog(at)
    schedule(at)
    dispatch(adapter, at)
    if provider_name() == "fixture":
        drain_networking(at, provider="fixture")
