import re
from datetime import timedelta

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from gtm.models import Company, OutboxAction

from .models import ApolloBinding


SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,120}")
STATE = OutboxAction.State
BASE = "https://api.apollo.io/api/v1/tasks/"


def frozen_binding(item, contact):
    binding = ApolloBinding.objects.filter(
        work=item, tenant=settings.DIALER_APOLLO_TENANT, task_id=item.remote_id, contact_id=contact.apollo_id,
    ).first()
    if not binding or not binding.tenant or not binding.evidence_ref or not SAFE_ID.fullmatch(binding.task_id):
        return {}
    return {"provider": "apollo", "tenant": binding.tenant, "task_id": binding.task_id,
            "contact_id": binding.contact_id, "type": "call", "message_id": str(item.message_id),
            "round": item.message.enrollment.round, "evidence": binding.evidence_ref}


def read_task(response, binding):
    if response.status_code != 200:
        return "unresolved"
    payload = response.json()
    task = payload.get("task", payload)
    if task.get("id") != binding["task_id"]:
        return "unresolved"
    if task.get("deleted") is True:
        return "removed"
    person = task.get("contact") or {}
    if (task.get("contact_id") or person.get("id")) != binding["contact_id"] or task.get("type") != "call":
        return "unresolved"
    return {"completed": "externally_completed", "skipped": "skipped", "scheduled": "scheduled"}.get(
        task.get("status"), "unresolved",
    )


@transaction.atomic
def claim_apollo(action_id, company_id, at):
    Company.objects.select_for_update().get(pk=company_id)
    action = OutboxAction.objects.select_for_update().get(pk=action_id)
    if action.lease_until and action.lease_until > at:
        return None
    if action.state not in {STATE.QUEUED, STATE.DISPATCHING, STATE.UNCERTAIN}:
        return None
    first = action.state == STATE.QUEUED
    action.state = STATE.DISPATCHING if first else STATE.UNCERTAIN
    action.lease_until = at + timedelta(minutes=2)
    action.attempts += 1
    action.save(update_fields=["state", "lease_until", "attempts"])
    return action, first


@transaction.atomic
def mark_apollo(action, result, delay=30, *, read_only_retry=False):
    current = OutboxAction.objects.select_for_update().get(pk=action.pk)
    if current.lease_until != action.lease_until:
        return
    resolved = result in {"confirmed", "externally_completed", "removed", "skipped"}
    current.state = STATE.CONFIRMED if resolved else STATE.QUEUED if read_only_retry else STATE.UNCERTAIN
    current.lease_until = None if resolved else timezone.now() + timedelta(seconds=delay)
    current.payload = {**current.payload, "dialer_result": result}
    current.save(update_fields=["state", "lease_until", "payload"])


def dispatch_apollo():
    if not (settings.DIALER_MODE == "live" and settings.DIALER_LIVE_APPROVED and
            settings.DIALER_APOLLO_APPROVED and settings.DIALER_APOLLO_KEY and settings.DIALER_APOLLO_TENANT):
        return False
    at = timezone.now()
    candidates = OutboxAction.objects.filter(
        operation="complete", payload__dialer_binding__provider="apollo",
        payload__dialer_binding__tenant=settings.DIALER_APOLLO_TENANT,
        state__in=[STATE.QUEUED, STATE.DISPATCHING, STATE.UNCERTAIN], attempts__lt=6,
    ).select_related("enrollment").order_by("created_at")
    action = next((row for row in candidates[:20] if not row.lease_until or row.lease_until <= at), None)
    if not action:
        return False
    claim = claim_apollo(action.pk, action.enrollment.company_id, at)
    if not claim:
        return False
    action, first = claim
    binding = action.payload["dialer_binding"]
    task_id = binding["task_id"]
    if not SAFE_ID.fullmatch(task_id) or action.work.remote_id != task_id:
        mark_apollo(action, "unresolved")
        return True
    headers = {"x-api-key": settings.DIALER_APOLLO_KEY, "accept": "application/json"}
    write_started = False
    try:
        response = requests.get(BASE + task_id, headers=headers, timeout=(3, 5), allow_redirects=False)
        result = read_task(response, binding)
        if first and result == "scheduled":
            if OutboxAction.objects.filter(work=action.work, operation="skip").exists():
                result = "unresolved"
            else:
                write_started = True
                response = requests.post(BASE + task_id + "/complete", headers=headers, json={},
                                         timeout=(3, 5), allow_redirects=False)
                result = read_task(response, binding)
                if result == "externally_completed":
                    result = "confirmed"
        if response.status_code == 429:
            hint = response.headers.get("Retry-After", "")
            delay = min(max(int(hint), 30), 3600) if hint.isascii() and hint.isdigit() and len(hint) < 8 else 60
            mark_apollo(action, "unresolved", delay, read_only_retry=first and not write_started)
        else:
            mark_apollo(action, result)
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        mark_apollo(action, "unresolved", read_only_retry=first and not write_started)
    return True
