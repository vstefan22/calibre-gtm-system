import json
from datetime import timedelta
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand

from gtm.clock import now
from gtm.crm.fixtures import snapshot
from gtm.crm.importer import import_snapshot
from gtm.crm.models import ApolloContactSnapshot, ApolloTask, Prospect
from gtm.fixtures import row
from gtm.intake import import_batch
from gtm.models import Company, Enrollment, Message, OutboxAction, SimulatedApolloUpdate, TouchEvent, WorkItem
from gtm.worker import run_worker


class Command(BaseCommand):
    help = "Load the five-tab synthetic CRM preview; no live integration is used."

    def add_arguments(self, parser):
        parser.add_argument("--snapshot-out", help="Write the synthetic import snapshot to a local JSON file.")
        parser.add_argument("--history-only", action="store_true", help="Stop after historical import, without simulating task pull.")

    def handle(self, *args, **options):
        at = now()
        import_batch([row("crm-booking")], at - timedelta(days=1), "crm-booking-demo")
        company = Company.objects.get(identity_key="crm-booking")
        contact = company.roster.get(rank=1).contact
        payload = snapshot(company, contact)
        if options["snapshot_out"]:
            with Path(options["snapshot_out"]).open("x") as output:
                json.dump(payload, output, indent=2)
        def snapshot_counts():
            return (Enrollment.objects.count(), WorkItem.objects.count(), TouchEvent.objects.count(), OutboxAction.objects.count())
        before = snapshot_counts()
        report = import_snapshot(payload, apply=True)
        if snapshot_counts() != before:
            raise RuntimeError("Historical import changed the outreach ledger.")
        self.stdout.write(
            f"Historical snapshot {'replayed' if report.get('replay') else 'applied'}. "
            "Created zero enrollments, tasks, outreach events and outbox operations."
        )
        if options["history_only"]:
            return
        from django.contrib.auth import get_user_model
        from uuid import uuid4

        operator, created = get_user_model().objects.get_or_create(username="preview")
        if created:
            password = uuid4().hex
            operator.set_password(password)
            operator.save(update_fields=["password"])
            self.stdout.write(f"Local operator credentials: preview / {password}")

        ApolloContactSnapshot.objects.get_or_create(remote_id=contact.apollo_id, defaults={"email": contact.email})
        if not Enrollment.objects.filter(company=company).exists():
            run_worker(at - timedelta(hours=5))
        enrollment = Enrollment.objects.get(company=company, slot__contact=contact, round=1)
        message_name = "sim-crm-booking-email"
        sent = at - timedelta(hours=4)
        # Bind the imported task to explicitly observed, simulated send evidence.
        message, _ = Message.objects.get_or_create(
            provider_id=message_name, defaults={"enrollment": enrollment, "revision": 0, "step": 1, "sent_at": sent},
        )
        SimulatedApolloUpdate.objects.get_or_create(
            provider_id=message_name, revision=1,
            defaults={"enrollment": enrollment, "kind": "sent", "occurred_at": sent},
        )
        remote, _ = ApolloTask.objects.get_or_create(
            remote_id="sim-crm-managed-call", defaults={"message": message, "channel": "call", "due_at": at - timedelta(minutes=5)},
        )
        run_worker(at)
        prospect = Prospect.objects.get(company=company, contact=contact)
        work = WorkItem.objects.get(remote_id=remote.remote_id)
        self.stdout.write(
            f"Simulated Apollo task state: {work.state}. Prospect /crm/main/?prospect={prospect.pk}; Today /?show=calls."
        )
