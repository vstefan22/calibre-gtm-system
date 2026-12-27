from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.test import TestCase, SimpleTestCase, override_settings
from django.contrib.auth import get_user_model
from django.utils.timezone import now
from gtm.crm.models import Campaign, Prospect
from gtm.models import Offer
from .providers import SimulatedApolloIntake, SimulatedTheirStack
from .models import Candidate, OwnershipCheck, ApolloCompany, TechnologyCheck
from .ownership import services, worker
from .ownership.decisions import classify, evaluate
from .ownership.http import retrieve, validate
from .ownership.sources.website import Page, inspect
from .tests import AT, fixture, offline
from .services import enqueue, drain, ReviewConflict, totals

CLAIM = {"name": "Sample Tools", "parent": "North Group", "domain": "sample.example", "parent_domain": "north.example"}


class PolicyTests(SimpleTestCase):
    def test_direction_and_context(self):
        for line, expected in [
            ("Sample Tools is a wholly owned subsidiary of North Group", "control"),
            ("Sample Tools is a division of North Group", "control"),
            ("North Group completed its acquisition of Sample Tools", "acquisition"),
            ("North Group intends to acquire Sample Tools", "historical_or_conditional"),
            ("Sample Tools was a subsidiary of North Group", "historical_or_conditional"),
            ("Sample Tools is not a subsidiary of North Group", "historical_or_conditional"),
            ("Sample Tools acquired North Group", "reversed"),
            ("Sample Tools and North Group formed a joint venture", "joint_venture"),
            ("North Group is a private equity firm", "financial_sponsor"),
            ("Sample Tools powered by North Group", ""),
            ("Other Sample is a division of North Group", ""),
        ]:
            with self.subTest(line=line):
                self.assertEqual(classify(line, CLAIM, "company"), expected)

    def test_evidence_combinations(self):
        facts = []

        def emit(source, url, kind, text):
            facts.append({"source": source, "kind": kind})

        for source, html in [
            ("company", "<title>Sample Tools</title><p>Sample Tools is a division of North Group.</p>"),
            ("parent", "<title>North Group</title><p>North Group is a software provider.</p>"),
        ]:
            page = Page()
            page.feed(html)
            inspect(page, CLAIM, source, "https://example.com", emit)
        self.assertEqual(evaluate(CLAIM, facts)[0], "confirmed_owned")
        for kind in ("financial_sponsor", "joint_venture", "conflict", "historical_or_conditional", "ambiguous"):
            self.assertEqual(evaluate(CLAIM, facts + [dict(kind=kind, source="company")])[0], "needs_review")
        self.assertEqual(evaluate(CLAIM, [dict(kind="acquisition", source="company")])[0], "needs_review")
        self.assertEqual(evaluate(CLAIM, [dict(kind="reversed", source="company")])[0], "ready_for_release")

    def test_group_declaration_requires_distinct_support_and_operating_parent(self):
        declaration = classify("About Sample Tools, a North Group company", CLAIM, "company")
        self.assertEqual(declaration, "company_declaration")
        facts = [
            dict(source="company", kind="company_identity"),
            dict(source="parent", kind="parent_identity"),
            dict(source="company", kind=declaration, url="https://sample.example/about", excerpt="About"),
            dict(source="company", kind="group_statement", url="https://sample.example/about", excerpt="Group"),
            dict(source="parent", kind="operating_parent"),
        ]
        self.assertEqual(evaluate(CLAIM, facts)[0], "needs_review")
        facts[3]["url"] = "https://sample.example/privacy"
        self.assertEqual(evaluate(CLAIM, facts[:-1])[0], "needs_review")
        self.assertEqual(evaluate(CLAIM, facts)[0], "confirmed_owned")
        for kind in ("financial_sponsor", "joint_venture"):
            self.assertEqual(evaluate(CLAIM, facts + [dict(source="company", kind=kind)])[0], "needs_review")

    def test_private_addresses_and_redirects(self):
        for url in (
            "https://north.example@127.0.0.1/",
            "http://north.example",
            "https://other.example",
            "https://north.example:8000",
        ):
            with self.assertRaises(ValueError):
                validate(url, {"north.example"})
        with (
            patch("socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("127.0.0.1", 443))]),
            patch("socket.create_connection") as conn,
        ):
            with self.assertRaises(ValueError):
                retrieve("https://north.example/", {"north.example"}, 3, {})
            conn.assert_not_called()


@override_settings(SAAS_OWNERSHIP_MODE="enforced")
class OwnershipFlowTests(TestCase):
    def setUp(self):
        offline(self)
        self.apollo = SimulatedApolloIntake()
        self.tech = SimulatedTheirStack()
        self.user = get_user_model().objects.create_user(username="review")
        self.client.force_login(self.user)
        for offer in (Offer.FIT, Offer.PREBUILT):
            Campaign.objects.get_or_create(built_in_offer=offer, defaults={"name": offer.label})
        self.child = fixture("child", offers=(Offer.FIT,))
        self.row = self.apollo.row(self.child)
        self.row.payload["owned_by_organization"] = {
            "name": "Parent",
            "id": "123",
            "website_url": "https://parent.example",
        }
        self.run_record = enqueue(AT, manual=True)

    def screen(self, extra=None):
        with patch.object(
            self.apollo, "search", side_effect=[([self.row] + (extra or []), True), ([], False), ([], False)]
        ) as search:
            drain(AT, adapters=(self.apollo, self.tech), clock=lambda: AT)
        self.run_record.refresh_from_db()
        return search

    def finish(self, state="needs_review"):
        j = worker.claim("enforced")
        worker.finish(j, (state, "unverified", "Evidence under test"), 0)
        j.refresh_from_db()
        return j

    def test_only_pending_stops_and_release_does_not_spend(self):
        self.screen().assert_called_once()
        self.assertTrue(self.run_record.problems["screening_stopped"])
        self.assertFalse(TechnologyCheck.objects.exists())
        job = self.finish("ready_for_release")
        self.assertEqual(job.candidate.status, "review")
        self.assertFalse(Prospect.objects.exists())
        path = f"/api/saas-intake/ownership/{job.pk}/"
        self.assertEqual(self.client.get(path).json()["state"], "ready_for_release")
        data = dict(key=str(uuid4()), action="release", version=job.version, note="Reviewed filings for company")
        for _ in range(2):
            self.assertEqual(self.client.post(path + "review/", data, content_type="application/json").status_code, 200)
        self.assertEqual(job.reviews.count(), 1)
        self.assertFalse(TechnologyCheck.objects.exists())
        self.assertEqual(
            self.client.post(
                path + "review/", dict(data, key=str(uuid4())), content_type="application/json"
            ).status_code,
            409,
        )
        enqueue(AT, manual=True)
        with patch.object(self.apollo, "search", return_value=([], False)):
            drain(AT, adapters=(self.apollo, self.tech), clock=lambda: AT)
        self.assertEqual(TechnologyCheck.objects.count(), 1)
        self.assertEqual(totals(self.run_record)["fit"], 1)
        self.assertEqual(Prospect.objects.count(), 1)
        self.assertEqual(Candidate.objects.get().status, "qualified")

    def test_independent_inventory_passes_and_owned_rejected(self):
        clean = self.apollo.row(fixture("clean", offers=(Offer.FIT,)))
        self.screen([clean]).assert_called_once()
        self.assertEqual(TechnologyCheck.objects.get().domain, "clean.example")
        job = self.finish("confirmed_owned")
        self.assertEqual(job.candidate.status, "rejected")
        self.assertEqual(ApolloCompany.objects.get(decision=job.candidate).state, "excluded")
        self.assertEqual(Prospect.objects.count(), 1)

    def test_duplicate_and_stale_lease(self):
        self.screen([self.row])
        job = worker.claim("enforced")
        self.assertEqual(job.observations.count(), 2)
        self.assertIsNone(worker.claim("enforced"))
        OwnershipCheck.objects.filter(pk=job.pk).update(due=now() - timedelta(seconds=1))
        current = self.finish()
        worker.finish(job, ("confirmed_owned", "operating_control", "Old result"), 0)
        current.refresh_from_db()
        self.assertEqual(current.state, "needs_review")
        services.review(
            current.pk, self.user, key=uuid4(), version=current.version, action="disqualify", note="Verified subsidiary"
        )
        self.assertEqual(Candidate.objects.get().status, "rejected")
        self.assertEqual(ApolloCompany.objects.filter(state="excluded").count(), 2)

    def test_correction_and_recheck_preserve_history(self):
        self.screen()
        job = self.finish()
        services.review(
            job.pk,
            self.user,
            key=uuid4(),
            version=job.version,
            action="correct_parent",
            note="New ownership record",
            parent="Replacement",
            domain="replacement.example",
        )
        job.refresh_from_db()
        self.assertEqual(job.claim["parent"], "Replacement")
        self.assertEqual(job.reviews.get().previous["claim"]["parent"], "Parent")
        self.assertEqual(job.state, "queued")
        self.assertFalse(TechnologyCheck.objects.exists())

    @override_settings(SAAS_OWNERSHIP_MODE="comparison")
    def test_historical_readonly(self):
        self.screen()
        job = worker.claim("comparison")
        before = list(Candidate.objects.values())
        worker.finish(job, ("ready_for_release", "disputed", "Conflicting evidence"), 0)
        self.assertEqual(before, list(Candidate.objects.values()))
        self.assertEqual(self.client.get("/api/saas-intake/ownership/").json()["counts"], {"ready_for_release": 1})
        with self.assertRaises(ReviewConflict):
            services.review(
                job.pk, self.user, key=uuid4(), version=job.version, action="release", note="This must fail"
            )
        self.assertFalse(TechnologyCheck.objects.exists())

    def test_suppression_after_research_is_not_overridden(self):
        from gtm.models import Suppression

        self.screen()
        job = self.finish()
        Suppression.objects.create(scope="company", key=self.row.domain, channel="all", reason="Permanent")
        with self.assertRaises(ReviewConflict):
            services.review(
                job.pk,
                self.user,
                key=uuid4(),
                version=job.version,
                action="release",
                note="Cannot override suppression",
            )
        self.assertFalse(job.reviews.exists())

    def test_retry_does_not_run_early_and_never_dispatches_technology(self):
        self.screen()
        j = worker.claim("enforced")
        worker.finish(j, ("needs_review", "unverified", "Timeout"), 300)
        self.assertIsNone(worker.claim("enforced"))
        self.assertFalse(Candidate.objects.exists())
        self.assertFalse(TechnologyCheck.objects.exists())
        self.assertTrue(self.run_record.problems["screening_stopped"])

    def test_cached_page_and_robots(self):
        from .ownership.http import Reader

        self.screen()
        j = worker.claim("enforced")
        with (
            patch(
                "gtm.saas.ownership.http.retrieve",
                side_effect=[
                    (301, {"Location": "https://www.child.example/robots.txt"}, b""),
                    (200, {}, b"User-agent: *\nDisallow: /private"),
                    (200, {}, b"<title>Example</title>"),
                ],
            ) as fetch,
            patch("gtm.saas.ownership.http.time.sleep"),
        ):
            reader = Reader(j)
            hosts = {"child.example", "www.child.example"}
            self.assertIsNone(reader.get("company", "https://child.example/private", hosts, website=True))
            for _ in range(2):
                self.assertEqual(
                    reader.get("company", "https://child.example/", hosts, website=True)[1], "<title>Example</title>"
                )
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(j.requests.filter(cached=True).count(), 1)

    def test_scope_isolation(self):
        self.screen()
        j = self.finish()
        with override_settings(SAAS_MODE="live", SAAS_APOLLO_TENANT="other"):
            url = f"/api/saas-intake/ownership/{j.pk}/"
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertFalse(self.client.get("/api/saas-intake/ownership/").json()["rows"])

    def test_review_sync_and_reclassification_preserve_quota(self):
        from .sync import synchronize
        from .providers import LISTS

        self.screen()
        j = self.finish()
        synchronize(self.run_record, self.apollo, AT)
        self.child.refresh_from_db()
        self.assertEqual(self.child.lists, [LISTS["review"]])
        services.review(j.pk, self.user, key=uuid4(), version=j.version, action="release", note="Verified independent")
        run = enqueue(AT, manual=True)
        run.targets = {"fit": 1, "prebuilt": 0}
        run.save(update_fields=["targets"])
        with patch.object(self.apollo, "search", side_effect=AssertionError("Extra search")):
            drain(AT, adapters=(self.apollo, self.tech), clock=lambda: AT)
        self.child.refresh_from_db()
        self.assertEqual(self.child.lists, [LISTS["qualified"]])
        self.assertEqual(Candidate.objects.get().sync_state, "confirmed")
        self.assertEqual(ApolloCompany.objects.get().state, "screened")

    def test_scope_mode_disabled_can_read_but_never_edit_historical_report(self):
        with override_settings(SAAS_OWNERSHIP_MODE="comparison"):
            self.screen()
            j = worker.claim("comparison")
            worker.finish(j, ("needs_review", "unverified", "Historical"), 0)
        with override_settings(SAAS_OWNERSHIP_MODE="disabled"):
            self.assertEqual(self.client.get("/api/saas-intake/ownership/").json()["rows"][0]["mode"], "comparison")
            self.assertEqual(
                self.client.post(
                    f"/api/saas-intake/ownership/{j.pk}/review/",
                    dict(action="release", version=j.version, note="cannot change", key=str(uuid4())),
                    content_type="application/json",
                ).status_code,
                409,
            )
