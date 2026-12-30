from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from gtm.crm.models import Prospect
from gtm.models import Enrollment, OfferAssignment

from .fixtures import evidence
from .jobs import attempt_search, benchmark, claim, drain, reserve
from .models import Candidate, SearchAllowance, SearchRun
from .providers import SourceUnavailable, candidates
from .qualification import evaluate
from .services import update_evidence


class QualificationTests(TestCase):
    def setUp(self):
        self.at = timezone.now()
        self.today = timezone.localdate(self.at)
        self.facts, self.reports = evidence(self.today)
        self.candidate = Candidate.objects.create(key="fixture", name="Rescue test")

    def result(self, facts=None, reports=None, at=None):
        return update_evidence(self.candidate.pk, self.facts if facts is None else facts,
                               self.reports if reports is None else reports, at or self.at)

    def test_unknown_headcount_qualifies_with_supported_small_founder_led_company(self):
        self.assertEqual(self.result().status, "recurring")
        self.assertEqual(self.result().status, "recurring")
        self.assertEqual(self.candidate.decisions.count(), 1)
        self.assertEqual(Prospect.objects.filter(from_company_intake=True).count(), 1)
        self.assertFalse(Enrollment.objects.exists())
        self.assertEqual(OfferAssignment.objects.get().offer,"rescue")
        self.facts["publisher"]["small_founder_led"] = ""
        self.assertEqual(self.result().status, "needs_evidence")
        self.facts["publisher"]["employees"] = 50
        self.assertEqual(self.result().status, "recurring")
        self.facts["publisher"]["employees"] = 51
        self.assertEqual(self.result().status, "rejected")
        self.facts["publisher"].update(employees=10, independent=False)
        self.assertEqual(self.result().status, "rejected")

    def test_recency_reposts_and_claimed_fix(self):
        self.reports[0]["published"] = self.today - timedelta(days=30)
        self.reports[1]["published"] = self.today - timedelta(days=90)
        self.assertEqual(self.result().status, "recurring")
        self.reports[0]["published"] -= timedelta(days=1)
        self.assertEqual(self.result().status, "needs_evidence")
        self.reports[0]["published"] = self.today
        self.reports[1]["published"] -= timedelta(days=1)
        self.assertEqual(self.result().status, "needs_evidence")
        self.reports[1]["published"] = self.today - timedelta(days=90)
        self.reports[1]["author"] = self.reports[0]["author"]
        self.assertEqual(self.result().status, "needs_evidence")
        self.reports[1]["author"] = "independent"
        self.facts["fixes"] = [{"failure": self.reports[0]["failure"], "source": self.reports[0]["url"]}]
        self.assertEqual(self.result().status, "needs_evidence")
        self.facts["fixes"][0]["released"] = self.today.isoformat()
        self.assertEqual(self.result().status, "needs_evidence")
        self.facts["fixes"][0]["released"] = (self.today - timedelta(days=1)).isoformat()
        self.assertEqual(self.result().status, "recurring")

    @override_settings(RESCUE_HISTORY_SOURCES={"complete-feed"})
    def test_historical_minimum_and_percentage(self):
        reports = [{
            **self.reports[0], "source": "complete-feed", "external_id": str(i), "excerpt": f"Review number {i}",
            "kind": "review", "rating": 2, "technical": i < 49, "published": self.today - timedelta(days=45),
        } for i in range(100)]
        self.facts["coverage"] = {"source": "complete-feed", "automated": True, "complete": True,
                                  "start": (self.today - timedelta(days=200)).isoformat(),
                                  "end": self.today.isoformat()}
        self.assertEqual(self.result(reports=reports[:9]).status, "needs_evidence")
        self.assertEqual(self.result(reports=reports[:10]).status, "historical")
        self.assertEqual(self.result(reports=reports).status, "needs_evidence")
        reports[49]["technical"] = True
        self.assertEqual(self.result(reports=[reports[49]]).status, "historical")
        self.facts["coverage"]["complete"] = False
        self.assertEqual(self.result(reports=[]).status, "needs_evidence")
        with override_settings(RESCUE_HISTORY_SOURCES=frozenset()):
            self.assertEqual(evaluate(self.facts, [], self.today)[1]["historical"]["status"], "disabled")

    def test_evidence_endpoint_and_pricing_only_does_not_qualify(self):
        client = APIClient()
        self.assertEqual(client.get("/api/rescue/").status_code, 403)
        client.force_login(get_user_model().objects.create_user("rescue-operator"))
        self.facts["commercial"] = None
        self.assertEqual(self.result().status, "needs_evidence")
        url = f"/api/rescue/{self.candidate.pk}/"
        response = client.post(url, {"commercial": {"source": "https://rescue-studio.example/pricing",
                                                      "kind": "pricing", "evidence": "Offers paid plans."}}, format="json")
        self.assertEqual(response.status_code, 400)
        response = client.post(url, {"commercial": evidence(self.today)[0]["commercial"]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], "recurring")
        self.assertEqual(len(client.get("/api/rescue/").data["rows"]), 1)
        self.assertEqual(len(client.get(url).data["reports"]), 2)

    def test_fixture_worker_and_benchmark_resume(self):
        drain(self.at)
        self.assertEqual(Candidate.objects.filter(status="recurring").count(), 1)
        drain(self.at)
        self.assertEqual(Prospect.objects.filter(from_company_intake=True).count(), 1)
        runs = benchmark(self.at)
        drain(self.at, benchmarking=True, limit=100)
        for run in runs:
            run.refresh_from_db()
            self.assertEqual((run.cursor, run.status), (50, "complete"))

    @override_settings(RESCUE_LIVE=True, RESCUE_BRAVE_KEY="fixture", RESCUE_TAVILY_KEY="fixture")
    def test_provider_fallback_and_multiple_product_ids(self):
        run = SearchRun.objects.create(key="live", day=self.today, mode="live", requests=[{"query": "sync crashes"}])
        run = claim(self.at)
        results = [{"url": "https://apps.apple.com/gb/app/example/id123?region=gb", "title": "Fixture"},
                   {"url": "https://play.google.com/store/apps/details?id=com.fixture.app", "title": "Fixture"}]
        with patch("gtm.rescue.jobs.search", side_effect=[SourceUnavailable("timeout"), results]) as provider:
            selected, found, error = attempt_search(run, run.requests[0], self.at)
        self.assertEqual(selected, "tavily")
        self.assertEqual(error, "")
        self.assertEqual([entry[0] for entry in found], [["ios:123"], ["android:com.fixture.app"]])
        self.assertEqual(provider.call_count, 2)
        self.assertEqual(run.attempts.count(), 2)
        self.assertEqual(candidates({"url": "https://apps.apple.com/us/app/another/id123"})[0][0], ["ios:123"])


@override_settings(RESCUE_BRAVE_KEY="fixture")
class QuotaTests(TransactionTestCase):
    def test_two_workers_cannot_overrun_the_final_credit(self):
        at = timezone.now()
        day = timezone.localdate(at)
        month = day.strftime("%Y-%m")
        SearchAllowance.objects.create(key=month, used=1999)
        SearchAllowance.objects.create(key=f"{month}:brave", used=999)
        runs = [SearchRun.objects.create(key=str(i), day=day, mode="benchmark", status="running") for i in range(2)]

        def consume(run):
            close_old_connections()
            try:
                return bool(reserve(run, "brave", at))
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as threads:
            self.assertEqual(sorted(threads.map(consume, runs)), [False, True])
        self.assertEqual(SearchAllowance.objects.get(pk=month).used, 2000)
