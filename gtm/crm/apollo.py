from django.core.exceptions import ValidationError
from django.db import transaction

from gtm.eligibility import work_reason
from gtm.intake import digest
from gtm.models import Company, OutboxAction, SimulatedApolloUpdate, TouchEvent, WorkItem
from gtm.transitions import cancel_work, update_work

from .actions import Conflict, activity, execute_once, outbound
from .models import Activity, ApolloContactSnapshot, ApolloTask, OutboundReceipt, Prospect

PREVIEW_FIELD = "calibre_personalization"


def matching_prospect(company_id, contact_id):
    prospects = list(Prospect.objects.filter(company_id=company_id, contact_id=contact_id).select_related("company", "contact")[:2])
    return prospects[0] if len(prospects) == 1 else None


def personalization_preview(prospect):
    if not prospect.company_id or not prospect.contact_id or not prospect.email or not prospect.personalization.strip():
        return {"status": "skipped", "reason": "A resolved contact, email and personalization text are required."}
    contacts = ApolloContactSnapshot.objects.filter(email__iexact=prospect.email.strip())
    if contacts.count() != 1:
        return {"status": "skipped", "reason": "Exactly one matching saved Apollo contact is required."}
    remote = contacts.get()
    if prospect.contact.apollo_id and prospect.contact.apollo_id != remote.remote_id:
        return {"status": "skipped", "reason": "Saved Apollo contact ID and email disagree."}
    token = digest([str(prospect.pk), remote.remote_id, prospect.email.lower(), prospect.personalization, PREVIEW_FIELD])
    return {
        "status": "ready", "preview_token": token, "contact_id": remote.remote_id, "field": PREVIEW_FIELD,
        "already_synced": remote.fields.get(PREVIEW_FIELD) == prospect.personalization,
    }


@transaction.atomic
def queue_personalizations(selections, key, actor):
    def execute():
        results = []
        prospects = list(Prospect.objects.filter(pk__in=[entry["id"] for entry in selections]).select_related("contact"))
        companies = sorted({entry.company_id for entry in prospects if entry.company_id})
        list(Company.objects.select_for_update().filter(pk__in=companies).order_by("pk"))
        by_id = {str(entry.pk): entry for entry in prospects}
        for selection in selections:
            prospect = by_id.get(selection["id"])
            if not prospect:
                results.append({"id": selection["id"], "status": "error", "reason": "Prospect no longer exists."})
                continue
            current = personalization_preview(prospect)
            if current.get("preview_token") != selection["preview_token"]:
                results.append({"id": selection["id"], "status": "error", "reason": "Preview is stale or no unique saved contact exists."})
                continue
            if current["already_synced"]:
                results.append({"id": selection["id"], "status": "skipped", "reason": "Already synchronized."})
                continue
            action, _ = OutboxAction.objects.get_or_create(
                key=f"crm-personalization:{key}:{prospect.pk}",
                defaults={
                    "operation": "update_contact", "scoped_company": prospect.company, "contact": prospect.contact,
                    "payload": {
                        "prospect": str(prospect.pk), "contact_id": current["contact_id"], "field": PREVIEW_FIELD,
                        "text": prospect.personalization, "preview_token": current["preview_token"], "actor": actor,
                    },
                },
            )
            results.append({"id": selection["id"], "status": action.state, "action": str(action.pk)})
        return {"results": results}
    return execute_once(key, {"selections": selections, "actor": actor}, execute)


def prepare_personalization(action):
    prospect = Prospect.objects.filter(pk=action.payload.get("prospect")).select_related("contact").first()
    if (prospect is None or prospect.company_id != action.scoped_company_id or prospect.contact_id != action.contact_id
            or action.payload.get("field") != PREVIEW_FIELD or personalization_preview(prospect).get("preview_token")
            != action.payload.get("preview_token")):
        action.state = OutboxAction.State.CANCELED
        action.save(update_fields=["state"])
        return False
    return True


def log_sync(action, at, status):
    payload = action.payload
    if action.operation == "update_contact":
        prospect = Prospect.objects.filter(pk=payload["prospect"]).first()
    elif action.work_id:
        prospect = matching_prospect(action.enrollment.company_id, action.enrollment.slot.contact_id)
    else:
        return
    if prospect:
        notes = "Simulated provider operation."
        if action.operation == "update_contact" and personalization_preview(prospect).get("preview_token") != payload.get("preview_token"):
            status, notes = "simulated_stale_ack", "Apollo accepted older approved text. Review current personalization before any new sync."
        activity(
            prospect, "Apollo sync", at, payload.get("actor", ""), detail=action.operation, sync_status=status,
            source="apollo_simulator", notes=notes,
        )


def pull_tasks(adapter, at):
    if "tasks" not in adapter.coverage:
        return
    for task in adapter.list_tasks():
        reconcile_task(task.pk, at)


@transaction.atomic
def reconcile_task(pk, at):
    task = ApolloTask.objects.select_related("message__enrollment__company").get(pk=pk)
    if not task.message_id or task.channel not in ("call", "linkedin"):
        ApolloTask.objects.filter(pk=pk).update(issue="Needs a corroborated message and supported channel.")
        return
    enrollment = task.message.enrollment
    company = Company.objects.select_for_update().get(pk=enrollment.company_id)
    if task.channel == "call" and (company.country != "US" or not company.hq_verified):
        ApolloTask.objects.filter(pk=pk).update(issue="Verified US company HQ required.")
        return
    item = WorkItem.objects.filter(message=task.message, channel=task.channel).first()
    if item and item.remote_id is None and task.state == "scheduled":
        can_adopt = OutboxAction.objects.filter(
            work=item, operation="create_task", state=OutboxAction.State.QUEUED, attempts=0,
        ).update(state=OutboxAction.State.CANCELED)
        if can_adopt:
            item.remote_id = task.remote_id
            item.save(update_fields=["remote_id"])
            if item.state == WorkItem.State.PENDING:
                update_work(item, WorkItem.State.READY)
    if item and item.remote_id != task.remote_id:
        ApolloTask.objects.filter(pk=pk).update(issue="Conflicting remote task for the managed outreach step.")
        return
    provider_states = {
        "scheduled": (WorkItem.State.READY, ""),
        "completed": (WorkItem.State.REMOTE_DONE, ""),
        "deleted": (WorkItem.State.REMOVED, "Removed in Apollo"),
        "skipped": (WorkItem.State.HELD, "Skipped in Apollo"),
    }
    if task.state not in provider_states or (not item and not task.message.sent_at):
        return
    state, reason = provider_states[task.state]
    changed = False
    if not item:
        item = WorkItem.objects.create(
            message=task.message, channel=task.channel, due_at=task.due_at,
            remote_id=task.remote_id, state=state, reason=reason,
        )
        if state == WorkItem.State.READY:
            reason = work_reason(item, at, check_coverage=False)
            if reason and reason != "Work is not due yet":
                cancel_work(item, reason)
        changed = True
    elif item.state not in {WorkItem.State.DONE, WorkItem.State.REMOVED} and task.state != "scheduled" and item.state != state:
        update_work(item, state, reason)
        changed = True
    if changed:
        prospect = matching_prospect(enrollment.company_id, enrollment.slot.contact_id)
        if prospect:
            activity(prospect, "Apollo task sync", at, "", sync_status=f"simulated_{task.state}",
                     detail=task.remote_id, source="apollo_simulator", notes="Provider task state only.")


def message_attribution(message_id):
    observed_send = Activity.objects.filter(touch__message_id=message_id, touch__kind="sent").order_by("occurred_at", "pk")
    return observed_send.values("campaign_ref_id", "experiment_id", "test_group", "variant", "message_variant_id").first() or {}


def project_message_event(update):
    """Project the first correlated send/reply transition into CRM reporting."""
    if update.kind not in {"sent", "reply", "opt_out", "ambiguous_reply"}:
        return
    event = TouchEvent.objects.get(key=f"message:{update.provider_id}:{update.revision}")
    prospect = matching_prospect(event.company_id, event.contact_id)
    if not prospect:
        return
    previous = Activity.objects.filter(touch__message_id=event.message_id, touch__kind=event.kind)
    reply_id = update.details.get("reply_id")
    if reply_id and update.kind in {"reply", "ambiguous_reply"}:
        previous = previous.filter(touch__details__reply_id=reply_id)
    if previous.exists():
        return
    if update.kind == "sent":
        if prospect.status not in {"Paused", "Disqualified", "Converted to Opportunity"}:
            prospect = Prospect.objects.select_for_update().get(pk=prospect.pk)
        outbound(
            prospect, "Email", "Email Sent", event.occurred_at, "", touch=event, source="apollo_simulator",
            round_ref=str(update.enrollment_id), email_step=str(update.step), message_text=update.details.get("text", ""),
        )
        prospect.save()
    else:
        activity(
            prospect, "Opt Out" if update.kind == "opt_out" else "Reply Received", event.occurred_at, "",
            touch=event, source="apollo_simulator", channel="Email", message_text=update.details.get("text", ""),
            response=update.details.get("response", ""), round_ref=str(update.enrollment_id), email_step=str(update.step),
            **message_attribution(event.message_id),
        )


@transaction.atomic
def capture_outbound(data, received_at):
    if data["event_type"] != "email.sent" or len(data["recipients"]) != 1:
        raise ValidationError("Only email.sent with one recipient is supported.")
    checksum = digest({**data, "observed_at": str(data.get("observed_at"))})
    recipient, = data["recipients"]
    owned = SimulatedApolloUpdate.objects.filter(
        provider_id=data.get("message_id", ""), enrollment__slot__contact__email__iexact=recipient, kind="sent",
    ).filter(occurred_at=data.get("observed_at")).exists() if data.get("observed_at") else False
    status = "capture_only" if data.get("capture", True) else "correlated" if owned else "needs_reconciliation"
    record, created = OutboundReceipt.objects.get_or_create(
        external_key=data["key"], defaults={
            "digest": checksum, "received_at": received_at, "observed_at": data.get("observed_at"),
            "recipient": recipient, "provider_message_id": data.get("message_id", ""), "status": status,
        },
    )
    if not created and record.digest != checksum:
        raise Conflict("Provider receipt key identifies different content.")
    return record
