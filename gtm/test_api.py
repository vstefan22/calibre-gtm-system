from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from .crm.models import Prospect
from .fixtures import fit_pass, prebuilt_pass, row
from .intake import import_batch
from .models import (
    Enrollment, FeedCoverage, Hold, Offer, OutboxAction, SimulatedApolloUpdate,
    SimulatedApolloWrite, Suppression, TouchEvent, WorkItem,
)
from .tests import NOW
from .worker import run_worker


@override_settings(CALIBRE_PREVIEW_TIME=NOW.isoformat())
class WorkspaceAPITests(TestCase):
    def setUp(self):
        import_batch([row("studio")], NOW - timedelta(days=1), "studio")
        run_worker(NOW - timedelta(hours=5))
        enrollment = Enrollment.objects.get()
        SimulatedApolloUpdate.objects.create(
            provider_id="test-api-email", revision=1, enrollment=enrollment,
            kind="sent", occurred_at=NOW - timedelta(hours=4),
        )
        run_worker(NOW)
        self.item = WorkItem.objects.get()
        self.user = get_user_model().objects.create_user("operator", password="fake-api-password")
        self.client = APIClient(enforce_csrf_checks=True)

    def signed_in(self):
        session = reverse("api-session")
        token = self.client.get(session).json()["csrf_token"]
        response = self.client.post(
            session, {"username": "operator", "password": "fake-api-password"}, format="json", HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["authenticated"])
        self.assertNotEqual(response.json()["csrf_token"], token)
        self.csrf = response.json()["csrf_token"]
        return self.client

    def post_action(self, action, data):
        return self.client.post(
            reverse(f"api-work-{action}", args=[self.item.pk]), data, format="json", HTTP_X_CSRFTOKEN=self.csrf,
        )

    def test_history_only_displays_and_routes_current_offers(self):
        from .intake import preview_route

        self.signed_in()
        screen = self.item.message.enrollment.assignment.screening
        screen.results["adobe"] = {"status": "conflict", "checks": {}}
        screen.save(update_fields=["results"])
        self.assertEqual(preview_route(screen), [Offer.FIT])
        path = reverse("api-screening")
        self.assertEqual(self.client.get(path, {"offer": "adobe"}).status_code, 400)
        queue = self.client.get(path, {"history": "1", "result": ""}).json()
        self.assertEqual(len(queue["rows"][0]["offers"]), 2)
        detail = self.client.get(reverse("api-company", args=[screen.company_id])).json()
        self.assertEqual({r["code"] for r in detail["screens"][0]["offers"]}, {"fit", "prebuilt"})
        screen.refresh_from_db()
        self.assertIn("adobe", screen.results)

    def test_screening_queue_filters_failed_offer_and_keeps_history(self):
        path = reverse("api-screening")
        self.assertEqual(self.client.get(path).status_code, 403)
        failed = row("rejected-screen", offers={Offer.DRUPAL: dict(live=True, drupal7=False, organization=True, substantial=True)})
        import_batch([failed], NOW - timedelta(hours=2), "rejected-screen")
        self.signed_in()
        overall = self.client.get(path).json()
        self.assertEqual(len(overall["rows"]), 1, overall)
        self.assertEqual(overall["rows"][0]["company"], "Rejected Screen")
        results = self.client.get(path, {"offer": "drupal", "q": "rejected-screen", "history": "1"}).json()
        self.assertEqual(len(results["rows"]), 1, results)
        entry = results["rows"][0]
        self.assertEqual(entry["offers"][0]["result"], "Rejected")
        self.assertTrue(entry["offers"][0]["checks"])
        company = self.client.get(reverse("api-company", args=[entry["company_id"]])).json()
        self.assertEqual(len(company["screens"]), 1)

    def test_api_login_and_logout_require_csrf_and_reads_require_session(self):
        session = reverse("api-session")
        self.assertEqual(self.client.get(reverse("api-today")).status_code, 403)
        self.assertEqual(self.client.post(session, {"username": "operator"}, format="json").status_code, 403)
        self.signed_in()
        self.assertEqual(self.client.get(reverse("api-today")).status_code, 200)
        self.assertEqual(self.client.delete(session).status_code, 403)
        result = self.client.delete(session, HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(result.status_code, 200)
        self.assertFalse(result.json()["authenticated"])
        self.assertEqual(self.client.get(reverse("api-today")).status_code, 403)

    def test_today_details_start_outcome_and_replay_through_api(self):
        self.signed_in()
        queue = self.client.get(reverse("api-today")).json()
        quota = queue["summary"].pop("quota")
        self.assertEqual(queue["summary"], {"queued": 1, "held": 0, "completed": 0, "target": 50})
        self.assertEqual(quota["calls"], {"completed": 0, "due": 1, "goal": 1})
        self.assertEqual(quota["emails"], {"sent": 1})
        self.assertEqual(quota["linkedin"]["due"], 0)
        work = queue["work"][0]
        self.assertIn("appointment scheduling workflow", work["evidence"])
        self.assertEqual(work["local_zone"], "America/New_York")
        detail_url = reverse("api-work", args=[self.item.pk])
        self.assertEqual(self.client.get(detail_url).json()["state"], "ready")
        self.assertEqual(self.client.post(
            reverse("api-work-start", args=[self.item.pk]), {"key": work["start_key"]}, format="json",
        ).status_code, 403)
        start = self.post_action("start", {"key": work["start_key"]})
        self.assertEqual(start.status_code, 200)
        self.assertEqual(start.json()["work"]["state"], "started")
        initial_outcome_key = work["outcome_key"]
        stale = self.post_action("outcome", {"key": initial_outcome_key, "outcome": "no_answer"})
        self.assertEqual(stale.status_code, 409)
        self.assertIn("task changed", stale.json()["notice"])
        key = stale.json()["work"]["outcome_key"]
        invalid = self.post_action("outcome", {"key": key, "outcome": "made_up"})
        self.assertEqual(invalid.status_code, 400)
        for _ in range(2):
            saved = self.post_action("outcome", {"key": key, "outcome": "no_answer"})
            self.assertEqual(saved.status_code, 200)
            self.assertEqual(saved.json()["work"]["state"], "done")
            self.assertEqual(saved.json()["summary"]["completed"], 1)
        self.assertEqual(self.client.get(detail_url).json()["outcome"], "no_answer")
        self.assertEqual(self.client.get(reverse("api-today"), {"show": "done"}).json()["work"][0]["id"], work["id"])
        self.assertEqual(TouchEvent.objects.filter(kind="manual_outcome").count(), 1)
        self.assertEqual(TouchEvent.objects.filter(kind="actual_call").count(), 1)
        self.assertEqual(OutboxAction.objects.filter(operation="complete", work=self.item).count(), 1)
        run_worker(NOW)
        self.assertEqual(SimulatedApolloWrite.objects.get(operation="create_task").status, "completed")

    def test_stale_feed_and_hold_return_the_current_row(self):
        self.signed_in()
        work = self.client.get(reverse("api-today")).json()["work"][0]
        FeedCoverage.objects.filter(feed="replies").delete()
        response = self.post_action("start", {"key": work["start_key"]})
        self.assertEqual(response.status_code, 409)
        self.assertIn("Waiting for fresh replies coverage", response.json()["notice"])
        Hold.objects.create(company=self.item.message.enrollment.company, reason="Review the buyer reply")
        response = self.post_action("start", {"key": work["start_key"]})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["work"]["reason"], "Review the buyer reply")

    def test_follow_up_uses_saved_calendar_days_in_operator_time_zone(self):
        self.signed_in()
        settings_url = reverse("api-settings")
        self.assertEqual(self.client.get(settings_url).json()["follow_up_days"], 3)
        for days, status in ((0, 400), (366, 400), (5, 200)):
            response = self.client.post(settings_url, {"follow_up_days": days}, format="json", HTTP_X_CSRFTOKEN=self.csrf)
            self.assertEqual(response.status_code, status, response.data)
        work = self.client.get(reverse("api-today")).json()["work"][0]
        self.assertTrue({"opt_out", "needs_review"}.isdisjoint(option["value"] for option in work["outcomes"]))
        key = self.post_action("start", {"key": work["start_key"]}).json()["work"]["outcome_key"]
        for value in ("linkedin_sent", "opt_out", "needs_review"):
            self.assertEqual(self.post_action("outcome", {"key": key, "outcome": value}).status_code, 409)
        result = self.post_action("outcome", {"key": key, "outcome": "follow_up", "operator_zone": "Asia/Tokyo"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(
            TouchEvent.objects.get(kind="follow_up_requested").details["due_at"], "2026-12-13T01:00:00+09:00",
        )

    def test_outcome_replay_keeps_the_original_follow_up_after_settings_change(self):
        self.signed_in()
        work = self.client.get(reverse("api-today")).json()["work"][0]
        key = self.post_action("start", {"key": work["start_key"]}).json()["work"]["outcome_key"]
        data = {"key": key, "outcome": "follow_up", "notes": "Send an overview"}
        self.assertEqual(self.post_action("outcome", data).status_code, 200)
        self.client.post(reverse("api-settings"), {"follow_up_days": 7}, format="json", HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(self.post_action("outcome", data).status_code, 200)
        self.assertEqual(self.post_action("outcome", {**data, "notes": "Changed"}).status_code, 409)
        other_key = f"outcome:{uuid4()}:2"
        original = TouchEvent.objects.get(kind="manual_outcome")
        TouchEvent.objects.create(
            key=f"work:{other_key}", company=original.company, contact=original.contact, message=original.message,
            occurred_at=NOW, kind="manual_outcome", details={"outcome": "follow_up"},
        )
        self.assertEqual(self.post_action("outcome", {**data, "key": other_key}).status_code, 409)
        self.assertEqual(TouchEvent.objects.get(kind="follow_up_requested").details["due_at"], "2026-12-10T17:00:00+01:00")
        self.assertEqual(OutboxAction.objects.filter(operation="complete", work=self.item).count(), 1)

    def test_dnc_suppresses_calls_without_a_follow_up_even_without_a_crm_prospect(self):
        self.signed_in()
        Prospect.objects.filter(from_company_intake=True).update(contact=None)
        work = self.client.get(reverse("api-today")).json()["work"][0]
        key = self.post_action("start", {"key": work["start_key"]}).json()["work"]["outcome_key"]
        response = self.post_action("outcome", {"key": key, "outcome": "crm_dnc"})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.json()["work"]["follow_up_at"])
        self.assertFalse(TouchEvent.objects.filter(kind="follow_up_requested").exists())
        self.assertTrue(Suppression.objects.filter(
            scope="person", key=self.item.message.enrollment.slot.contact.person_key, channel="call",
        ).exists())

    def test_queue_and_crm_query_counts_do_not_grow_per_row(self):
        self.signed_in()
        routes = [reverse("api-today"), reverse("crm-prospects")]
        first = []
        for url in routes:
            with CaptureQueriesContext(connection) as captured:
                self.assertEqual(self.client.get(url).status_code, 200)
            first.append(len(captured))

        import_batch([row(f"query-studio-{i}") for i in range(7)], NOW - timedelta(days=1), "query-studios")
        run_worker(NOW - timedelta(hours=5))
        for enrollment in Enrollment.objects.exclude(pk=self.item.message.enrollment_id):
            SimulatedApolloUpdate.objects.create(
                provider_id=f"query-send-{enrollment.pk}", revision=1, enrollment=enrollment,
                kind="sent", occurred_at=NOW - timedelta(hours=4),
            )
        run_worker(NOW)
        Hold.objects.create(company=self.item.message.enrollment.company, reason="Review the buyer reply")

        for url, count in zip(routes, first, strict=True):
            with CaptureQueriesContext(connection) as captured:
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["page"]["count"], 8)
            self.assertEqual(len(captured), count, url)
        queue = self.client.get(routes[0]).json()["work"]
        self.assertEqual(next(work for work in queue if work["id"] == str(self.item.pk))["reason"], "Review the buyer reply")
        self.assertEqual(sum(not work["reason"] for work in queue), 7)

    def test_company_intake_crm_search_operations_and_empty_filters(self):
        self.signed_in()
        self.assertEqual(self.client.get("/api/pipeline/").status_code, 404)
        crm = self.client.get(reverse("crm-prospects"), {"q": "appointment scheduling", "intake": "1", "page": 2}).json()
        self.assertEqual(crm["page"]["number"], 1)
        lead = crm["rows"][0]
        self.assertTrue(lead["from_company_intake"])
        self.assertEqual(lead["date_added"], NOW.date().isoformat())
        detail = self.client.get(reverse("api-company", args=[lead["company"]])).json()
        self.assertEqual(detail["domain"], "studio.example")
        self.assertEqual(detail["offer"], "Free Fit Check")
        self.assertEqual(len(detail["roster"]), 3)
        self.assertEqual(detail["screens"][0]["url"], "https://studio.example/company")
        checks = {check["label"] for offer in detail["screens"][0]["offers"] for check in offer["checks"]}
        self.assertTrue(any("company-specific indicator of spending" in label for label in checks))
        self.assertTrue(any("identifies the target SaaS product by name" in label for label in checks))
        self.assertNotIn("Visible workflow in prebuilt scope", checks)
        self.assertNotIn("Plausible commercial footprint", checks)
        both = {Offer.FIT: fit_pass(), Offer.PREBUILT: prebuilt_pass()}
        import_batch([row(f"dual-{index}", offers=both, roster_size=2) for index in range(2)], NOW, "pair")
        operations = self.client.get(reverse("api-operations")).json()
        self.assertEqual(operations["offer_totals"], [{"label": "Free Fit Check", "count": 1}, {"label": "Prebuilt shortlist", "count": 1}])
        for tab in ("linkedin", "held", "done", "replies"):
            queue = self.client.get(reverse("api-today"), {"show": tab}).json()
            self.assertEqual((queue["selected"], queue["work"], queue["replies"]), (tab, [], []))


class FrontendShellTests(SimpleTestCase):
    def test_operator_routes_serve_the_built_shell_and_admin_remains_separate(self):
        with TemporaryDirectory() as folder, override_settings(FRONTEND_DIST_ROOT=Path(folder)):
            (Path(folder) / "index.html").write_text('<div id="root"></div>')
            for path in ("/", "/crm/main/?q=appointment", f"/companies/{uuid4()}/", "/operations/", "/settings/", "/login/"):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(b"".join(response.streaming_content), b'<div id="root"></div>')
            self.assertRedirects(self.client.get("/admin/"), "/admin/login/?next=/admin/")
            self.assertEqual(self.client.get("/pipeline/").status_code, 404)
            self.assertEqual(self.client.post(f"/work/{uuid4()}/start/").status_code, 404)

    def test_missing_frontend_build_reports_the_setup_command(self):
        with TemporaryDirectory() as folder, override_settings(FRONTEND_DIST_ROOT=Path(folder)):
            self.assertContains(self.client.get("/"), "npm --prefix frontend run build", status_code=503)
