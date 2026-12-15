from datetime import datetime, timedelta, timezone as utc_zone
from hashlib import sha256
from hmac import compare_digest
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from gtm.eligibility import work_reason
from gtm.models import OutboxAction, TouchEvent, WorkItem
from gtm.transitions import update_work
from gtm.workspace import lock_item, outcome
from gtm.workspace_queries import TASKS, task_reasons

from .apollo import frozen_binding
from .config import DialerError, destination, profile, recording_policy
from .context import dial_context
from .models import Attempt, Leg, Observation


TERMINAL = frozenset({"completed", "no-answer", "busy", "failed", "canceled"})
STATUS_RANK = {"queued": 0, "initiated": 1, "ringing": 2, "in-progress": 3}


def owned_attempts(operator):
    if operator.get_username() != settings.DIALER_OPERATOR:
        return Attempt.objects.none()
    return Attempt.objects.filter(operator=operator, scope=settings.DIALER_SCOPE)


def lock_operator(operator_id):
    get_user_model().objects.select_for_update().get(pk=operator_id)


def grant_value(attempt):
    return f"{attempt.pk}.{salted_hmac('dialer-grant-v1', str(attempt.request_id) + str(attempt.pk), algorithm='sha256').hexdigest()}"


def grant_digest(raw):
    return sha256(raw.encode()).hexdigest()


def eligible(item, at, mode):
    if item.channel != "call" or item.state not in {WorkItem.State.READY, WorkItem.State.STARTED}:
        raise DialerError(item.reason or "This call task is no longer available.")
    if reason := work_reason(item, at, require_window=True):
        raise DialerError(reason)
    return destination(item, mode)


def next_prospect(attempt, operator, at):
    mode, _, _ = profile(operator)
    if attempt.line_open or not attempt.outcome_receipt or settings.DIALER_PAUSED:
        return None
    blocked = Attempt.objects.filter(line_open=True).values("work_id")
    pending = Attempt.objects.filter(wrap_up=True).values("work_id")
    queue = TASKS.filter(channel="call", state="ready", due_at__lte=at, reason="").exclude(
        pk__in=blocked,
    ).exclude(pk__in=pending).exclude(pk=attempt.work_id).order_by("due_at", "pk")
    for start in range(0, queue.count(), 40):
        items = list(queue[start:start + 40])
        reasons = task_reasons(items, at)
        for item in items:
            if reasons[item.pk]:
                continue
            try:
                destination(item, mode)
                context = dial_context(item, settings.DIALER_SCOPE, mode, at)
            except DialerError:
                continue
            return {"work": str(item.pk), "buyer": context["buyer"], "company": context["company"], "role": context["role"]}
    return None


@transaction.atomic
def reserve(operator, item_id, request_id, at, override=""):
    mode, account, caller = profile(operator)
    if settings.DIALER_PAUSED:
        raise DialerError("New dials are paused. Outstanding calls can still be recovered.")
    lock_operator(operator.pk)
    scope = settings.DIALER_SCOPE
    owned = owned_attempts(operator)
    if existing := owned.filter(request_id=request_id).first():
        if existing.work_id != item_id or existing.context.get("override") != override:
            raise DialerError("This request already identifies a different attempt.")
        return existing, False
    if existing := owned.filter(line_open=True).first():
        return existing, False
    item = lock_item(item_id)
    phone = eligible(item, at, mode)
    if existing := owned.filter(wrap_up=True).order_by("created_at").first():
        return existing, False
    if Attempt.objects.filter(work=item).filter(line_open=True).exists() or Attempt.objects.filter(work=item, wrap_up=True).exists():
        raise DialerError("This task already has an outstanding call.")
    context = dial_context(item, scope, mode, at, allocate=True, override=override)
    context["recording_policy"] = recording_policy(mode)
    context["retention_days"] = 1 if mode == "simulation" else settings.DIALER_RETENTION_DAYS
    contact = item.message.enrollment.slot.contact
    binding = {}
    if mode == "simulation" and item.remote_id and item.remote_id.startswith("sim-"):
        binding = {"tenant": account, "task_id": item.remote_id, "contact_id": contact.apollo_id,
                   "type": "call", "message_id": str(item.message_id), "round": item.message.enrollment.round}
    elif mode == "live":
        binding = frozen_binding(item, contact)
    attempt = Attempt(
        scope=scope, mode=mode, operator=operator, work=item, request_id=request_id,
        expires_at=timezone.now() + timedelta(seconds=45), identity=f"gtm_{operator.pk}_{request_id.hex}",
        account=account, caller_id=caller, destination=phone, context=context, binding=binding,
    )
    attempt.grant_digest = grant_digest(grant_value(attempt))
    attempt.save(force_insert=True)
    return attempt, True


@transaction.atomic
def claim_grant(attempt_id, raw, account, identity, parent_sid, at):
    candidate = Attempt.objects.filter(pk=attempt_id).first()
    if candidate is None or not compare_digest(candidate.grant_digest, grant_digest(raw)) or not compare_digest(
            grant_value(candidate), raw):
        return None, "invalid"
    lock_operator(candidate.operator_id)
    item = lock_item(candidate.work_id)
    attempt = Attempt.objects.select_for_update().get(pk=attempt_id)
    if attempt.account != account or attempt.identity != identity or attempt.scope != settings.DIALER_SCOPE:
        return None, "invalid"
    if attempt.authorized_at:
        parent = attempt.legs.filter(kind="parent").first()
        return attempt, "replay" if parent and parent.sid == parent_sid else "rejected"
    if not attempt.line_open or attempt.expires_at <= timezone.now():
        return attempt, "rejected"
    try:
        if settings.DIALER_PAUSED:
            raise DialerError("New dials are paused.")
        mode, configured_account, caller_id = profile(attempt.operator)
        if (mode, configured_account, caller_id) != (attempt.mode, account, attempt.caller_id):
            raise DialerError("Voice configuration changed before dialing.")
        if eligible(item, at, attempt.mode) != attempt.destination:
            raise DialerError("The contact phone changed before dialing.")
    except DialerError as exc:
        resolve(attempt, "setup_failed", at, str(exc))
        return attempt, "rejected"
    try:
        with transaction.atomic():
            Leg.objects.create(attempt=attempt, mode=attempt.mode, account=account, sid=parent_sid,
                               kind="parent", status="initiated")
    except IntegrityError:
        return attempt, "invalid"
    attempt.authorized_at = at
    attempt.state = "dialing"
    attempt.save(update_fields=["authorized_at", "state"])
    update_work(item, WorkItem.State.STARTED)
    return attempt, "authorized"


def resolve(attempt, state, at, issue=""):
    attempt.state, attempt.line_open, attempt.ended_at, attempt.issue = state, False, at, issue
    attempt.save(update_fields=["state", "line_open", "ended_at", "issue"])


@transaction.atomic
def cancel_reservation(operator, attempt_id, at):
    lock_operator(operator.pk)
    attempt = owned_attempts(operator).select_for_update().get(pk=attempt_id)
    if attempt.authorized_at is None and attempt.line_open:
        resolve(attempt, "setup_failed", at, "Dial authorization was never used.")
    return attempt


@transaction.atomic
def observe(attempt_id, account, sid, kind, status, at, *, parent_sid=None, sequence=None, readback=False):
    attempt = Attempt.objects.select_for_update().get(pk=attempt_id)
    parent = attempt.legs.filter(kind="parent").first()
    if not parent or account != attempt.account or (kind == "child" and parent.sid != parent_sid):
        Observation.objects.get_or_create(attempt=attempt, key=f"conflict:{sid}", defaults={
            "evidence": {"kind": "correlation", "sid": sid, "parent": parent_sid},
        })
        return False
    if status not in TERMINAL and status not in STATUS_RANK:
        return False
    evidence = {"sid": sid, "leg": kind, "status": status, "sequence": sequence}
    key = f"{kind}:{sid}:{'read' if readback else sequence}:{status}"
    Observation.objects.get_or_create(attempt=attempt, key=key, defaults={"evidence": evidence})
    try:
        with transaction.atomic():
            leg, _ = Leg.objects.get_or_create(mode=attempt.mode, account=account, sid=sid, defaults={
                "attempt": attempt, "kind": kind, "status": status,
            })
    except IntegrityError:
        return False
    if leg.attempt_id != attempt.pk or leg.kind != kind:
        Observation.objects.get_or_create(attempt=attempt, key=f"bound-elsewhere:{sid}", defaults={"evidence": evidence})
        return False
    if leg.status != status and leg.status in TERMINAL and not readback:
        if status in TERMINAL and attempt.line_open:
            attempt.issue = "Provider terminal events disagree. Reconcile this call."
            attempt.save(update_fields=["issue"])
        return True
    if (status not in TERMINAL and (leg.status in TERMINAL or
            STATUS_RANK[status] < STATUS_RANK.get(leg.status, 0))) or (
            not readback and sequence is not None and sequence < leg.sequence and status not in TERMINAL):
        return True
    leg.status = status
    if sequence is not None:
        leg.sequence = max(leg.sequence, sequence)
    leg.save(update_fields=["status", "sequence"])
    if kind == "child" and attempt.line_open:
        if attempt.legs.filter(kind="child").count() > 1:
            attempt.issue = "Multiple destination legs found. Review the provider call records."
            attempt.state = "uncertain"
        elif not attempt.issue:
            attempt.state = {"in-progress": "connected", "ringing": "ringing"}.get(status, "dialing")
        if status == "in-progress" and attempt.answered_at is None:
            attempt.answered_at = at
        attempt.wrap_up = True
        attempt.save(update_fields=["state", "issue", "answered_at", "wrap_up"])
    return True


@transaction.atomic
def finish_readback(attempt_id, at, provider_child_sids, *, reviewed_empty=False):
    item = lock_item(Attempt.objects.values_list("work_id", flat=True).get(pk=attempt_id))
    attempt = Attempt.objects.select_for_update().get(pk=attempt_id)
    if not attempt.line_open:
        return attempt
    legs = list(attempt.legs.all())
    children = [leg for leg in legs if leg.kind == "child"]
    attempt.reconciled_at = at
    attempt.save(update_fields=["reconciled_at"])
    if any(leg.kind == "parent" and leg.status in TERMINAL for leg in legs) and (
            set(provider_child_sids) == {leg.sid for leg in children} and
            all(leg.status in TERMINAL for leg in children)):
        if len(children) > 1:
            resolve(attempt, "ended", at, "Multiple destination legs found. Review provider records.")
        elif children:
            resolve(attempt, children[0].status, at)
        elif attempt.mode != "simulation" and not reviewed_empty:
            attempt.state = "uncertain"
            attempt.issue = "Parent ended with no visible destination leg. Check provider evidence before clearing the line."
            attempt.save(update_fields=["state", "issue"])
        else:
            resolve(attempt, "setup_failed", at, "The parent ended without a destination leg.")
            if item.state == WorkItem.State.STARTED:
                update_work(item, WorkItem.State.READY)
    return attempt


def callback_time(local, zone, occurrence):
    try:
        wall = datetime.fromisoformat(local)
        tz = ZoneInfo(zone)
        if wall.tzinfo is not None:
            raise ValueError
        candidates = sorted({
            match for fold in (0, 1)
            if (match := wall.replace(tzinfo=tz, fold=fold).astimezone(utc_zone.utc))
            .astimezone(tz).replace(tzinfo=None) == wall
        })
    except (ValueError, ZoneInfoNotFoundError):
        raise DialerError("Enter the agreed local date, time and time zone.") from None
    if not candidates or (len(candidates) == 2 and occurrence not in ("first", "second")):
        raise DialerError("Choose a valid local time and specify first or second occurrence if the clocks repeat.")
    return candidates[-1] if occurrence == "second" else candidates[0]


@transaction.atomic
def disposition(operator, attempt_id, key, value, at, **data):
    lock_operator(operator.pk)
    owned = owned_attempts(operator)
    candidate = owned.get(pk=attempt_id)
    item = lock_item(candidate.work_id)
    attempt = owned.select_for_update().get(pk=attempt_id)
    receipt = {"value": value, **data}
    if attempt.outcome_receipt:
        if attempt.outcome_key == key and attempt.outcome_receipt == receipt:
            return attempt
        raise DialerError("An outcome is already saved for this call.")
    if attempt.line_open or not attempt.wrap_up:
        raise DialerError("Resolve the call before saving its outcome.")
    if Attempt.objects.filter(outcome_key=key).exists():
        raise DialerError("This operation key belongs to a different call.")
    target, heard, continued = data["target"], data["heard"], data["continued"]
    if (heard is True and target is not True) or (continued is True and heard is not True):
        raise DialerError("Confirm a target conversation and opener exposure before recording continuation.")
    if value in {"crm_voicemail", "crm_gatekeeper", "no_answer", "crm_wrong_number"} and target is True:
        raise DialerError("This outcome is not a live conversation with the target.")
    requested_at = None
    zone = ""
    if value == "crm_callback":
        zone = data["callback_zone"]
        requested_at = callback_time(data["callback_local"], zone, data["callback_occurrence"])
        if requested_at <= at:
            raise DialerError("Enter a future agreed callback time.")
    elif value == "crm_meeting":
        requested_at = callback_time(data["meeting_date"] + "T12:00", data["operator_zone"], "")
    can_complete = bool(
        attempt.binding.get("task_id") and attempt.binding["task_id"] == item.remote_id
        and item.state == WorkItem.State.STARTED
        and not OutboxAction.objects.filter(work=item, operation="skip").exists()
    )
    previous_state = item.state
    sync_state = "queued" if can_complete else {
        WorkItem.State.REMOVED: "removed", WorkItem.State.REMOTE_DONE: "externally_completed",
        WorkItem.State.HELD: "blocked",
    }.get(previous_state, "not_applicable" if not attempt.binding else "unresolved")
    _, notice = outcome(
        item.pk, f"dialer:{key}", value, at, requested_at, operator.get_username(), data["notes"],
        user=operator, operator_zone=ZoneInfo(data["operator_zone"]),
        dial_attempt=attempt, callback_zone=zone, enqueue_completion=can_complete, sync_status=sync_state,
    )
    if notice:
        raise DialerError(notice)
    attempt.touch = TouchEvent.objects.get(key=f"actual:{item.pk}")
    attempt.outcome_key, attempt.outcome_receipt, attempt.wrap_up, attempt.sync_state = key, receipt, False, sync_state
    attempt.outbox = OutboxAction.objects.filter(work=item, operation="complete").first() if can_complete else None
    if attempt.outbox_id:
        attempt.outbox.payload = {"dialer_binding": attempt.binding}
        attempt.outbox.save(update_fields=["payload"])
    attempt.save(update_fields=["touch", "outcome_key", "outcome_receipt", "wrap_up", "sync_state", "outbox"])
    return attempt
