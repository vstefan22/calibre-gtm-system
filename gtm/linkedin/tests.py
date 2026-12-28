from datetime import date, datetime, timedelta, timezone
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.test.utils import override_settings
from rest_framework.test import APIClient

from gtm.models import SimulatedApolloWrite

from .fixtures import handoff_png, seed_material
from .jobs import advance, claim_step, drain, finish_step, queue_week, writer_input
from .models import Batch, Feedback, Material, Revision, Run, ScheduleConfirmation, Slot
from .providers import ANECDOTE, Draft, FixtureProvider
from .services import AMSTERDAM, cutoff_for, next_monday

FRIDAY = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
SATURDAY = datetime(2026, 12, 12, 8, tzinfo=timezone.utc)
MONDAY = date(2026, 12, 14)
API = "/api/linkedin/"


@override_settings(LINKEDIN_EDITORIAL_PROVIDER="fixture", CALIBRE_PREVIEW_TIME=SATURDAY.isoformat())
class EditorialTests(TestCase):
    def setUp(self):
        self.storage = TemporaryDirectory()
        self.addCleanup(self.storage.cleanup)
        storage_settings = override_settings(MEDIA_ROOT=self.storage.name)
        storage_settings.enable()
        self.addCleanup(storage_settings.disable)
        self.owner = get_user_model().objects.create_user("editor-fixture")
        self.voice, self.alternate = seed_material(self.owner)
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.force_login(self.owner)
        self.csrf = self.client.get("/api/session/").json()["csrf_token"]

    def post(self, url, data, status=200):
        response = self.client.post(API + url, data, format="json", HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def week(self, day=MONDAY):
        return self.client.get(API + f"week/?monday={day}").json()

    @override_settings(LINKEDIN_EDITORIAL_PROVIDER="disabled")
    def test_disabled_generation_does_not_fall_back_to_samples(self):
        self.assertEqual(self.week()["provider"], "disabled")
        result = self.post("week/", {"monday": str(MONDAY)}, 400)
        self.assertIn("enable subscription usage", result["detail"])
        drain(SATURDAY)
        drain(SATURDAY, live=True)
        self.assertFalse(Run.objects.exists())

    def test_legacy_sample_job_requires_explicit_chatgpt_restart(self):
        run = queue_week(self.owner, MONDAY, manual=True)
        with override_settings(LINKEDIN_EDITORIAL_PROVIDER="disabled"):
            drain(SATURDAY)
            self.assertFalse(advance(run.batch_id, SATURDAY))
            self.assertFalse(run.steps.exists())
            self.post("week/", {"action": "stop", "monday": str(MONDAY)}, 202)
            with patch("gtm.linkedin.chatgpt.owner_record", return_value={"enabled": True}):
                self.post("week/", {"monday": str(MONDAY)}, 202)
            run.refresh_from_db()
            self.assertEqual(run.provider, "openai_chatgpt")
            self.assertEqual(run.status, "queued")

    def test_worker_delay_distinguishes_scheduled_wait_and_retry(self):
        from django.utils import timezone as clock
        run = queue_week(self.owner, MONDAY)
        for status, seconds, delayed in [
            ("queued", 10, False), ("queued", 31, True), ("waiting", 3600, False),
            ("running", 299, False), ("running", 301, True), ("retry", 320, False),
            ("retry", 331, True), ("stopped", 600, False),
        ]:
            Run.objects.filter(pk=run.pk).update(status=status, updated_at=clock.now()-timedelta(seconds=seconds))
            self.assertEqual(self.week()["run"]["worker_delayed"], delayed, status)

    def test_stop_and_resume_discards_late_result_and_keeps_completed_work(self):
        run = queue_week(self.owner, MONDAY, manual=True)
        self.assertTrue(advance(run.batch_id, SATURDAY))  # Mine topics.
        self.assertTrue(advance(run.batch_id, SATURDAY))  # Enter writing.
        _, old = claim_step(run.batch_id, SATURDAY)
        self.post("week/", {"action": "stop"}, 202)
        drain(SATURDAY)
        self.assertEqual(self.week()["run"]["status"], "stopped")
        self.assertFalse(finish_step(run.batch_id, old, SATURDAY, None, None))
        self.post("week/", {"action": "run"}, 202)
        _, new = claim_step(run.batch_id, SATURDAY)
        self.assertEqual(old.pk, new.pk)
        self.assertFalse(finish_step(run.batch_id, old, SATURDAY, None, None))
        self.assertTrue(finish_step(run.batch_id, new, SATURDAY, None, None))
        self.assertEqual(run.steps.get(stage="mine").attempts, 1)
        self.assertEqual(Revision.objects.count(), 1)

    def test_stop_only_affects_own_queued_week(self):
        other = get_user_model().objects.create_user("other-fixture")
        from gtm.styles import install
        install(other, "linkedin")
        run = queue_week(other, MONDAY, manual=True)
        self.post("week/", {"action": "stop"}, 404)
        own = queue_week(self.owner, MONDAY, manual=True)
        self.post("week/", {"action": "stop"}, 202)
        self.assertFalse(advance(own.batch_id, SATURDAY))
        run.refresh_from_db()
        self.assertEqual(run.status, "queued")

    def test_style_library_versions_and_isolation(self):
        from gtm.styles import install, catalog
        from django.core.exceptions import ValidationError
        other = get_user_model().objects.create_user("missing-library")
        with self.assertRaises(ValidationError):
            queue_week(other, MONDAY)
        self.assertEqual(catalog(other, "linkedin"), [])
        profiles = self.client.get(API+"styles/").json()
        self.assertEqual(len(profiles), 3)
        run = queue_week(self.owner, MONDAY, style="aprildunford")
        profile = next(p for p in profiles if p["slug"] == "aprildunford")
        self.assertEqual(len(profile["references"][0]["posts"]), 5)
        profile["enabled"] = False
        self.post("styles/", profile)
        self.post("styles/", profile, 409)
        install(self.owner)
        self.assertEqual(len(catalog(self.owner, "linkedin")), 2)
        self.assertEqual(len(catalog(self.owner, "blog")), 3)
        self.assertEqual(run.inputs["styles"][0]["style"]["name"], "April Dunford")
        self.assertEqual(len(run.inputs["materials"]), 4)
        with self.assertRaises(ValidationError):
            queue_week(self.owner, MONDAY + timedelta(weeks=1), style="aprildunford")

    def test_stopped_legacy_week_gets_styles_only_on_resume(self):
        run = queue_week(self.owner, MONDAY)
        run.inputs.pop("styles")
        run.status = "stopped"
        run.save()
        self.assertEqual(queue_week(self.owner, MONDAY).status, "stopped")
        resumed = queue_week(self.owner, MONDAY, manual=True, style="randfishkin")
        self.assertEqual(resumed.status, "queued")
        self.assertEqual(resumed.inputs["styles"][0]["style"]["name"], "Rand Fishkin")

    def test_style_correction_budget(self):
        from .providers import Verdict
        from .jobs import claim_step, finish_step
        run = queue_week(self.owner, MONDAY, manual=True, style="justinwelsh")
        for _ in range(120):
            claim = claim_step(run.batch_id, SATURDAY)
            if claim is False:
                break
            if claim is True:
                continue
            current, step = claim
            verdict = None
            if step.stage == "review":
                verdict = Verdict("ready", "Good evidence.", (), style_feedback="Use an actionable ending.")
            finish_step(run.batch_id, step, SATURDAY, verdict, None)
        first = run.batch.briefs.get(position=0).post
        self.assertEqual(first.revisions.count(), 3)
        for revision in first.revisions.all():
            self.assertEqual(revision.style["name"], "Justin Welsh")
            self.assertEqual(revision.review.decision, "changes_requested")

    def test_style_reaches_writer_separately_from_preferences(self):
        run = queue_week(self.owner, MONDAY)
        advance(run.batch_id, SATURDAY)
        context = writer_input(run, run.batch.briefs.get(position=0))
        self.assertEqual(context.preferences, ())
        self.assertTrue(context.style["instructions"])

    def test_current_and_upcoming_week_are_available_before_opening(self):
        response = self.client.get(API + "week/").json()
        current = MONDAY - timedelta(days=7)
        self.assertEqual(response["current"], str(current))
        self.assertEqual(response["upcoming"], str(MONDAY))
        self.assertEqual(self.week(current)["monday"], str(current))

    def prepared(self):
        self.post("week/", {"monday": str(MONDAY)}, 202)
        drain(SATURDAY)
        week = self.week()
        self.assertEqual(week["ready"], 7)
        return week

    def action(self, slot, action, status=200, **details):
        if action == "schedule" and slot["revision"]:
            details.setdefault("revision_id", slot["revision"]["id"])
        return self.post(f"slots/{slot['id']}/", {"version": slot["version"], "action": action, **details}, status)

    def test_saturday_cutoff_amsterdam_and_automatic_worker(self):
        sunday_before_midnight = datetime(2026, 10, 25, 22, 59, tzinfo=timezone.utc)
        self.assertEqual(next_monday(sunday_before_midnight), date(2026, 10, 26))
        self.assertEqual(next_monday(sunday_before_midnight + timedelta(minutes=1)), date(2026, 11, 2))
        cutoff, provisional = cutoff_for(self.owner, date(2026, 10, 26))
        self.assertTrue(provisional)
        self.assertEqual(cutoff.astimezone(timezone.utc).hour, 7)
        self.post("cutoff/", {"cutoff": "10:30"})
        cutoff, provisional = cutoff_for(self.owner, date(2026, 11, 2))
        self.assertFalse(provisional)
        self.assertEqual(cutoff.astimezone(timezone.utc).strftime("%H:%M"), "09:30")
        drain(FRIDAY - timedelta(days=1))
        self.assertEqual(self.week()["run"]["status"], "waiting")
        self.assertEqual(self.week()["ready"], 0)
        drain(FRIDAY)
        self.assertEqual(self.week()["ready"], 7)
        seen = self.week()
        self.assertEqual([slot["day"] for slot in seen["slots"]], [str(MONDAY + timedelta(days=i)) for i in range(7)])
        counts = [model.objects.count() for model in (Batch, Slot, Revision)]
        self.post("week/", {"monday": str(MONDAY)}, 202)
        drain(SATURDAY)
        self.assertEqual(counts, [model.objects.count() for model in (Batch, Slot, Revision)])
        self.assertEqual([slot["revision"]["id"] for slot in seen["slots"]], [slot["revision"]["id"] for slot in self.week()["slots"]])
        self.assertFalse(SimulatedApolloWrite.objects.exists())

    def test_checker_cites_underlying_material_and_replaces_blocked_draft(self):
        week = self.prepared()
        first = self.client.get(API + f"slots/{week['slots'][0]['id']}/").json()
        checked = first["review"]["claims"][0]
        self.assertEqual(checked["text"], ANECDOTE)
        self.assertEqual(checked["source_id"], first["sources"][0]["id"])
        self.assertEqual(first["revision"]["copy"][checked["start"]:checked["end"]], ANECDOTE)
        self.assertEqual(len({slot["revision"]["angle"] for slot in week["slots"]}), 7)
        self.assertNotIn("A result that needs corroboration", [slot["revision"]["angle"] for slot in week["slots"]])
        rejected = Revision.objects.get(post__brief__angle="A result that needs corroboration")
        self.assertEqual(rejected.review.decision, "changes_requested")
        self.assertEqual(rejected.claim_candidates[0], rejected.review.claims.get().text)
        self.assertTrue(Revision.objects.filter(post__brief__position=None, review__decision="ready",
                                                selected_slots__isnull=True).exists())
        self.assertEqual(set(step["stage"] for step in week["run"]["steps"]), {"mine", "write", "review", "assemble"})

    def test_approval_schedule_stale_edit_and_date_sensitive_swap(self):
        week = self.prepared()
        slot, other = week["slots"][:2]
        self.action(slot, "schedule", 400)
        approved = self.action(slot, "approve")
        self.assertTrue(approved["can_copy"])
        scheduled = self.action(approved, "schedule")
        self.assertEqual(scheduled["scheduling"], "scheduled")
        self.action(approved, "schedule", 409)
        updated = self.post(
            f"slots/{slot['id']}/drafts/",
            {"version": scheduled["version"], "copy": "Try a short walkthrough today before writing a long brief.",
             "format": "text", "source_ids": [], "asset_ids": []}, 201,
        )
        self.assertFalse(updated["can_copy"])
        self.assertEqual(updated["scheduling"], "update_needed")
        self.assertEqual(ScheduleConfirmation.objects.get().revision_id.hex, slot["revision"]["id"].replace("-", ""))
        rechecked = self.action(updated, "review")
        self.assertEqual(rechecked["state"], "ready")
        self.action(rechecked, "swap", other_id=other["id"], other_version=other["version"])
        moved = self.week()["slots"][1]
        self.assertEqual(moved["state"], "in_review")
        self.assertFalse(moved["approved"])
        self.assertEqual(moved["revision"]["target_date"], other["day"])
        self.assertNotEqual(moved["revision"]["id"], rechecked["revision"]["id"])
        confirmation = ScheduleConfirmation.objects.get()
        self.assertEqual(str(confirmation.day), slot["day"])
        actual = self.action(self.week()["slots"][0], "approve")
        self.assertEqual(self.action(actual, "schedule")["scheduling"], "scheduled")
        self.assertEqual(ScheduleConfirmation.objects.count(), 2)

    def test_assets_and_permissions_block_readiness_when_backups_exhausted(self):
        Material.objects.filter(owner=self.owner, kind="asset").update(permitted=False)
        Material.objects.filter(owner=self.owner, kind="note").update(author_confirmed=False)
        self.post("week/", {"monday": str(MONDAY)}, 202)
        drain(SATURDAY)
        week = self.week()
        self.assertEqual(week["run"]["status"], "partial")
        self.assertEqual(week["ready"], 6)
        self.assertEqual(len([s for s in week["slots"] if s["state"] == "blocked" and s["reason"]]), 1)
        self.assertEqual(Revision.objects.get(post__brief__angle="A small map of a costly handoff").review.decision, "blocked")

    def test_recoverable_failure_and_background_compare_and_set(self):
        run = queue_week(self.owner, MONDAY, manual=True)
        slot = self.week()["slots"][0]
        custom = self.post(
            f"slots/{slot['id']}/drafts/", {"version": slot["version"], "copy": "Write down the constraint before planning a new system.", "format": "text"}, 201,
        )
        with patch("gtm.linkedin.jobs.provider_for", side_effect=TimeoutError("Fixture timeout")):
            self.assertFalse(advance(run.batch_id, SATURDAY))
        self.assertEqual(self.week()["run"]["status"], "retry")
        self.assertIn("timeout", self.week()["run"]["error"])
        self.post("week/", {"monday": str(MONDAY)}, 202)
        drain(SATURDAY)
        self.assertEqual(self.week()["slots"][0]["revision"]["id"], custom["revision"]["id"])
        self.assertEqual(run.steps.get(stage="mine").attempts, 2)
        self.assertEqual(run.steps.filter(stage="mine").count(), 1)

    def test_voice_scope_feedback_and_foreign_material_access(self):
        asset = Material.objects.get(owner=self.owner, kind="asset")
        self.post("week/", {"monday": str(MONDAY), "action": "open"}, 202)
        self.post(f"week/{MONDAY}/direction/", {"text": "More technical work."}, 201)
        voice_ref = self.alternate.versions.get()
        self.post(
            f"voices/{self.alternate.pk}/preferences/", {"expected": str(voice_ref.pk), "text": "Prefer concise posts."},
        )
        self.post("week/", {"monday": str(MONDAY), "voice_id": str(self.alternate.pk)}, 202)
        drain(SATURDAY)
        run = Run.objects.get(batch__owner=self.owner)
        self.assertEqual(run.voice.number, 2)
        self.assertEqual(run.inputs["directions"][0]["text"], "More technical work.")
        self.assertEqual(run.batch.briefs.get(position=0).tags, ["technical work"])
        self.assertTrue(Feedback.objects.filter(actor=self.owner, voice=self.alternate, decision="confirmed").exists())
        reference = next(voice for voice in self.client.get(API + "voices/").json() if voice["id"] == str(self.alternate.pk))
        self.assertEqual(reference["reference_status"], "unverified")
        self.assertEqual(self.client.get(API + f"materials/{asset.pk}/file/").status_code, 200)
        stranger = get_user_model().objects.create_user("another-editor")
        other = APIClient()
        other.force_login(stranger)
        slot = run.batch.slots.first()
        self.assertEqual(other.get(API + f"materials/{asset.pk}/file/").status_code, 404)
        self.assertEqual(other.post(API + f"slots/{slot.pk}/", {"version": slot.version, "action": "approve"}, format="json").status_code, 404)
        from gtm.styles import install
        install(stranger, "linkedin")
        outsider_run = queue_week(stranger, MONDAY, manual=True)
        self.assertEqual(outsider_run.inputs["directions"], [])
        self.assertNotIn(str(asset.pk), outsider_run.inputs["materials"])
        self.assertEqual(self.client.post(API + "week/", {"monday": str(MONDAY)}, format="json").status_code, 403)

    def test_writer_omission_does_not_clear_borrowed_personal_facts(self):
        alternate = self.alternate
        voice = alternate.versions.get()
        voice.samples = ["I led the first project at a fintech company."]
        voice.save(update_fields=["samples"])
        with patch.object(FixtureProvider, "draft", return_value=Draft(
            "I led the first project at a fintech company. Ask which problem a first release should solve.", "text", (),
        )):
            self.post("week/", {"monday": str(MONDAY), "voice_id": str(alternate.pk)}, 202)
            drain(SATURDAY)
        self.assertEqual(self.week()["ready"], 0)
        self.assertTrue(Revision.objects.filter(review__claims__kind="first_person", review__claims__finding="unsupported").exists())
        self.assertFalse(Revision.objects.filter(review__decision="ready").exists())
        self.assertEqual(SATURDAY.astimezone(AMSTERDAM).hour, 9)

    def test_unavailable_source_cannot_clear_a_manual_draft(self):
        self.post("week/", {"monday": str(MONDAY), "action": "open"}, 202)
        slot = self.week()["slots"][0]
        created = self.post("materials/", {"kind": "public", "title": "URL only", "url": "https://evidence.example/details",
                                          "provenance": "Founder-provided reference", "permitted": True}, 201)
        saved = self.post(f"slots/{slot['id']}/drafts/",
                          {"version": slot["version"], "copy": "Build a written record of the decision before starting any work.",
                           "format": "text", "source_ids": [created["id"]]}, 201)
        self.assertEqual(self.action(saved, "review")["state"], "blocked")

    def test_next_run_reuses_approved_copy_and_explicit_author_direction(self):
        week = self.prepared()
        slot = week["slots"][0]
        self.action(slot, "approve")
        self.post(f"week/{MONDAY}/direction/", {"text": "Less industry news."}, 201)
        current = self.voice.versions.order_by("-number").first()
        self.post(f"voices/{self.voice.pk}/preferences/", {"expected": str(current.pk), "text": "Keep it concise."})
        following = queue_week(self.owner, MONDAY + timedelta(weeks=1), manual=True)
        self.assertIn(slot["revision"]["copy"], following.inputs["examples"])
        self.assertEqual(following.inputs["directions"][0]["text"], "Less industry news.")
        self.assertIn(slot["revision"]["angle"], following.inputs["prior_angles"])
        self.assertIn("Keep it concise.", following.voice.preferences)

    def test_uploaded_asset_requires_correct_format_and_is_private(self):
        upload = SimpleUploadedFile("handoff.png", handoff_png(), content_type="image/png")
        response = self.client.post(API + "materials/", {
            "kind": "asset", "title": "Synthetic review image", "provenance": "Fixture", "permitted": "true",
            "file": upload,
        }, format="multipart", HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(response.status_code, 201, response.content)
        item = response.json()
        self.assertEqual(self.client.get(item["download"]).status_code, 200)
        self.assertEqual(APIClient().get(item["download"]).status_code, 403)
        self.post("week/", {"monday": str(MONDAY), "action": "open"}, 202)
        slot = self.week()["slots"][0]
        draft = "Write down each handoff before deciding how to automate the process."
        saved = self.post(f"slots/{slot['id']}/drafts/", {
            "version": slot["version"], "copy": draft, "format": "document", "asset_ids": [item["id"]],
        }, 201)
        self.assertEqual(self.action(saved, "review")["state"], "blocked")
