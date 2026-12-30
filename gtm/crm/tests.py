from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from gtm.fixtures import row
from gtm.intake import import_batch
from gtm.models import Company, Enrollment, Hold, Message, Offer, OutboxAction, SimulatedApolloUpdate, Suppression, TouchEvent, WorkItem
from gtm.simulator import SimulatedApollo
from gtm.worker import run_worker
from gtm.workspace import action_key

from .actions import Conflict, deal_command, prospect_command, review_ai
from .apollo import capture_outbound, personalization_preview, queue_personalizations
from .experiments import eligible_experiments, experiment_results
from .fixtures import snapshot
from .importer import import_snapshot
from .models import Activity, ApolloContactSnapshot, ApolloTask, Campaign, CopyAssignment, Deal, Experiment, ImportBatch, ImportRow, Prospect
from .schema import ACTIVITY, MAIN, METRICS

AT = datetime(2026, 12, 7, 16, tzinfo=timezone.utc)
FRIDAY = AT - timedelta(days=3)


class CRMFixture(TestCase):
    def setUp(self):
        import_batch([row("crm-studio")], AT - timedelta(days=1), "crm-source")
        self.company = Company.objects.get()
        self.contact = self.company.roster.get(rank=1).contact
        self.payload = snapshot(self.company, self.contact)

    def upload(self):
        import_snapshot(self.payload, apply=True)
        return Prospect.objects.get(company=self.company, contact=self.contact)

    def command(self, prospect, action, at=AT, **fields):
        result = prospect_command(prospect.pk, {"action": action, **fields}, uuid4(), at, "operator")
        prospect.refresh_from_db()
        return result

    def provider_task(self, state="scheduled"):
        run_worker(AT - timedelta(hours=5))
        enrollment = Enrollment.objects.get(company=self.company)
        sent = AT - timedelta(hours=4)
        message = Message.objects.create(provider_id="sim-linked-crm-email", enrollment=enrollment, sent_at=sent,
                                         step=1, revision=0)
        SimulatedApolloUpdate.objects.create(provider_id=message.provider_id, enrollment=enrollment, revision=1,
                                           step=1, kind="sent", occurred_at=sent)
        return ApolloTask.objects.create(message=message, channel="call", due_at=AT - timedelta(minutes=5),
                                         remote_id="sim-crm-test-call", state=state)


class HistoricalImportTests(CRMFixture):
    def test_preview_repeat_and_no_operational_writes(self):
        row = self.payload["tabs"][ACTIVITY]["rows"][0][:]
        row[self.payload["tabs"][ACTIVITY]["headers"].index("Event ID")] = ""
        self.payload["tabs"][ACTIVITY]["rows"] = [row, row[:]]
        outcome = import_snapshot(self.payload)
        self.assertTrue(outcome["dry_run"])
        self.assertEqual(Prospect.objects.count(), 1)
        self.assertFalse(ImportBatch.objects.exists())
        self.upload()
        self.assertEqual(Activity.objects.filter(source="historical").count(), 2)
        self.assertFalse(Activity.objects.exclude(occurred_at=None).exists())
        self.assertTrue(import_snapshot(self.payload, apply=True)["replay"])
        same_rows = deepcopy(self.payload)
        same_rows["snapshot"] = "a-later-export"
        import_snapshot(same_rows, apply=True)
        self.assertEqual(Activity.objects.count(), 2)
        for ledger in (Enrollment, WorkItem, TouchEvent, OutboxAction, CopyAssignment):
            self.assertFalse(ledger.objects.exists(), ledger.__name__)
        self.assertTrue(ImportRow.objects.filter(gid=METRICS, status="snapshot").exists())
        self.assertIn("25%", Experiment.objects.get().manual.values())

    def test_historical_opt_out_applies_consent_without_operational_actions(self):
        tab = self.payload["tabs"][ACTIVITY]
        record = tab["rows"][0]
        for field, value in (("Event ID", "historical-optout"), ("Activity Type", "Opt Out"), ("Outreach Channel", "Phone")):
            record[tab["headers"].index(field)] = value
        preview = import_snapshot(self.payload)
        self.assertTrue(preview["dry_run"])
        self.assertFalse(Suppression.objects.exists())
        self.upload()
        self.assertTrue(Suppression.objects.filter(scope="person", key=self.contact.person_key, channel="call").exists())
        self.assertEqual(Activity.objects.filter(source="historical", kind="Opt Out").count(), 1)
        self.assertFalse(TouchEvent.objects.exists())
        self.assertFalse(OutboxAction.objects.exists())
        self.assertFalse(WorkItem.objects.exists())
        self.assertFalse(Enrollment.objects.exists())

    def test_scope_and_normalized_headers_and_row_errors(self):
        extra = deepcopy(self.payload)
        extra["tabs"]["other-tab"] = {}
        with self.assertRaisesRegex(ValueError, "five specified gids"):
            import_snapshot(extra)
        self.payload["tabs"][MAIN]["headers"][0] = "   COMPANY  "
        self.payload["tabs"][MAIN]["rows"].append(["=HYPERLINK(1)"] + [""] * (len(self.payload["tabs"][MAIN]["headers"]) - 1))
        self.payload["tabs"][MAIN]["rows"].append(["malformed"])
        result = import_snapshot(self.payload, apply=True)
        self.assertEqual(result["tabs"][MAIN]["error"], 2)
        self.assertEqual(Prospect.objects.count(), 2)
        broken = deepcopy(self.payload)
        broken["tabs"][MAIN]["headers"][1] = "Company  "
        with self.assertRaisesRegex(ValueError, "duplicate company"):
            import_snapshot(broken)

    def test_retired_column_is_discarded_from_source_rows_and_identity(self):
        prospect = self.upload()
        legacy = deepcopy(self.payload)
        tab = legacy["tabs"][MAIN]
        tab["headers"].insert(4, "  POSITIONING ")
        for values in tab["rows"]:
            values.insert(4, "=discarded")
        tab["headers"].insert(10, "  ICP_FIT ")
        for values in tab["rows"]:
            values.insert(10, "discarded fit value")
        self.assertTrue(import_snapshot(legacy, apply=True)["replay"])
        legacy["snapshot"] = "legacy-format"
        result = import_snapshot(legacy, apply=True)
        self.assertEqual(result["tabs"][MAIN], {"duplicate": 2})
        source = ImportRow.objects.get(batch__snapshot="legacy-format", record_id=prospect.pk).raw
        self.assertNotIn("=discarded", source["values"])
        self.assertNotIn("discarded fit value", source["values"])
        self.assertNotIn("  ICP_FIT ", source["cells"])
        self.assertEqual(source["cells"]["Company"], prospect.company_name)

    def test_apollo_discards_a_retired_csv_column_before_saving_source_evidence(self):
        from .staging import snapshot_apollo

        payload = snapshot_apollo(
            f"Company,Contact Name,Email,ICP Fit,Country\n{self.company.name},{self.contact.name},{self.contact.email},=discarded,US",
            "apollo-with-retired-column",
        )
        report = import_snapshot(payload, apply=True)
        self.assertEqual(report["tabs"][MAIN], {"imported": 1})
        raw = ImportRow.objects.get(gid=MAIN).raw
        self.assertNotIn("ICP Fit", raw["cells"])
        self.assertNotIn("=discarded", raw["cells"]["Raw Apollo row"])
        self.assertEqual(raw["cells"]["Country"], "US")


    def test_positional_apollo_stage_warns_and_initializes_once(self):
        from .models import ApolloImportStage
        from .staging import drain_stages, schedule_stage, snapshot_apollo

        email = self.contact.email
        campaign = Campaign.objects.create(name="Campaign A", status=Campaign.Status.ACTIVE)
        payload = snapshot_apollo(
            f"{self.company.name},{self.contact.name},{email},Atlantis\n"
            "Example,Second,second@company.example,=FORMULA()\n"
            "Incomplete,Row",
            "apos1", {"Company": 1, "Contact Name": 2, "Email": 3, "Country": 4}, has_header=False, campaign=campaign.name,
        )
        result = schedule_stage(payload, "operator")
        self.assertEqual(result["scheduled"], "queued")
        self.assertEqual(Prospect.objects.count(), 1)
        self.assertEqual(result["tabs"][MAIN]["error"], 2)
        drain_stages(AT)
        drain_stages(AT)
        prospect = Prospect.objects.get()
        self.assertEqual((prospect.status, prospect.campaign_ref), ("New", campaign))
        self.assertEqual(ApolloImportStage.objects.get().state, "applied")
        self.assertTrue(ImportRow.objects.filter(issue__contains="Country could not be resolved").exists())
        self.assertFalse(Enrollment.objects.exists())
        self.assertFalse(TouchEvent.objects.exists())

    def test_sheet_timestamp_keeps_date_precision_and_rejects_ambiguous_wall_time(self):
        from .actions import time_fields
        from .importer import parse_date, parse_timestamp

        self.assertIsNone(parse_timestamp("2026-03-29"))
        self.assertEqual(parse_date("12/07/2026"), AT.date())
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            parse_timestamp("2026-10-25T02:30:00")
        summer = parse_timestamp("2026-03-29T15:00:00+02:00")
        winter = parse_timestamp("2026-11-02T15:00:00+01:00")
        self.assertTrue(time_fields(summer, "America/New_York")["buyer_local_time"].endswith("-04:00"))
        self.assertTrue(time_fields(winter, "America/New_York")["buyer_local_time"].endswith("-05:00"))
        self.assertEqual(time_fields(winter, "Unknown"), {})


class CRMActionTests(CRMFixture):
    def test_initializer_schedule_and_exact_linkedin_reply_follow_up(self):
        prospect = self.upload()
        before = prospect.date_added
        self.command(prospect, "initialize")
        self.assertEqual(prospect.date_added, before)
        self.assertFalse(prospect.linkedin_autolog)
        self.command(prospect, "outbound", FRIDAY, channel="Email", text="Exact body")
        self.assertEqual(prospect.next_action_date.isoformat(), "2026-12-09")
        self.assertEqual(Activity.objects.get(message_text="Exact body").time_bucket, "10:00–12:00")
        self.command(prospect, "linkedin", value="request")
        self.assertEqual(prospect.linkedin_status, "Pending")
        with self.assertRaises(Conflict):
            self.command(prospect, "linkedin", value="request")
        self.command(prospect, "linkedin", value="accepted")
        for value in ("opening", "follow_up", "inmail"):
            self.command(prospect, "linkedin", value=value, text=f"Exact {value}")
        self.command(prospect, "reply", channel="LinkedIn", value="Positive", text="  Yes, Monday.  ")
        self.assertTrue(Activity.objects.filter(message_text="  Yes, Monday.  ", response="Positive").exists())
        self.assertEqual(prospect.next_action, "Book a meeting")
        self.assertTrue(Hold.objects.filter(company=self.company).exists())

    def test_phone_booking_callback_dnc_and_deal_audit(self):
        prospect = self.upload()
        future = AT.date() + timedelta(days=2)
        for disposition in ("Voicemail", "Negative", "Wrong number", "Callback"):
            self.command(prospect, "phone", value=disposition, date=future)
        self.command(prospect, "phone", value="Meeting booked", date=future)
        self.assertEqual(prospect.next_action, "Attend a meeting")
        self.assertEqual(Activity.objects.filter(kind="Meeting Booked").count(), 1)
        self.command(prospect, "meeting", value="Meeting Held")
        self.assertEqual(prospect.next_action, "")
        self.command(prospect, "phone", value="DNC")
        self.assertEqual(prospect.status, "Paused")
        self.assertTrue(Suppression.objects.filter(scope="person", key=self.contact.person_key, channel="call").exists())
        self.assertEqual(Activity.objects.filter(kind="Opt Out").count(), 1)
        converted = self.command(prospect, "status", value="Converted to Opportunity")
        self.assertEqual(self.command(prospect, "status", value="Converted to Opportunity")["deal"], converted["deal"])
        deal = Deal.objects.get(pk=converted["deal"])
        deal_command(deal.pk, "fit_offered", "", uuid4(), AT, "operator")
        deal_command(deal.pk, "fit_offered", "", uuid4(), AT + timedelta(days=3), "operator")
        deal.refresh_from_db()
        self.assertEqual(deal.fit_offered_date, AT.date())
        result = deal_command(deal.pk, "won", "", uuid4(), AT, "operator")
        self.assertIn("unknown", result["notice"])
        with self.assertRaisesRegex(ValidationError, "lost reason"):
            deal_command(deal.pk, "lost", "", uuid4(), AT, "operator")
        self.assertTrue(Activity.objects.filter(deal=deal, kind="Opportunity milestone", detail="won").exists())

    def test_reviewed_ai_protects_history_and_checks_changed_replay(self):
        prospect = self.upload()
        fields = [{"field": "industry", "expected": "", "value": "Manufacturing"}]
        key = uuid4()
        self.assertTrue(review_ai(prospect.pk, str(self.company.pk), fields, key, AT, "operator")["preview"])
        self.assertTrue(review_ai(prospect.pk, str(self.company.pk), fields, key, AT, "operator", apply=True))
        self.assertTrue(review_ai(prospect.pk, str(self.company.pk), fields, key, AT, "operator", apply=True))
        with self.assertRaises(Conflict):
            review_ai(prospect.pk, str(self.company.pk), [{**fields[0], "value": "Other"}], key, AT, "operator", apply=True)
        with self.assertRaises(ValidationError):
            review_ai(prospect.pk, str(self.company.pk), [{"field": "date_added", "expected": "", "value": "2025-01-01"}],
                      uuid4(), AT, "operator")
        self.assertFalse(TouchEvent.objects.exists())


class MetricsExperimentTests(CRMFixture):
    def test_intelligence_preserves_touches_and_separates_discovery(self):
        prospect = self.upload()
        self.command(prospect, "outbound", channel="Email")
        self.command(prospect, "phone", value="Meeting booked", date=AT.date() + timedelta(days=2))
        self.command(prospect, "reply", channel="Email", value="Positive", text="Yes")
        self.command(prospect, "status", value="Converted to Opportunity")
        from gtm.measurement.events import History
        history = History(AT)
        self.assertEqual(len([e for e in history.index['attempt'] if e.at.date()==AT.date()]),2)
        self.assertEqual(len(history.index['booked']),1)
        self.assertEqual(len(history.index['inquiry']),1)
        self.assertFalse(history.index['qualified'])
        self.assertEqual(Deal.objects.get(company=self.company).stage,'Discovery')
        self.assertEqual(len({e.unit for e in history.index["attempt"]}), 1)

    def test_copy_assignment_is_company_level_and_maturity_is_explicit(self):
        prospect = self.upload()
        campaign = prospect.campaign_ref
        campaign.status = Campaign.Status.ACTIVE
        campaign.save(update_fields=["status"])
        other = Prospect.objects.create(company=self.company, campaign_ref=campaign)
        experiment = Experiment.objects.create(
            code="COPY-NEW", enrollment_start=AT.date(),
            enrollment_stop=AT.date() + timedelta(days=3), status="Active", window_days=10,
            classifier="positive_reply", variant_a="A", variant_b="B",
        )
        experiment.campaigns.add(campaign)
        self.command(prospect, "initialize")
        self.command(other, "initialize")
        self.assertEqual(prospect.test_group, other.test_group)
        self.assertEqual(CopyAssignment.objects.count(), 1)
        count = experiment_results(experiment, AT)["arms"][prospect.test_group]
        self.assertEqual(count["mature"], 0)
        self.assertIsNone(count["rate"])
        self.command(prospect, "outbound", AT + timedelta(days=1), channel="Email")
        self.command(prospect, "reply", AT + timedelta(days=2), channel="Email", value="Positive", text="Interested")
        mature = experiment_results(experiment, AT + timedelta(days=15))["arms"][prospect.test_group]
        self.assertEqual((mature["assigned"], mature["exposed"], mature["mature"], mature["converted"]), (1, 1, 1, 1))
        self.assertEqual(mature["rate"], 1.0)
        ambiguous = Prospect.objects.create(company=self.company, campaign_ref=campaign)
        experiment.pk = None
        experiment.code = "COPY-AMBIGUOUS"
        experiment.save()
        experiment.campaigns.add(campaign)
        self.command(ambiguous, "initialize")
        self.assertEqual(ambiguous.test_group, "")


@override_settings(CALIBRE_PREVIEW_TIME=AT.isoformat())
class ApolloCRMTests(CRMFixture):
    def test_historical_to_today_outcome_and_opportunity(self):
        prospect = self.upload()
        self.assertFalse(Enrollment.objects.exists())
        self.assertFalse(WorkItem.objects.exists())
        self.assertFalse(TouchEvent.objects.exists())
        self.assertFalse(OutboxAction.objects.exists())
        remote = self.provider_task()
        run_worker(AT)
        task = WorkItem.objects.get(remote_id=remote.remote_id)
        self.assertEqual(task.state, "ready")
        self.assertFalse(OutboxAction.objects.filter(operation="create_task", work=task).exists())
        client = APIClient()
        client.force_login(get_user_model().objects.create_user("operator"))
        self.assertEqual(client.get("/api/today/").json()["work"][0]["id"], str(task.pk))
        start = client.post(f"/api/work/{task.pk}/start/", {"key": action_key(task, "start")}, format="json")
        self.assertEqual(start.status_code, 200)
        data = {"key": start.json()["work"]["outcome_key"], "outcome": "crm_meeting", "requested_at": "2026-12-09T15:00:00+01:00"}
        for _ in range(2):
            saved = client.post(f"/api/work/{task.pk}/outcome/", data, format="json")
            self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(TouchEvent.objects.filter(kind="manual_outcome").count(), 1)
        self.assertEqual(Activity.objects.filter(kind="Meeting Booked").count(), 1)
        prospect.refresh_from_db()
        self.assertEqual((prospect.next_action, prospect.next_action_date), ("Follow Up", (AT + timedelta(days=3)).date()))
        self.assertIn("Meeting on 2026-12-09", Activity.objects.get(kind="Meeting Booked").notes)
        outbox = OutboxAction.objects.get(operation="complete", work=task)
        adapter = SimulatedApollo(delayed_keys=[outbox.key])
        run_worker(AT, adapter)
        outbox.refresh_from_db()
        self.assertEqual(outbox.state, "uncertain")
        remote.refresh_from_db()
        self.assertEqual(remote.state, "completed")
        run_worker(AT, adapter)
        from gtm.models import SimulatedApolloWrite
        SimulatedApolloWrite.objects.filter(operation_key=outbox.key).update(visible=True)
        run_worker(AT, adapter)
        outbox.refresh_from_db()
        self.assertEqual((outbox.state, outbox.attempts), ("confirmed", 1))
        converted = client.post(f"/api/crm/prospects/{prospect.pk}/action/",
                                {"key": str(uuid4()), "action": "status", "value": "Converted to Opportunity"}, format="json")
        self.assertEqual(converted.status_code, 200, converted.data)
        deal = Deal.objects.get(pk=converted.json()["deal"])
        self.assertTrue(Activity.objects.filter(kind="Converted to Opportunity", deal=deal).exists())
        for endpoint in ("prospects", "activity", "opportunities", "intelligence/overview", "experiments"):
            self.assertEqual(client.get(f"/api/crm/{endpoint}/").status_code, 200)

    def test_late_reply_echoes_dedupe_and_distinct_reply_ids_survive(self):
        prospect = self.upload()
        original_campaign = prospect.campaign_ref
        remote = self.provider_task()
        run_worker(AT)
        prospect.campaign_ref = Campaign.objects.create(name="Replacement campaign", status=Campaign.Status.ACTIVE)
        prospect.save(update_fields=["campaign_ref"])
        message = remote.message
        for revision, reply_id, body in ((2, "reply-a", "First"), (3, "reply-a", "First"), (4, "reply-b", "Second")):
            SimulatedApolloUpdate.objects.create(
                provider_id=message.provider_id, enrollment=message.enrollment, revision=revision,
                kind="reply", occurred_at=AT, details={"reply_id": reply_id, "text": body},
            )
        run_worker(AT)
        replies = Activity.objects.filter(prospect=prospect, kind="Reply Received").order_by("message_text")
        self.assertEqual(list(replies.values_list("message_text", flat=True)), ["First", "Second"])
        self.assertEqual(set(replies.values_list("campaign_ref_id", flat=True)), {original_campaign.pk})
        self.assertEqual(OutboxAction.objects.filter(operation="skip").count(), 1)
        self.assertTrue(Hold.objects.filter(company=self.company).exists())

    def test_removed_task_and_receipts_do_not_create_touches(self):
        self.upload()
        remote = self.provider_task()
        run_worker(AT)
        task = WorkItem.objects.get(remote_id=remote.remote_id)
        remote.state = "deleted"
        remote.save()
        run_worker(AT)
        task.refresh_from_db()
        self.assertEqual(task.state, "removed")
        self.assertFalse(TouchEvent.objects.filter(kind__startswith="actual").exists())
        body = {"event_type": "email.sent", "recipients": [self.contact.email], "key": "receipt-1",
                "message_id": "unmatched", "capture": False}
        first = capture_outbound(body, AT)
        self.assertEqual(first.status, "needs_reconciliation")
        self.assertEqual(capture_outbound(body, AT).pk, first.pk)
        self.assertEqual(TouchEvent.objects.filter(kind="sent").count(), 1)

    def test_already_completed_remote_task_is_state_only(self):
        self.upload()
        remote = self.provider_task(state="completed")
        run_worker(AT)
        self.assertEqual(WorkItem.objects.get(remote_id=remote.remote_id).state, "remote_done")
        self.assertFalse(TouchEvent.objects.filter(kind="manual_outcome").exists())
        self.assertFalse(OutboxAction.objects.filter(operation__in=["create_task", "complete"]).exists())
        self.assertTrue(Activity.objects.filter(kind="Apollo task sync", sync_status="simulated_completed").exists())

    def test_personalization_is_explicit_and_saved_contact_only(self):
        prospect = self.upload()
        remote = ApolloContactSnapshot.objects.create(remote_id=self.contact.apollo_id, email=self.contact.email,
                                                     fields={"unrelated": "retained"})
        twin = ApolloContactSnapshot.objects.create(remote_id="sim-other", email=self.contact.email)
        self.assertEqual(personalization_preview(prospect)["status"], "skipped")
        twin.delete()
        token = personalization_preview(prospect)["preview_token"]
        self.assertFalse(OutboxAction.objects.exists())
        selection = [{"id": str(prospect.pk), "preview_token": token}]
        result = queue_personalizations(selection, uuid4(), "operator")
        self.assertEqual(result["results"][0]["status"], "queued")
        prospect.personalization = "edited after approval"
        prospect.save()
        run_worker(AT)
        self.assertEqual(OutboxAction.objects.get(operation="update_contact").state, "canceled")
        refreshed = [{"id": str(prospect.pk), "preview_token": personalization_preview(prospect)["preview_token"]}]
        queue_personalizations(refreshed, uuid4(), "operator")
        run_worker(AT)
        remote.refresh_from_db()
        self.assertEqual(remote.fields, {"calibre_personalization": "edited after approval", "unrelated": "retained"})
        self.assertFalse(TouchEvent.objects.exists())


@override_settings(CALIBRE_PREVIEW_TIME=AT.isoformat())
class CampaignCatalogTests(CRMFixture):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.force_login(get_user_model().objects.create_user("campaign-operator"))

    def post(self, path, data):
        return self.client.post(f"/api/crm/{path}", data, format="json")

    def get(self, path, **params):
        response = self.client.get(f"/api/crm/{path}", params)
        self.assertEqual(response.status_code, 200, response.data)
        return response.json()

    def create_campaign(self, name, status=Campaign.Status.ACTIVE):
        response = self.post("campaigns/", {"name": name, "status": status})
        self.assertEqual(response.status_code, 201, response.data)
        return Campaign.objects.get(pk=response.data["id"])

    def test_retirement_keeps_historical_links_out_of_the_catalog(self):
        from importlib import import_module
        from django.apps import apps
        from django.db import connection
        from gtm.dialer.models import CallScript

        migration = import_module("gtm.crm.migrations.0016_retire_commerce_offer")
        before = self.get("offers/")
        old = Campaign.objects.create(name="Adobe Commerce migration", built_in_offer="adobe")
        prospect = Prospect.objects.create(company=self.company, campaign_ref=old)
        script = CallScript.objects.create(scope="preview", campaign=old, enabled=True, preview_only=True)
        migration.retire_campaign(apps, connection.schema_editor())
        prospect.refresh_from_db()
        script.refresh_from_db()
        self.assertEqual(prospect.campaign_ref_id, old.pk)
        self.assertTrue(prospect.campaign_ref.retired)
        self.assertFalse(script.enabled)
        self.assertFalse(Campaign.objects.filter(pk=old.pk).exists())
        self.assertEqual(self.get("offers/"), before)
        self.assertIsNone(self.create_campaign(old.name).built_in_offer)

    def test_retired_name_is_available_to_custom_campaigns_and_imports(self):
        from .importer import historical_campaign

        self.assertEqual(set(Offer.values), {"fit", "prebuilt", "drupal", "rescue"})
        self.assertFalse(Campaign._base_manager.filter(built_in_offer="adobe").exists())
        custom = self.create_campaign("Adobe Commerce migration")
        self.assertIsNone(custom.built_in_offer)
        self.assertEqual(historical_campaign(custom.name), custom)
        self.assertIsNone(historical_campaign("Adobe Commerce").built_in_offer)

    def test_builtin_offers_are_listed_with_current_screening_criteria(self):
        rows = {item["name"]: item for item in self.get("offers/")}
        self.assertEqual(set(rows), set(Offer.labels))
        self.assertTrue(all(item["criteria"] for item in rows.values()))
        self.assertTrue(all(item["status"] == Campaign.Status.PREPARATION for item in rows.values()))
        self.assertIn("90 days", " ".join(rows[Offer.RESCUE.label]["criteria"]))
        self.assertIn("currently disabled", " ".join(rows[Offer.RESCUE.label]["criteria"]))
        self.assertEqual(rows, {item["name"]: item for item in self.get("campaigns/")})

    def experiment_definition(self, *campaigns, **changes):
        return {
            "hypothesis": "Try a shorter opening", "variant_a": "A", "variant_b": "B",
            "primary_metric": "Email reply rate", "status": "Active",
            "enrollment_start": AT.date().isoformat(),
            "enrollment_stop": (AT.date() + timedelta(days=7)).isoformat(),
            "eligible_campaigns": [campaign.name for campaign in campaigns], **changes,
        }

    @override_settings(CALIBRE_PREVIEW_TIME=AT.isoformat())
    def test_manual_campaign_experiment_note_and_opportunity_edits(self):
        prospect = self.upload()
        campaign = self.create_campaign("Preparation", Campaign.Status.PREPARATION)
        experiment = Experiment.objects.create(code="only-preparation")
        experiment.campaigns.add(campaign)
        path = f"prospects/{prospect.pk}/"
        prepared = self.post(path, {"key": str(uuid4()), "changes": {"campaign": campaign.name, "test": experiment.code}})
        self.assertEqual(prepared.status_code, 200, prepared.data)
        data = self.get(path)
        self.assertEqual((data["campaign"], data["test"], data["test_group"]), (campaign.name, experiment.code, ""))
        self.assertEqual(CopyAssignment.objects.count(), 0)
        Prospect.objects.filter(pk=prospect.pk).update(linkedin_status="Withdrawn")
        self.assertEqual(self.get(path)["linkedin_status"], "")
        self.assertNotIn("Withdrawn", self.get("catalog/")["linkedin_statuses"])
        self.assertEqual(self.post(path, {"key": str(uuid4()), "changes": {"linkedin_status": "Withdrawn"}}).status_code, 400)
        for text in ("First note", "Newest note"):
            self.assertEqual(self.post(path + "action/", {"key": str(uuid4()), "action": "note", "notes": text}).status_code, 200)
        self.assertEqual(self.get(path)["latest_note"], "Newest note")
        self.assertEqual(self.get("prospects/", campaign=campaign.name)["rows"][0]["latest_note"], "Newest note")

        deal = Deal.objects.create(company=self.company, company_label="Original")
        changes = {"company_label": "Corrected label", "campaign": campaign.name, "test": experiment.code,
                   "stage": "Closed Lost", "lost_reason": "Synthetic reason", "variant": "Copy example",
                   "buyer_role": "Founder", "qualified_date": "2026-12-04", "decision_date": "2026-12-07",
                   "next_action": "follow up", "next_action_date": "2026-12-09"}
        saved = self.post(f"opportunities/{deal.pk}/", {"key": str(uuid4()), "changes": changes})
        self.assertEqual(saved.status_code, 200, saved.data)
        result = self.get(f"opportunities/{deal.pk}/")
        self.assertEqual({key: result[key] for key in changes}, {**changes, "next_action": "Follow Up"})
        self.assertEqual(self.get("opportunities/")["rows"][0]["next_action"], "Follow Up")
        self.assertEqual(result["history"][0]["kind"], "Opportunity correction")
        campaign.status = Campaign.Status.ACTIVE
        campaign.save(update_fields=["status"])
        experiment.status = Experiment.Status.ACTIVE
        experiment.enrollment_start = AT.date()
        experiment.enrollment_stop = AT.date() + timedelta(days=1)
        experiment.save()
        self.command(prospect, "initialize")
        self.assertIn(prospect.test_group, {"A", "B"})
        self.assertEqual(CopyAssignment.objects.filter(company=self.company, experiment=experiment).count(), 1)

    @override_settings(CALIBRE_PREVIEW_TIME=AT.isoformat())
    def test_message_variant_tracks_exact_copy_and_keeps_history(self):
        prospect = self.upload()
        experiment = Experiment.objects.create(code="frozen-copy-assignment")
        Prospect.objects.filter(pk=prospect.pk).update(experiment=experiment, test_group="A")
        CopyAssignment.objects.create(company=self.company, experiment=experiment, arm="A", variant="Frozen experiment copy")
        endpoint = f"prospects/{prospect.pk}/variant/"
        variant = self.post("variants/", {"name": "Short opener", "channel": "Email", "copy": "Synthetic exact copy"})
        self.assertEqual(variant.status_code, 201, variant.data)
        duplicate = self.post("variants/", {"name": "short opener", "channel": "Email", "copy": "Other"})
        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        assignment = {"key": str(uuid4()), "variant": variant.data["id"], "channel": "Email"}
        rejected = self.post(endpoint, {**assignment, "channel": "LinkedIn"})
        self.assertEqual(rejected.status_code, 400, rejected.data)
        for _ in range(2):
            self.assertEqual(self.post(endpoint, assignment).status_code, 200)
        self.command(prospect, "outbound", channel="Email", text="Other unrelated text")
        self.command(prospect, "outbound", channel="Email", text="Synthetic exact copy")
        self.assertEqual(self.get("variants/")[0]["touches"], 1)
        self.assertEqual(self.get("variants/")[0]["assigned"], 1)
        self.post(endpoint, {**assignment, "key": str(uuid4()), "variant": None})
        self.assertEqual(self.get("variants/")[0]["assigned"], 0)
        self.assertEqual(self.get("variants/")[0]["touches"], 1)

    def test_quick_note_appends_once_without_changing_the_lead_or_sending_outreach(self):
        prospect = self.upload()
        path = f"prospects/{prospect.pk}/"
        self.assertNotIn("positioning", self.get(path))
        self.assertNotIn("positioning", self.get("prospects/")["rows"][0])
        self.assertNotIn("icp_fit", self.get(path))
        self.assertNotIn("icp_fit", self.get("prospects/")["rows"][0])
        rejected = self.post("ai-review/", {"key": str(uuid4()), "id": str(prospect.pk), "company_id": str(self.company.pk),
                                            "changes": [{"field": "positioning", "expected": "", "value": "Retired"}]})
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(self.post(path + "action/", {"key": str(uuid4()), "action": "note", "notes": " "}).status_code, 400)
        data = {"key": str(uuid4()), "action": "note", "notes": "Renewal in May.\nAsk about timing."}
        for _ in range(2):
            self.assertEqual(self.post(path + "action/", data).status_code, 200)
        notes = [event for event in self.get(path)["activity"] if event["kind"] == "Note added"]
        self.assertEqual([(event["notes"], event["actor"]) for event in notes], [(data["notes"], "campaign-operator")])
        stored = Prospect.objects.get(pk=prospect.pk)
        self.assertEqual((stored.status, stored.next_action_date, stored.notes), (prospect.status, prospect.next_action_date, prospect.notes))
        self.assertFalse(OutboxAction.objects.exists())

    def test_company_intake_and_historical_import_share_one_lead(self):
        lead = Prospect.objects.get(company=self.company)
        self.assertTrue(lead.from_company_intake)
        self.assertTrue(lead.date_added)
        self.assertIsNone(lead.next_action_date)
        repeated = row("crm-studio")
        repeated["aliases"] = ["crm-studio-alias"]
        import_batch([repeated], AT, "crm-source-repeat")
        repeated["identity_key"] = "crm-studio-alias"
        import_batch([repeated], AT, "crm-source-alias")
        self.assertEqual(self.upload().pk, lead.pk)
        self.assertEqual(Prospect.objects.filter(company=self.company).count(), 1)
        self.assertEqual(self.get("prospects/", intake="1")["rows"][0]["id"], str(lead.pk))
        self.assertFalse(Enrollment.objects.exists())
        self.assertFalse(OutboxAction.objects.exists())

    def test_main_crm_sorts_each_column_in_both_directions_with_blanks_last(self):
        labels = ["Sort Alpha", "Sort Bravo", "Sort Unknown"]
        for label, status, action, day in zip(labels, ["New", "Engaged", ""], ["Follow Up", "Reach Out", ""],
                                              [AT.date(), FRIDAY.date(), None], strict=True):
            Prospect.objects.create(unresolved_company_name=label, status=status, next_action=action,
                                    next_action_date=day, date_added=day)
        for field in ("status", "next_action", "next_action_date", "date_added"):
            ascending = labels if field == "next_action" else [labels[1], labels[0], labels[2]]
            for order, expected in ((field, ascending), ("-" + field, [ascending[1], ascending[0], labels[2]])):
                with self.subTest(order=order):
                    rows = self.get("prospects/", q="Sort", sort=order)["rows"]
                    self.assertEqual([row["company_name"] for row in rows], expected)
        self.assertEqual([row["company_name"] for row in self.get("prospects/", q="Sort")["rows"]], labels)

    def test_lead_without_company_label_editable_fields_and_conversion(self):
        created = self.post("prospects/", {"key": str(uuid4()), "changes": {
            "contact_name": "Example Buyer", "website": f"https://{self.company.domain}",
            "company_label": "Ignored Legacy Input",
        }})
        self.assertEqual(created.status_code, 201, created.data)
        path = f'prospects/{created.data["prospect"]}/'
        lead = self.get(path)
        self.assertNotIn("company_label", lead)
        self.assertEqual(lead["company_name"], self.company.name)
        self.assertEqual(lead["role_option"], "Other")
        changes = {
            "buyer_role": "Founder", "linkedin": "https://www.linkedin.com/in/example-buyer",
            "linkedin_status": "Pending", "next_action": "Follow Up", "next_action_date": "2026-12-10",
        }
        for field, value in changes.items():
            saved = self.post(path, {"key": str(uuid4()), "changes": {field: value}})
            self.assertEqual(saved.status_code, 200, saved.data)
        lead = self.get(path)
        for field, value in changes.items():
            self.assertEqual(lead[field], value)
        invalid = self.post(path, {"key": str(uuid4()), "changes": {"buyer_role": "Workflow lead"}})
        self.assertEqual(invalid.status_code, 400, invalid.data)
        data = {"key": str(uuid4()), "action": "status", "value": "Converted to Opportunity"}
        first = self.post(path + "action/", data)
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(self.post(path + "action/", data).data, first.data)
        self.assertEqual(Deal.objects.filter(company=self.company).count(), 1)

    def test_campaign_links_counts_filters_and_future_assignment(self):
        campaign = self.create_campaign("Booking pilot")
        prep = self.create_campaign("Future pilot", Campaign.Status.PREPARATION)
        prospect = self.upload()
        self.assertEqual(prospect.campaign_ref.status, Campaign.Status.PREPARATION)

        new = {"contact_name": "Another lead"}
        planned = self.post("prospects/", {"key": str(uuid4()), "changes": {**new, "campaign": prep.name}})
        self.assertEqual(planned.status_code, 201, planned.data)
        self.assertIsNone(self.get(f"prospects/{planned.data['prospect']}/")["test"])
        response = self.post("prospects/", {"key": str(uuid4()), "changes": {**new, "campaign": "Made up"}})
        self.assertEqual(response.status_code, 400, response.data)

        definition = self.experiment_definition()
        response = self.post("experiments/", {**definition, "eligible_campaigns": ["Unknown campaign"]})
        self.assertEqual(response.status_code, 400, response.data)
        response = self.post("experiments/", {**definition, "eligible_campaigns": [campaign.name, prep.name]})
        self.assertEqual(response.status_code, 201, response.data)
        experiment = Experiment.objects.get(pk=response.data["id"])
        self.assertEqual(set(response.data["eligible_campaigns"]), {campaign.name, prep.name})
        self.assertFalse(eligible_experiments(prep.pk, AT.date()).exists())

        response = self.post(f"prospects/{prospect.pk}/", {"key": str(uuid4()), "changes": {"campaign": campaign.name}})
        self.assertEqual(response.status_code, 200, response.data)
        prospect.refresh_from_db()
        self.assertEqual(prospect.campaign_ref, campaign)
        self.assertEqual(prospect.experiment, experiment)
        second_contact = Prospect.objects.create(
            company=self.company, campaign_ref=campaign, status="Engaged",
        )
        self.command(prospect, "reply", channel="Email", value="Positive", text="Interested")
        self.command(prospect, "status", value="Converted to Opportunity")
        deal = Deal.objects.get(company=self.company)
        self.assertEqual((deal.campaign_ref, deal.experiment), (campaign, experiment))
        Prospect.objects.create(company=self.company, campaign_ref=campaign, status="New")
        Deal.objects.create(company_label="Closed", campaign_ref=campaign, stage="Closed Won")

        counts = next(item for item in self.get("campaigns/") if item["id"] == str(campaign.pk))
        self.assertEqual((counts["active_companies"], counts["replies"], counts["open_opportunities"]), (1, 1, 1))
        filters = {"campaign": campaign.name, "experiment": experiment.code}
        self.assertEqual([item["id"] for item in self.get("prospects/", **filters)["rows"]], [str(prospect.pk)])
        self.assertEqual([item["id"] for item in self.get("opportunities/", open="1", **filters)["rows"]], [str(deal.pk)])
        self.assertEqual(len(self.get("activity/", replies="1", **filters)["rows"]), 1)
        self.assertEqual(len(self.get("experiments/", **filters)["rows"]), 1)
        events = self.get("intelligence/events/", **filters)["rows"]
        self.assertEqual(sum(e["kind"] in ("human_reply", "reply") for e in events), 1)

        response = self.post(f"campaigns/{campaign.pk}/", {"status": "paused"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(self.get("prospects/", active="1", campaign=campaign.name)["rows"]), 2)
        response = self.post("prospects/", {"key": str(uuid4()), "changes": {**new, "campaign": campaign.name}})
        self.assertEqual(response.status_code, 400, response.data)
        self.command(second_contact, "initialize")
        self.assertIsNone(second_contact.experiment_id)

    def test_experiment_codes_generated_once_and_metric_options_validated(self):
        labels = [
            "Email reply rate", "Positive email reply rate", "Positive call outcomes",
            "LinkedIn connection acceptance rate", "LinkedIn message reply rate", "Positive LinkedIn reply rate",
            "Overall positive response rate across channels", "Meetings booked", "Meetings held",
            "Qualified opportunities created", "Deals won", "First paid signature",
        ]
        self.assertEqual(self.get("catalog/")["experiment_primary_metrics"], labels)
        self.assertEqual(self.post("experiments/", {"primary_metric": "Other"}).status_code, 400)
        Experiment.objects.create(code="HISTORICAL")
        campaign = self.create_campaign("Experiment campaign")
        payload = self.experiment_definition(
            campaign, key=str(uuid4()), primary_metric=labels[1], code="manual", window_days=99,
            classifier="reply", downstream="free text", checkpoint="old", eligibility_text="old",
        )
        first = self.post("experiments/", payload)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(first.data["code"], "test-001")
        self.assertTrue({"classifier", "window_days", "downstream", "checkpoint", "eligibility_text"}.isdisjoint(first.data))
        self.assertEqual(self.post("experiments/", payload).data, first.data)
        record = Experiment.objects.get(pk=first.data["id"])
        self.assertEqual((record.classifier, record.window_days, record.downstream), ("positive_email_reply", 14, ""))
        Experiment.objects.create(code="TEST-009")
        following = self.post("experiments/", self.experiment_definition(campaign, primary_metric="Deals won", status="Paused"))
        self.assertEqual(following.data["code"], "test-010")
        edited = self.post(f"experiments/{record.pk}/", {"code": "replacement", "hypothesis": "Updated"})
        self.assertEqual((edited.status_code, edited.data["code"]), (200, "test-001"))
        self.assertEqual(self.get("catalog/")["experiment_statuses"], ["In preparation", "Active", "Paused", "Completed"])
        self.assertEqual([row["code"] for row in self.get("experiments/", status="Paused")["rows"]], ["test-010"])
        for field in ("hypothesis", "variant_a", "variant_b", "enrollment_start", "enrollment_stop", "status",
                      "primary_metric", "eligible_campaigns"):
            data = self.experiment_definition(campaign)
            data.pop(field)
            self.assertIn(field, self.post("experiments/", data).data, field)

    def test_positive_email_metric_requires_an_email_exposure_and_positive_email_reply(self):
        lead = self.upload()
        campaign = lead.campaign_ref
        campaign.status = Campaign.Status.ACTIVE
        campaign.save(update_fields=["status"])
        created = self.post("experiments/", self.experiment_definition(campaign, primary_metric="Positive email reply rate"))
        self.assertEqual(created.status_code, 201, created.data)
        experiment = Experiment.objects.get(pk=created.data["id"])
        self.command(lead, "initialize")
        self.command(lead, "outbound", AT + timedelta(days=1), channel="Email")
        self.command(lead, "reply", AT + timedelta(days=2), channel="LinkedIn", value="Positive", text="Interested")
        self.command(lead, "reply", AT + timedelta(days=3), channel="Email", value="Neutral", text="Thanks")
        mature_at = AT + timedelta(days=16)
        counts = experiment_results(experiment, mature_at)["arms"][lead.test_group]
        self.assertEqual((counts["mature"], counts["converted"], counts["rate"]), (1, 0, 0))
        self.command(lead, "reply", AT + timedelta(days=4), channel="Email", value="Positive", text="Interested")
        counts = experiment_results(experiment, mature_at)["arms"][lead.test_group]
        self.assertEqual((counts["mature"], counts["converted"], counts["rate"]), (1, 1, 1))

    def test_historical_references_are_filterable_and_can_gain_a_definition(self):
        first = self.payload["tabs"][MAIN]
        first["rows"][0][first["headers"].index("Test")] = "HISTORICAL-TEST"
        self.assertFalse(Campaign.objects.filter(built_in_offer__isnull=True).exists())
        import_snapshot(self.payload)
        self.assertFalse(Campaign.objects.filter(built_in_offer__isnull=True).exists())
        prospect = self.upload()
        placeholder = prospect.experiment
        self.assertTrue(placeholder.historical_reference)
        self.assertIn(placeholder.code, [entry["code"] for entry in self.get("catalog/")["experiments"]])
        self.assertEqual(len(self.get("prospects/", experiment=placeholder.code)["rows"]), 1)
        response = self.post(f"experiments/{placeholder.pk}/",
                             self.experiment_definition(prospect.campaign_ref, hypothesis="Explicit operator definition"))
        self.assertEqual(response.status_code, 200, response.data)
        placeholder.refresh_from_db()
        self.assertFalse(placeholder.historical_reference)
        self.assertEqual(placeholder.hypothesis, "Explicit operator definition")

    def test_country_options_match_existing_leads_and_save_new_selections(self):
        for label, country in (
            ("First US", "US"), ("Second US", "United States"),
            ("First UK", "GB"), ("Second UK", "UK"),
            ("First Canada", "CA"), ("Second Canada", "Canada"),
            ("First Australia", "AU"), ("Second Australia", "Australia"),
            ("Foreign", "France"), ("Explicit Other", "Other"), ("Unknown", ""),
        ):
            Prospect.objects.create(unresolved_company_name=label, country=country)

        catalog = self.get("catalog/")
        self.assertEqual(catalog["countries"], ["US", "UK", "Canada", "Australia", "Other"])
        for country in catalog["countries"][:-1]:
            rows = self.get("prospects/", country=country)["rows"]
            self.assertEqual(len(rows), 3 if country == "US" else 2)
            self.assertEqual({row["country_option"] for row in rows}, {country})
        rows = self.get("prospects/", country="Other")["rows"]
        self.assertEqual({row["country"] for row in rows}, {"France", "Other"})
        self.assertEqual({row["country_option"] for row in rows}, {"Other"})

        response = self.post("prospects/", {"key": str(uuid4()), "changes": {"contact_name": "New lead", "country": "Canada"}})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Prospect.objects.get(pk=response.data["prospect"]).country, "CA")
        self.assertEqual(Prospect.objects.get(unresolved_company_name="Foreign").country, "France")

    def test_role_dropdown_filters_titles_without_rewriting_history(self):
        for label, role in (
            ("First CEO", "CEO"), ("Second CEO", "Chief Executive Officer"),
            ("CFO", "Chief Financial Officer"), ("Director", "Director"),
            ("Managing Director", "Managing Director"), ("Historical", "Operations"),
        ):
            Prospect.objects.create(unresolved_company_name=label, buyer_role=role)
        self.assertEqual(self.get("catalog/")["roles"], [
            "CEO", "Owner", "Founder", "CFO", "COO", "Head of Operations", "Head of Finance",
            "Director", "Managing Director", "President", "Vice President", "Other",
        ])
        self.assertEqual(
            {row["company_name"] for row in self.get("prospects/", role="CEO")["rows"]},
            {"First CEO", "Second CEO"},
        )
        self.assertEqual([row["company_name"] for row in self.get("prospects/", role="Director")["rows"]], ["Director"])
        self.assertEqual([row["role_option"] for row in self.get("prospects/", role="CFO")["rows"]], ["CFO"])

        Activity.objects.create(
            company_label="Finance", buyer_role="Chief Financial Officer", kind="Reply Received",
            source="historical", date=AT.date(),
        )
        Deal.objects.create(company_label="Finance", buyer_role="CFO", stage="Qualified")
        self.assertEqual(len(self.get("activity/", role="CFO")["rows"]), 1)
        self.assertEqual(self.get("opportunities/", role="CFO")["rows"][0]["company_label"], "Finance")
        self.assertTrue(any("Unlinked" in gap for gap in self.get("intelligence/overview/")["gaps"]))

        response = self.post("prospects/", {"key": str(uuid4()), "changes": {"contact_name": "New lead", "buyer_role": "Founder"}})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(Prospect.objects.get(pk=response.data["prospect"]).buyer_role, "Founder")
        self.assertEqual(Prospect.objects.get(unresolved_company_name="Second CEO").buyer_role, "Chief Executive Officer")
        self.assertEqual(Prospect.objects.get(unresolved_company_name="Historical").buyer_role, "Operations")

    def test_prospect_status_dropdown_options_and_audited_actions(self):
        prospect = self.upload()
        statuses = ["New", "Active Outreach", "Engaged", "Converted to Opportunity", "Disqualified", "Paused"]
        self.assertEqual(self.get("catalog/")["prospect_statuses"], statuses)
        path = f"prospects/{prospect.pk}/action/"
        invalid = self.post(path, {"key": str(uuid4()), "action": "status", "value": "Completed"})
        self.assertEqual(invalid.status_code, 400, invalid.data)

        for status in statuses:
            payload = {"key": str(uuid4()), "action": "status", "value": status}
            response = self.post(path, payload)
            self.assertEqual(response.status_code, 200, response.data)
            replay = self.post(path, payload)
            self.assertEqual(replay.data, response.data)
            self.assertEqual([item["id"] for item in self.get("prospects/", status=status)["rows"]], [str(prospect.pk)] + (
                [str(Prospect.objects.get(unresolved_company_name="Unresolved Archive").pk)] if status == "Engaged" else []
            ))
        self.assertEqual(Activity.objects.filter(prospect=prospect, kind="Prospect status updated").count(), 5)
        self.assertEqual(Activity.objects.filter(prospect=prospect, kind="Converted to Opportunity").count(), 1)
        self.assertEqual(Deal.objects.filter(company=self.company).count(), 1)
