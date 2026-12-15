from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from urllib.parse import urlencode
from uuid import uuid4
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient
from twilio.request_validator import RequestValidator
from requests.exceptions import Timeout

from gtm.crm.models import Activity, ApolloTask, Campaign, CopyAssignment, Experiment, Prospect
from gtm.fixtures import row
from gtm.intake import import_batch
from gtm.models import Enrollment, Hold, OutboxAction, SimulatedApolloUpdate, Suppression, TouchEvent, WorkItem
from gtm.simulator import SimulatedApollo
from gtm.tests import NOW
from gtm.transitions import enforce_holds, update_work
from gtm.worker import run_worker

from .apollo import dispatch_apollo
from .config import DialerError, normalize
from .context import current_script
from .media import asset_path, observe_recording, reconcile_recording, run_media_job
from .models import Attempt, CallScript, Leg, Recording, SimulatedCall
from .services import callback_time, cancel_reservation, claim_grant, disposition, grant_value, observe, reserve
from .voice import hang_up, reconcile, simulate_start


def seed(number=1):
    import_batch([row(f"dialer-{index}") for index in range(number)], NOW - timedelta(days=1), "dialer-test")
    at = NOW - timedelta(hours=5)
    run_worker(at)
    SimulatedApolloUpdate.objects.bulk_create([
        SimulatedApolloUpdate(provider_id=f"sim-dialer-send-{item.pk}", revision=1, enrollment=item,
                              kind="sent", occurred_at=NOW - timedelta(hours=4))
        for item in Enrollment.objects.all()
    ])
    run_worker(NOW)
    return list(WorkItem.objects.filter(channel="call").order_by("pk"))


def wrap(operator, attempt, key=None, value="no_answer", **fields):
    defaults = {"notes": "", "operator_zone": "Europe/Amsterdam", "callback_zone": "", "callback_local": "",
                "callback_occurrence": "", "meeting_date": "", "target": None, "heard": None, "continued": None,
                "opener_capture": "unknown"}
    return disposition(operator, attempt.pk, key or uuid4(), value, NOW, **(defaults | fields))


@override_settings(DIALER_MODE="simulation", DIALER_OPERATOR="preview", CALIBRE_PREVIEW_TIME=NOW.isoformat())
class DialerTests(TestCase):
    def setUp(self):
        self.items = seed(2)
        self.operator = get_user_model().objects.create_user("preview")
        self.api = APIClient()
        self.api.force_authenticate(self.operator)

    def start(self, item=None):
        attempt, _ = reserve(self.operator, (item or self.items[0]).pk, uuid4(), NOW)
        return simulate_start(attempt, NOW)

    def test_api_flow_exact_callback_replay_after_remote_removal(self):
        first = self.items[0]
        request = {"key": str(uuid4())}
        result = self.api.post(reverse("dialer-work", args=[first.pk]), request, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        reserved = result.data["attempt"]["id"]
        self.assertEqual(self.api.post(reverse("dialer-work", args=[first.pk]), request, format="json").data["attempt"]["id"], reserved)
        self.assertEqual(self.api.post(reverse("dialer-simulate", args=[reserved]), {}, format="json").status_code, 200)
        WorkItem.objects.filter(pk=first.pk).update(state="removed")
        self.assertEqual(self.api.post(reverse("dialer-hangup", args=[reserved]), {}, format="json").status_code, 200)
        outcome = {"key": str(uuid4()), "value": "crm_callback", "callback_local": "2027-11-07T01:30",
                   "callback_zone": "America/New_York", "callback_occurrence": "second", "target": True}
        for _ in range(2):
            saved = self.api.post(reverse("dialer-outcome", args=[reserved]), outcome, format="json")
            self.assertEqual(saved.status_code, 200, saved.data)
            self.assertEqual(saved.data["sync"], "removed")
        first.refresh_from_db()
        self.assertEqual(first.follow_up_at.isoformat(), "2027-11-07T06:30:00+00:00")
        self.assertFalse(OutboxAction.objects.filter(work=first, operation="complete").exists())
        self.assertEqual(Activity.objects.filter(channel="Phone", kind="Outbound Touch").count(), 1)
        altered = self.api.post(reverse("dialer-outcome", args=[reserved]), outcome | {"notes": "Changed"}, format="json")
        self.assertEqual(altered.status_code, 409)
        self.assertEqual(self.api.get(reverse("dialer-desk")).data["callbacks"][0]["zone"], "America/New_York")
        self.assertEqual(self.api.get(reverse("crm-activity")).data["rows"][0]["dial_attempt"], reserved)

    def test_simulated_recording_starts_once_and_next_prospect_is_ready_to_dial(self):
        first, second = self.items
        attempt = self.start(first)
        self.assertEqual(attempt.recording.decision, "automatic_preview")
        self.assertEqual(attempt.recording.status, "capturing")
        self.assertEqual(attempt.recording.started_at, attempt.answered_at)
        replay = self.api.post(reverse("dialer-simulate", args=[attempt.pk]), {}, format="json")
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(Recording.objects.filter(attempt=attempt).count(), 1)
        route = reverse("dialer-next-prospect", args=[attempt.pk])
        self.assertIsNone(self.api.get(route).data["prospect"])
        hang_up(attempt, NOW)
        self.assertIsNone(self.api.get(route).data["prospect"])
        attempt.refresh_from_db()
        wrap(self.operator, attempt)
        candidate = self.api.get(route).data["prospect"]
        self.assertEqual(candidate["work"], str(second.pk))
        self.assertEqual(candidate["buyer"], second.message.enrollment.slot.contact.name)
        self.assertEqual(Attempt.objects.count(), 1)
        request = {"key": str(uuid4())}
        result = self.api.post(reverse("dialer-work", args=[candidate["work"]]), request, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        started = self.api.post(reverse("dialer-simulate", args=[result.data["attempt"]["id"]]), {}, format="json")
        self.assertEqual(started.data["recording"]["status"], "capturing")
        self.assertEqual(started.data["work"], candidate["work"])

    def test_campaign_opener_can_be_versioned_and_linked_to_a_call_test(self):
        work = self.items[0]
        enrollment = work.message.enrollment
        campaign = Campaign.objects.create(name="Preview opener campaign", status=Campaign.Status.ACTIVE)
        original = CallScript.objects.create(scope="calibre", campaign=campaign, opener="Provider opener",
                                             script="Provider script", version="live-seed", enabled=True)
        Prospect.objects.filter(from_company_intake=True, company=enrollment.company).update(
            contact=enrollment.slot.contact, campaign_ref=campaign,
        )
        experiment = self.api.post("/api/crm/experiments/", {
            "hypothesis": "Try a short opener", "variant_a": "Opener A", "variant_b": "Opener B",
            "primary_metric": "Positive call outcomes", "status": "Active", "dialer_only": True,
            "eligible_campaigns": [campaign.name], "enrollment_start": NOW.date(), "enrollment_stop": NOW.date(),
        }, format="json")
        self.assertEqual(experiment.status_code, 201, experiment.data)
        experiment_id = experiment.data["id"]
        endpoint = reverse("dialer-opener", args=[campaign.pk])
        saved = self.api.post(endpoint, {
            "opener": "My edited opener", "script": "Ask about the workflow", "experiment": experiment_id,
            "version": original.version,
        }, format="json")
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(str(saved.data["experiment"]), experiment_id)
        self.assertEqual(current_script("calibre", campaign, "live"), original)
        call = self.start(work)
        self.assertIn(call.context["opener"], ["Opener A", "Opener B"])
        self.assertEqual(call.context["script_version"], saved.data["version"])
        unlinked = self.api.post(endpoint, {
            "opener": "New default", "script": "", "experiment": None, "version": saved.data["version"],
        }, format="json")
        self.assertEqual(unlinked.status_code, 200, unlinked.data)
        self.assertEqual(self.api.get(endpoint).data["opener"], "New default")
        call.refresh_from_db()
        self.assertEqual(call.context["script_version"], saved.data["version"])
        self.assertEqual(CallScript.objects.filter(campaign=campaign, preview_only=True, enabled=False).count(), 1)
        self.api.force_authenticate(get_user_model().objects.create_user("other-opener-operator"))
        self.assertEqual(self.api.get(endpoint).status_code, 409)

    def test_scope_and_destination_checks(self):
        self.assertEqual(normalize("+1 416 555 0100", ("US",)), None)
        self.assertEqual(normalize("+1 202 555 0100", ("US",)), "+12025550100")
        self.assertEqual(normalize("+31 20 123 4567", ("US",)), None)
        attempt = self.start()
        self.api.force_authenticate(get_user_model().objects.create_user("other"))
        self.assertEqual(self.api.get(reverse("dialer-attempt", args=[attempt.pk])).status_code, 404)
        self.assertEqual(self.api.get(reverse("dialer-audio", args=[attempt.pk])).status_code, 404)
        self.assertFalse(self.api.get(reverse("dialer-desk")).data["enabled"])

    def test_late_hold_revokes_unclaimed_authorization_and_dnc_survives_late_closure(self):
        first, second = self.items
        attempt, _ = reserve(self.operator, first.pk, uuid4(), NOW)
        Hold.objects.create(company=first.message.enrollment.company, reason="Review", released_at=None)
        _, result = claim_grant(attempt.pk, grant_value(attempt), attempt.account, attempt.identity, "CA" + "1" * 32, NOW)
        self.assertEqual(result, "rejected")
        self.assertFalse(Leg.objects.filter(attempt=attempt).exists())
        active = self.start(second)
        company = second.message.enrollment.company
        Hold.objects.create(company=company, reason="Reply received")
        enforce_holds(company, NOW)
        active = hang_up(active, NOW)
        saved = wrap(self.operator, active, value="crm_dnc")
        self.assertTrue(saved.touch_id)
        self.assertTrue(Suppression.objects.filter(channel="call").exists())
        self.assertFalse(OutboxAction.objects.filter(work=second, operation="complete").exists())
        self.assertFalse(WorkItem.objects.get(pk=second.pk).follow_up_at)

    def test_expired_unclaimed_revoke_and_late_callback_sequence(self):
        first, second = self.items
        attempt, _ = reserve(self.operator, first.pk, uuid4(), NOW)
        cancel_reservation(self.operator, attempt.pk, NOW)
        self.assertEqual(claim_grant(attempt.pk, grant_value(attempt), attempt.account, attempt.identity,
                                    "CA" + "1" * 32, NOW)[1], "rejected")
        active = self.start(second)
        sim = SimulatedCall.objects.get(attempt=active)
        observe(active.pk, active.account, sim.child_sid, "child", "completed", NOW,
                parent_sid=sim.parent_sid, sequence=3)
        observe(active.pk, active.account, sim.child_sid, "child", "ringing", NOW,
                parent_sid=sim.parent_sid, sequence=1)
        self.assertEqual(active.legs.get(kind="child").status, "completed")
        self.assertTrue(Attempt.objects.get(pk=active.pk).line_open)
        SimulatedCall.objects.filter(pk=sim.pk).update(parent_status="completed", child_status="completed")
        self.assertFalse(reconcile(active, NOW).line_open)

    def test_callback_time_rejects_dst_gap_and_ambiguous_time(self):
        with self.assertRaises(DialerError):
            callback_time("2027-03-14T02:30", "America/New_York", "")
        with self.assertRaises(DialerError):
            callback_time("2027-11-07T01:30", "America/New_York", "")
        first = callback_time("2027-11-07T01:30", "America/New_York", "first")
        second = callback_time("2027-11-07T01:30", "America/New_York", "second")
        self.assertEqual(second - first, timedelta(hours=1))

    def test_apollo_exact_binding_survives_uncertain_then_removed(self):
        attempt = self.start()
        saved = wrap(self.operator, hang_up(attempt, NOW))
        original = saved.binding["task_id"]
        action = saved.outbox
        self.assertEqual(action.payload["dialer_binding"]["task_id"], original)
        ApolloTask.objects.create(remote_id=original, channel="call", message=attempt.work.message,
                                  due_at=NOW, state="deleted")
        run_worker(NOW, SimulatedApollo(delayed_keys=[action.key]))
        action.refresh_from_db()
        self.assertEqual(action.state, OutboxAction.State.UNCERTAIN)
        from gtm.models import SimulatedApolloWrite
        SimulatedApolloWrite.objects.filter(operation_key=action.key).update(visible=True)
        run_worker(NOW)
        action.refresh_from_db()
        self.assertEqual(action.remote_id, original)
        self.assertEqual(action.payload["dialer_result"], "removed")

    def test_live_apollo_adapter_reads_original_task_after_ambiguous_write(self):
        saved = wrap(self.operator, hang_up(self.start(), NOW))
        action = saved.outbox
        binding = saved.binding | {"provider": "apollo", "tenant": "fixture-apollo"}
        action.payload = {"dialer_binding": binding}
        action.save(update_fields=["payload"])
        original = {"id": binding["task_id"], "contact_id": binding["contact_id"], "type": "call"}

        def response(status):
            reply = Mock(status_code=200)
            reply.json.return_value = {"task": original | {"status": status}}
            return reply

        with override_settings(DIALER_MODE="live", DIALER_LIVE_APPROVED=True, DIALER_APOLLO_APPROVED=True,
                               DIALER_APOLLO_TENANT="fixture-apollo", DIALER_APOLLO_KEY="fixture"):
            with patch("gtm.dialer.apollo.requests.get", side_effect=[
                response("scheduled"), response("scheduled"), response("completed"),
            ]) as get, patch("gtm.dialer.apollo.requests.post", side_effect=Timeout) as post:
                self.assertTrue(dispatch_apollo())
                for _ in range(2):
                    OutboxAction.objects.filter(pk=action.pk).update(lease_until=timezone.now() - timedelta(seconds=1))
                    self.assertTrue(dispatch_apollo())
                self.assertEqual(post.call_count, 1)
                self.assertEqual(get.call_count, 3)
                self.assertTrue(all(call.args[0].endswith("/" + binding["task_id"]) for call in get.call_args_list))
        action.refresh_from_db()
        self.assertEqual(action.state, OutboxAction.State.CONFIRMED)
        self.assertEqual(action.payload["dialer_result"], "externally_completed")

    def test_late_media_during_next_call_playback_restore_and_delete(self):
        with TemporaryDirectory() as folder, override_settings(DIALER_MEDIA_ROOT=folder, DIALER_DELETION_ROOT=folder + "/deletions"):
            call_a = self.start()
            call_a = hang_up(call_a, NOW)
            wrap(self.operator, call_a, value="connected", target=True, opener_capture="captured")
            call_b = self.start(self.items[1])
            reconcile_recording(call_a, NOW)
            reconcile_recording(call_a, NOW)
            for _ in range(3):
                self.assertTrue(run_media_job(timezone.now()))
            recording = Recording.objects.get(attempt=call_a)
            self.assertEqual(recording.status, "ready")
            self.assertEqual(recording.coaching["segment_id"], "s2")
            self.assertEqual(Recording.objects.get(attempt=call_b).status, "capturing")
            self.assertEqual(len(list(Path(folder).glob("*.wav"))), 1)
            attempt_url = reverse("dialer-attempt", args=[call_a.pk])
            audio_url = reverse("dialer-audio", args=[call_a.pk])
            sample = self.api.get(audio_url, HTTP_RANGE="bytes=0-31")
            self.assertEqual(sample.status_code, 206)
            self.assertEqual(len(b"".join(sample.streaming_content)), 32)
            asset_path(recording).unlink()
            self.assertEqual(self.api.get(attempt_url).data["recording"]["status"], "unavailable")
            self.assertEqual(self.api.get(audio_url).status_code, 404)
            self.api.post(reverse("dialer-retry-media", args=[call_a.pk]), {}, format="json")
            self.assertTrue(run_media_job(timezone.now()))
            self.api.post(reverse("dialer-delete-media", args=[call_a.pk]), {}, format="json")
            self.assertEqual(self.api.get(audio_url).status_code, 404)
            self.assertTrue(run_media_job(timezone.now()))
            recording.refresh_from_db()
            self.assertEqual((recording.status, recording.segments, recording.coaching), ("deleted", [], {}))
            self.assertFalse(asset_path(recording).exists())
            self.assertTrue(Attempt.objects.get(pk=call_b.pk).line_open)

    def test_media_disk_failure_does_not_block_voice_or_outcome(self):
        with TemporaryDirectory() as folder, override_settings(DIALER_MEDIA_ROOT=folder, DIALER_DELETION_ROOT=folder + "/deletions"):
            call_a = self.start()
            call_a = hang_up(call_a, NOW)
            wrap(self.operator, call_a)
            reconcile_recording(call_a, NOW)
            with patch("gtm.dialer.media.download_audio", side_effect=OSError("test disk full")):
                self.assertTrue(run_media_job(timezone.now()))
            failed = Recording.objects.get(attempt=call_a)
            self.assertTrue(failed.error)
            self.assertFalse(failed.relative_path)
            call_b = self.start(self.items[1])
            self.assertEqual(call_b.state, "connected")
            wrap(self.operator, hang_up(call_b, NOW))
            self.api.post(reverse("dialer-retry-media", args=[call_a.pk]), {}, format="json")
            self.assertTrue(run_media_job(timezone.now()))
            failed.refresh_from_db()
            self.assertEqual(failed.status, "audio_ready")
            with asset_path(failed).open("ab") as file:
                file.write(b"corruption")
            self.assertEqual(self.api.get(reverse("dialer-audio", args=[call_a.pk])).status_code, 404)

    def test_company_opener_assignment_is_reused_and_voicemail_is_not_exposure(self):
        work = self.items[0]
        enrollment = work.message.enrollment
        company = enrollment.company
        campaign = Campaign.objects.create(name="Test calls", status="active")
        Prospect.objects.filter(from_company_intake=True, company=company).update(
            contact=enrollment.slot.contact, campaign_ref=campaign,
        )
        experiment = Experiment.objects.create(code="dialer-test", status=Experiment.Status.ACTIVE, dialer_only=True,
            enrollment_start=NOW.date(), enrollment_stop=NOW.date(), variant_a="Opener A", variant_b="Opener B")
        experiment.campaigns.add(campaign)
        CallScript.objects.create(scope="calibre", campaign=campaign, experiment=experiment, version="one",
                                  opener="Default", script="Script", enabled=True)
        assert not CopyAssignment.objects.filter(experiment=experiment).exists()
        first, _ = reserve(self.operator, work.pk, uuid4(), NOW)
        cancel_reservation(self.operator, first.pk, NOW)
        second = self.start(work)
        self.assertEqual(first.context["assignment_id"], second.context["assignment_id"])
        self.assertEqual(CopyAssignment.objects.filter(experiment=experiment, company=company).count(), 1)
        second = hang_up(second, NOW)
        with self.assertRaises(DialerError):
            wrap(self.operator, second, value="crm_voicemail", target=True, heard=True)
        wrap(self.operator, second, value="crm_voicemail")
        report = self.api.get(reverse("dialer-desk")).data["experiments"][0]
        self.assertEqual((report["assigned"], report["exposure"], report["voicemail"]), (1, 0, 1))

    @override_settings(
        DIALER_MODE="controlled", DIALER_PUBLIC_ORIGIN="https://voice.example", DIALER_PUBLIC_HOST="voice.example",
        DIALER_ACCOUNT="AC" + "1" * 32, DIALER_APP="AP" + "2" * 32, DIALER_KEY="SK" + "3" * 32,
        DIALER_KEY_SECRET="fixture", DIALER_AUTH_TOKEN="fixture-auth", DIALER_CALLER_ID="+12025550199",
        DIALER_TEST_NUMBERS=("+31201234567",), ALLOWED_HOSTS=["testserver", "voice.example"],
    )
    def test_signed_webhook_only_returns_dial_once(self):
        item = self.items[0]
        enrollment = item.message.enrollment
        contact = enrollment.slot.contact
        contact.phone = "+31201234567"
        contact.save(update_fields=["phone"])
        campaign = Campaign.objects.create(name="Controlled test", status="active")
        Prospect.objects.filter(from_company_intake=True, company=enrollment.company).update(
            contact=contact, campaign_ref=campaign,
        )
        CallScript.objects.create(scope="calibre", campaign=campaign, version="one", opener="Hello", script="Test", enabled=True)
        attempt, _ = reserve(self.operator, item.pk, uuid4(), NOW)
        path = reverse("twilio-voice") + "?source=a%2Bb"
        body = {"AccountSid": attempt.account, "CallSid": "CA" + "4" * 32, "From": "client:" + attempt.identity,
                "DialGrant": grant_value(attempt), "NewField": "unchanged"}
        def post(data, signature=None):
            signature = signature or RequestValidator("fixture-auth").compute_signature("https://voice.example" + path, data)
            return self.api.post(path, urlencode(data), content_type="application/x-www-form-urlencoded",
                                 HTTP_HOST="voice.example", HTTP_X_TWILIO_SIGNATURE=signature)
        self.assertEqual(post(body, "bad").status_code, 403)
        initial = post(body)
        self.assertContains(initial, "<Dial")
        self.assertContains(initial, "+31201234567")
        repeated = post(body)
        self.assertEqual(repeated.status_code, 409)
        self.assertNotIn(b"<Hangup", repeated.content)
        self.assertNotIn(b"<Dial", post(body | {"CallSid": "CA" + "5" * 32}).content)
        self.assertEqual(Leg.objects.filter(attempt=attempt).count(), 1)
        self.assertEqual(self.api.get("/api/today/", HTTP_HOST="voice.example").status_code, 404)
        self.assertEqual(self.api.get("/api/today/", HTTP_HOST="VOICE.EXAMPLE.").status_code, 404)


@override_settings(DIALER_MODE="simulation", DIALER_OPERATOR="preview")
class DialerAcceptanceTests(TransactionTestCase):
    def test_concurrent_operator_attempt_and_single_pstn_claim(self):
        items = seed(2)
        operator = get_user_model().objects.create_user("preview")
        barrier = Barrier(2)

        def click(item):
            try:
                barrier.wait(timeout=10)
                return reserve(operator, item.pk, uuid4(), NOW)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(click, items))
        self.assertEqual(len({entry.pk for entry, _ in outcomes}), 1)
        attempt = outcomes[0][0]
        self.assertEqual(sum(created for _, created in outcomes), 1)
        barrier = Barrier(2)

        def claim(parent):
            try:
                barrier.wait(timeout=10)
                return claim_grant(attempt.pk, grant_value(attempt), attempt.account, attempt.identity, parent, NOW)[1]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(claim, ["CA" + "1" * 32, "CA" + "2" * 32]))
        self.assertCountEqual(outcomes, ["authorized", "rejected"])

    def test_hundred_attempts_with_faults(self):
        items = seed(100)
        operator = get_user_model().objects.create_user("preview")
        self.assertEqual(len(items), 100)
        prior = None
        with TemporaryDirectory() as folder, override_settings(DIALER_MEDIA_ROOT=folder, DIALER_DELETION_ROOT=folder + "/deletions"):
            for index, item in enumerate(items):
                intent = uuid4()
                attempt, _ = reserve(operator, item.pk, intent, NOW)
                self.assertEqual(reserve(operator, item.pk, intent, NOW)[0].pk, attempt.pk)
                attempt = simulate_start(attempt, NOW)
                sim = SimulatedCall.objects.get(attempt=attempt)
                # Replay after the first response might have been lost. The provider ledger stays at one leg.
                self.assertEqual(claim_grant(attempt.pk, grant_value(attempt), attempt.account, attempt.identity,
                                             sim.parent_sid, NOW)[1], "replay")
                if prior:
                    prior.refresh_from_db()
                    reconcile_recording(prior, NOW)
                    previous_asset = Recording.objects.get(attempt=prior)
                    self.assertFalse(observe_recording(attempt.pk, attempt.account, sim.parent_sid,
                                                       previous_asset.sid, "completed"))
                if index % 20 == 0:
                    prior = attempt
                if index % 4:
                    attempt = hang_up(attempt, NOW, "no-answer")
                else:
                    SimulatedCall.objects.filter(pk=sim.pk).update(parent_status="completed", child_status="completed")
                    attempt = reconcile(attempt, NOW)
                if index % 5 == 0:
                    item.refresh_from_db()
                    update_work(item, WorkItem.State.REMOVED)
                key = uuid4()
                saved = wrap(operator, attempt, key=key)
                self.assertEqual(wrap(operator, attempt, key=key).touch_id, saved.touch_id)
            prior.refresh_from_db()
            reconcile_recording(prior, NOW)
            while run_media_job(timezone.now()):
                pass
            run_worker(NOW)
            self.assertEqual(SimulatedCall.objects.count(), 100)
            self.assertEqual(Attempt.objects.filter(touch__isnull=False).count(), 100)
            self.assertEqual(TouchEvent.objects.filter(kind="manual_outcome").count(), 100)
            self.assertEqual(Activity.objects.filter(channel="Phone", kind="Outbound Touch").count(), 100)
            self.assertEqual(Leg.objects.filter(kind="child").count(), 100)
            completions = OutboxAction.objects.filter(operation="complete")
            self.assertEqual(completions.count(), 80)
            self.assertTrue(all(action.remote_id == action.payload["dialer_binding"]["task_id"] for action in completions))
            self.assertEqual(Recording.objects.filter(decision="automatic_preview").count(), 100)
            self.assertEqual(Recording.objects.filter(status="ready").count(), 5)
            self.assertEqual(len(list(Path(folder).glob("*.wav"))), 5)
