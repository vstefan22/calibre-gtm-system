"""Repeat the CRM acceptance flow in a freshly migrated synthetic database."""
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from rest_framework.test import APIClient

from gtm.clock import now
from gtm.crm.models import Activity, ApolloTask, Deal, ImportBatch, Prospect
from gtm.models import Company, Enrollment, OutboxAction, TouchEvent, WorkItem
from gtm.worker import run_worker


def require(condition, reason):
    if not condition:
        raise CommandError(reason)


class Command(BaseCommand):
    help = "Run the five-tab synthetic acceptance flow on an empty migrated PostgreSQL database."

    def handle(self, *args, **options):
        require(not Company.objects.exists() and not ImportBatch.objects.exists(), "Use a fresh migrated database.")
        call_command("crm_demo", history_only=True, stdout=self.stdout)
        imported = Prospect.objects.get(company__identity_key="crm-booking")
        for model in (Enrollment, WorkItem, OutboxAction, TouchEvent):
            require(not model.objects.exists(), f"Import unexpectedly wrote {model.__name__}.")
        self.stdout.write("PASS history created no outreach operations.")
        call_command("crm_demo", stdout=self.stdout)
        task = WorkItem.objects.get(remote_id="sim-crm-managed-call")
        client = APIClient()
        client.force_login(get_user_model().objects.get(username="preview"))

        for path in ("prospects", "activity", "opportunities", "experiments", "intelligence/overview"):
            require(client.get(f"/api/crm/{path}/").status_code == 200, f"CRM {path} failed.")
        queue = client.get("/api/today/").json()
        item = next((entry for entry in queue["work"] if entry["id"] == str(task.pk)), None)
        require(item and item["state"] == "ready", "The simulated Apollo task is missing from Today.")
        start = client.post(f"/api/work/{task.pk}/start/", {"key": item["start_key"]}, format="json")
        require(start.status_code == 200, "Could not start the imported task.")
        data = {"key": start.json()["work"]["outcome_key"], "outcome": "no_answer"}
        for _ in range(2):
            saved = client.post(f"/api/work/{task.pk}/outcome/", data, format="json")
            require(saved.status_code == 200, f"Outcome failed: {saved.status_code}.")
        run_worker(now())
        action = OutboxAction.objects.get(operation="complete", work=task)
        remote = ApolloTask.objects.get(remote_id=task.remote_id)
        require(action.state == "confirmed" and action.attempts == 1 and remote.state == "completed",
                "Expected one confirmed simulated Apollo completion.")
        require(TouchEvent.objects.filter(kind="manual_outcome").count() == 1, "Outcome replay duplicated the audit event.")
        self.stdout.write("PASS one operator outcome, one outbox operation, one simulated Apollo completion.")

        converted = client.post(
            f"/api/crm/prospects/{imported.pk}/action/",
            {"key": str(uuid4()), "action": "status", "value": "Converted to Opportunity"}, format="json",
        )
        require(converted.status_code == 200, "Discovery conversion failed.")
        deal = Deal.objects.get(pk=converted.json()["deal"])
        require(deal.stage == "Discovery" and deal.qualified_date is None and Activity.objects.filter(kind="Converted to Opportunity", deal=deal).count() == 1,
                "The opportunity or its audit event was missing.")
        self.stdout.write("PASS operator conversion opened one Discovery opportunity with its own audit entry.")
