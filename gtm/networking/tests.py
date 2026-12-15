import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connections
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from .evidence import event_url, utc_instant
from .models import DiscoveryRun, NetworkingSettings, ProviderAttempt
from .planning import automatic_week, pass_scopes, plan
from .providers import DiscoveryError, FixtureProvider, OpenAIProvider, SearchResponse, output_records
from .services import claim, drain, finish_run, queue, schedule_due, weekly


MONDAY = date(2026, 12, 14)
AT = datetime(2026, 12, 13, 9, tzinfo=UTC)
ROOT = "/api/networking/"


def revised(record, **changes):
    return replace(record, fields={**record.fields, **changes})


class ResponseContractTests(SimpleTestCase):
    def response(self, *, url="https://events.example.test/events/123", citation=None, opened=True):
        record = {"title": "Founders", "date": "2026-12-14", "format": "online",
                  "source_url": url, "date_evidence": "December 14, 2026"}
        text = json.dumps(record)
        start = text.index("December")
        return {
            "status": "completed", "model": "gpt-5.4-mini", "usage": {"input_tokens": 500, "output_tokens": 100},
            "output": [
                {"type": "web_search_call", "status": "completed",
                 "action": {"type": "open_page" if opened else "search", "url": url}},
                {"type": "message", "content": [{"type": "output_text", "text": text, "annotations": [
                    {"type": "url_citation", "url": citation or url, "start_index": start, "end_index": start + 17},
                ]}]},
            ],
        }

    def test_requires_matching_citation_on_the_date_evidence(self):
        parsed = output_records(self.response())
        self.assertTrue(parsed.records[0].opened)
        self.assertEqual(parsed.usage["tool_calls"], 1)
        self.assertFalse(output_records(self.response(opened=False)).records[0].opened)
        with self.assertRaises(DiscoveryError):
            output_records(self.response(citation="https://events.example.test/events/unrelated"))
        bad = self.response()
        bad["output"][1]["content"][0]["annotations"][0].update(start_index=0, end_index=10)
        with self.assertRaises(DiscoveryError):
            output_records(bad)
        self.assertEqual(event_url("https://event.example.test/event/1?id=a&utm_campaign=b#date"), "https://event.example.test/event/1?id=a#date")
        for value in ("https://event.example.test/", "javascript:alert(1)", "https://127.0.0.1/event", "https://example.test\\@evil.test/e"):
            self.assertEqual(event_url(value), "")

    @override_settings(NETWORKING_API_KEY="synthetic", NETWORKING_DAILY_PASSES=1)
    def test_metered_request_contract(self):
        with patch("gtm.networking.providers.request_json", return_value=self.response()) as request:
            provider = OpenAIProvider()
            provider.search({"kind": "online", "start": str(MONDAY), "end": "2026-12-20"},
                            dict(terms=[], markets=["US"], organizers=[], city_filter="", region_filter="", format_filter="all"))
        args, kwargs = request.call_args
        self.assertTrue(args[0].endswith("/responses"))
        self.assertEqual(kwargs["data"]["tools"][0]["type"], "web_search")
        self.assertFalse(kwargs["data"]["store"])
        self.assertEqual(json.loads(kwargs["data"]["input"])["online_markets"], ["US"])
        self.assertIn("web_search_call.action.sources", kwargs["data"]["include"])

    def test_dst_nonexistent_ambiguous_and_normal_time(self):
        self.assertIsNone(utc_instant(date(2026, 3, 29), "02:30", "Europe/Amsterdam"))
        self.assertIsNone(utc_instant(date(2026, 10, 25), "02:30", "Europe/Amsterdam"))
        self.assertEqual(utc_instant(date(2026, 3, 29), "03:30", "Europe/Amsterdam"), "2026-03-29T01:30:00+00:00")


@override_settings(NETWORKING_PROVIDER="fixture", CALIBRE_PREVIEW_TIME="2026-12-10T12:00:00+01:00")
class NetworkingTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("networking-user")
        self.config = NetworkingSettings.objects.create(owner=self.owner, city="Maastricht")
        self.client = APIClient()
        self.client.force_authenticate(self.owner)

    def travel(self, start, end):
        return self.client.post(ROOT + "travel/", {
            "start": start, "end": end, "country": "BA", "city": "Banja Luka",
        }, format="json")

    def refresh(self, adapter=None):
        response = self.client.post(ROOT + "refresh/", {"week": MONDAY.isoformat()}, format="json")
        self.assertEqual(response.status_code, 202, response.data)
        drain(AT, adapter=adapter, schedule=False)
        return DiscoveryRun.objects.get(pk=response.data["id"])

    def test_midweek_travel_and_next_week_online(self):
        self.assertEqual(self.travel("2026-12-16", "2026-12-27").status_code, 201)
        run = self.refresh()
        week = self.client.get(ROOT + "week/").json()
        self.assertEqual(week["week"], MONDAY.isoformat())
        self.assertEqual(week["run"]["id"], str(run.pk))
        self.assertEqual([event["country"] for event in week["events"]], ["", "NL", "BA"])
        self.assertEqual(week["events"][2]["date"], "2026-12-16")
        self.assertTrue(week["events"][1]["sources"][0]["fixture"])
        next_week = MONDAY + timedelta(days=7)
        queue(self.config.pk, next_week)
        drain(AT, schedule=False)
        self.assertEqual({event["country"] for event in weekly(self.config, next_week)["events"]}, {"BA", ""})

    def test_explicit_filters_organizers_and_overlap(self):
        trip = self.travel("2026-12-16", "2026-12-20")
        self.assertEqual(trip.status_code, 201)
        conflict = self.client.post(ROOT + "travel/", {
            "start": "2026-12-20", "end": "2026-12-20", "country": "NL",
        }, format="json")
        self.assertEqual(conflict.status_code, 400)
        response = self.client.post(ROOT + "settings/", {
            "city_filter": "Banja Luka", "organizers": ["https://organizer.example.test/calendar"],
        }, format="json")
        self.assertEqual(response.status_code, 200)
        run = self.refresh()
        self.assertEqual(run.snapshot["organizers"], ["https://organizer.example.test/calendar"])
        self.assertEqual({event["country"] for event in weekly(self.config, MONDAY)["events"]}, {"", "BA"})
        self.client.post(ROOT + "settings/", {"format_filter": "online"}, format="json")
        self.assertTrue(self.client.get(ROOT + "week/").data["stale"])
        run = self.refresh()
        self.assertEqual(run.passes.count(), 1)
        self.assertEqual(len(weekly(self.config, MONDAY)["events"]), 1)

    def test_partial_retains_event_and_retry_only_failed_pass(self):
        first = self.refresh()
        partial = self.refresh(FixtureProvider(fail_online=True))
        self.assertEqual(partial.status, "partial")
        shown = weekly(self.config, MONDAY)
        self.assertEqual(len(shown["events"]), 2)
        self.assertTrue(shown["stale"])
        self.assertEqual(first.passes.get(scope__kind="online").checked_at, shown["checked_at"])
        recovered = self.refresh()
        self.assertEqual(recovered.status, "success")
        self.assertEqual(recovered.passes.filter(reused_from__isnull=False).count(), 1)
        self.assertEqual(ProviderAttempt.objects.filter(search_pass__run=recovered).count(), 1)
        self.assertEqual(len(weekly(self.config, MONDAY)["events"]), 2)

    def test_clean_empty_and_failed_search_are_distinct(self):
        class Empty:
            def search(self, scope, snapshot):
                return SearchResponse()

        self.assertEqual(self.refresh(Empty()).status, "success")
        self.assertEqual(weekly(self.config, MONDAY)["events"], [])
        self.refresh()

        class Failed:
            def search(self, scope, snapshot):
                raise DiscoveryError("One timeout.", retryable=True)

        failed = self.refresh(Failed())
        self.assertEqual(failed.status, "failed")
        self.assertEqual(ProviderAttempt.objects.filter(search_pass__run=failed).count(), 4)
        self.assertEqual(len(weekly(self.config, MONDAY)["events"]), 2)

    def test_dedup_hybrid_recurring_unknown_and_cancellation(self):
        class Listings(FixtureProvider):
            cancelled = False

            def search(self, scope, snapshot):
                response = super().search(scope, snapshot)
                record = response.records[0]
                hybrid = revised(record, title="Founders meetup", organizer="Founders Exchange",
                                 format="hybrid", country="NL", city="Maastricht", venue="Library",
                                 remote_public=True, recurring=True)
                if scope["kind"] == "online":
                    return SearchResponse([hybrid])
                other_url = "https://other.example.test/event/founders"
                two_days = revised(hybrid, date="2026-12-15", date_evidence="15 december 2026", time="", zone="")
                duplicate = replace(revised(hybrid, source_url=other_url), url=other_url)
                first = revised(hybrid, availability="cancelled") if self.cancelled else hybrid
                new = revised(hybrid, title="Cancelled unseen", date="2026-12-16", date_evidence="16 december 2026", availability="cancelled")
                return SearchResponse([first, duplicate, two_days, new,
                                       revised(hybrid, date="2026-12-17", date_evidence="18 december 2026"),
                                       revised(hybrid, source_url="https://fabricated.example.test/event")])

        provider = Listings()
        self.refresh(provider)
        events = weekly(self.config, MONDAY)["events"]
        self.assertEqual([event["date"] for event in events], ["2026-12-14", "2026-12-15"])
        self.assertEqual(len(events[0]["sources"]), 3)
        self.assertFalse(events[1]["time"])
        provider.cancelled = True
        self.refresh(provider)
        self.assertEqual(weekly(self.config, MONDAY)["events"][0]["availability"], "cancelled")

    def test_date_conflict_and_updated_organizer(self):
        class Conflict(FixtureProvider):
            current = False

            def search(self, scope, snapshot):
                if scope["kind"] == "online":
                    return SearchResponse()
                record = super().search(scope, snapshot).records[0]
                first = revised(record, event_id="slot")
                new = revised(first, date="2026-12-15", date_evidence="15 december 2026",
                              updated_on="2026-12-11" if self.current else "")
                return SearchResponse([first, new])

        adapter = Conflict()
        self.refresh(adapter)
        [event] = weekly(self.config, MONDAY)["events"]
        self.assertEqual(event["date_conflict"], ["2026-12-14", "2026-12-15"])
        self.assertIsNone(event["instant"])
        adapter.current = True
        self.refresh(adapter)
        [event] = weekly(self.config, MONDAY)["events"]
        self.assertEqual(event["date"], "2026-12-15")

    def test_run_scope_and_travel_permissions(self):
        trip = self.travel("2026-12-16", "2026-12-20").json()
        run = self.refresh()
        initial = self.client.get(ROOT + "settings/").json()
        self.client.force_authenticate(get_user_model().objects.create_user("other"))
        self.assertEqual(self.client.get(ROOT + f"runs/{run.pk}/").status_code, 404)
        self.assertEqual(self.client.get(ROOT + f"travel/{trip['id']}/").status_code, 404)
        self.assertEqual(self.client.delete(ROOT + f"travel/{trip['id']}/").status_code, 404)
        self.assertEqual(self.client.get(ROOT + "week/").json()["events"], [])
        self.assertNotEqual(self.client.get(ROOT + "settings/").json(), initial)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(ROOT + "settings/").status_code, 403)

    def test_catch_up_and_superseded_run(self):
        monday = AT + timedelta(days=1)
        self.assertEqual(automatic_week(self.config, monday), MONDAY)
        schedule_due(monday, "fixture")
        schedule_due(monday, "fixture")
        old = claim("fixture")
        self.assertEqual(DiscoveryRun.objects.count(), 1)
        self.assertEqual(queue(self.config.pk, MONDAY).pk, old.pk)
        self.travel("2026-12-16", "2026-12-20")
        finish_run(old)
        old.refresh_from_db()
        self.assertEqual(old.status, "superseded")
        self.assertEqual(self.refresh().status, "success")

    @override_settings(NETWORKING_API_KEY="synthetic", NETWORKING_DAILY_PASSES=1)
    def test_metered_budget_is_reserved_before_request(self):
        run = queue(self.config.pk, MONDAY, provider="openai")
        with patch("gtm.networking.providers.request_json", return_value={"status": "incomplete"}) as request:
            drain(AT, provider="openai", schedule=False)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(ProviderAttempt.objects.filter(search_pass__run=run).count(), 1)
        self.assertIn("budget", run.passes.get(scope__kind="online").error)

    def test_uncertain_day_and_adjacent_periods(self):
        self.travel("2026-12-16", "2026-12-17")
        self.travel("2026-12-18", "2026-12-19")
        self.client.post(ROOT + "travel/", {
            "start": "2026-12-20", "end": "2026-12-20", "country": "BA", "uncertain": True,
        }, format="json")
        snapshot = plan(self.config, MONDAY)
        self.assertEqual(len(pass_scopes(snapshot)), 3)
        self.assertEqual(snapshot["locations"][1]["end"], "2026-12-19")
        self.assertTrue(snapshot["locations"][2]["uncertain"])


class WorkerConcurrencyTests(TransactionTestCase):
    def test_concurrent_manual_and_scheduler_share_a_database_operation(self):
        config = NetworkingSettings.objects.create(owner=get_user_model().objects.create_user("race"))
        barrier = Barrier(3)

        def enqueue(automatic):
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                return queue(config.pk, MONDAY, automatic=automatic, provider="fixture").pk
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=3) as pool:
            ids = list(pool.map(enqueue, [True, False, True]))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(DiscoveryRun.objects.filter(automatic=True).count(), 1)
