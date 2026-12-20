from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Event
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from gtm.crm.models import Campaign, Prospect
from gtm.intake import latest_screen, rescreen_existing
from gtm.models import Company, Enrollment, Offer, OfferAssignment, OutboxAction, Suppression, WorkItem

from .models import AccountUsage, Candidate, Exclusion, IntakeRun, SimulatedCompany
from .providers import LISTS, Apollo, CompanyRow, ProviderError, SimulatedApolloIntake, SimulatedTheirStack, TheirStack
from .services import Verification, drain, enqueue, run_day

AT = datetime(2026, 6, 22, 9, tzinfo=timezone.utc)


def fixture(slug, *, offers=(Offer.FIT, Offer.PREBUILT), technology=("salesforce", "monday"), **kwargs):
    return SimulatedCompany.objects.create(**{
        "organization_id": slug, "domain": f"{slug}.example", "name": slug,
        "country": "US", "employees": 350, "sales": 50,
        "apollo_technologies": list(offers),
        "theirstack_technologies": list(technology) if technology is not None else None,
        **kwargs,
    })


def offline(test):
    transport = patch("gtm.saas.providers.build_opener", side_effect=AssertionError("External HTTP is forbidden in tests"))
    transport.start()
    test.addCleanup(transport.stop)


class ProviderContractTests(SimpleTestCase):
    def setUp(self):
        offline(self)
        self.apollo = Apollo("synthetic-key", {Offer.FIT: "sales-cloud-fixture", Offer.PREBUILT: "monday-fixture"})

    def test_company_search_request_and_both_result_buckets(self):
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = b'''
          {"organizations":[{"id":"org-one","name":"One","primary_domain":"one.example"}],
           "accounts":[{"id":"account-two","organization_id":"org-two","name":"Two","domain":"two.example"}],
           "pagination":{"total_pages":2}}
        '''
        with patch("gtm.saas.providers.build_opener", return_value=opener):
            rows, more = self.apollo.search(Offer.FIT, ["exclude.example"], 1)
            self.apollo.search(Offer.PREBUILT, ["exclude.example"], 2)
        calls = [args.args[0] for args in opener.open.call_args_list]
        self.assertEqual([call.get_method() for call in calls], ["POST", "POST"])
        self.assertEqual([urlsplit(call.full_url).path for call in calls], ["/api/v1/mixed_companies/search"] * 2)
        fit, prebuilt = [parse_qs(urlsplit(call.full_url).query) for call in calls]
        department = "organization_department_or_subdepartment_counts[master_sales]"
        self.assertEqual(fit[department + "[min]"], ["50"])
        self.assertEqual(fit[department + "[max]"], ["500"])
        self.assertFalse(any("department" in key for key in prebuilt))
        self.assertEqual(fit["organization_num_employees_ranges[]"], ["51,500"])
        self.assertEqual(prebuilt["organization_num_employees_ranges[]"], ["300,1000"])
        self.assertEqual(fit["currently_using_any_of_technology_uids[]"], ["sales-cloud-fixture"])
        self.assertEqual(prebuilt["currently_using_any_of_technology_uids[]"], ["monday-fixture"])
        self.assertEqual(prebuilt["page"], ["2"])
        for query in [fit, prebuilt]:
            self.assertCountEqual(query["organization_locations[]"],
                                  ["United States", "United Kingdom", "Canada", "Australia"])
            self.assertEqual(query["not_organization_websites_list[]"], ["exclude.example"])
        self.assertTrue(more)
        self.assertEqual([(row.organization_id, row.account_id) for row in rows],
                         [("org-one", ""), ("org-two", "account-two")])

    def test_list_reads_include_people_employers_and_fail_on_partial_membership(self):
        with patch.object(self.apollo, "call", side_effect=[
            [{"_id": "people", "name": "Team", "modality": "contacts"},
             {"id": "companies", "name": "Accounts", "modality": "accounts"}],
            {"contacts": [{"organization": {"id": "org", "name": "Employer", "primary_domain": "team.example"}}]},
            {"accounts": [{"id": "account", "domain": "company.example", "name": "Company"}],
             "pagination": {"total_pages": 2}},
            ProviderError("Temporary outage.", 429),
        ]) as call:
            with self.assertRaisesMessage(ProviderError, "Could not read Apollo list Accounts"):
                read = iter(self.apollo.all_list_members())
                label, employer = next(read)
                self.assertEqual((label, employer.domain, employer.organization_id), ("Team", "team.example", "org"))
                self.assertEqual(next(read)[1].account_id, "account")
                next(read)
        self.assertEqual(call.call_args_list[1].kwargs["body"]["contact_label_ids"], ["people"])
        self.assertEqual(call.call_args_list[3].kwargs["body"]["page"], 2)

    def test_theirstack_filters_by_exact_domain_and_slug_without_confidence(self):
        adapter = TheirStack(("one", "two", "three", "four"), (9, 9, 9, 9))
        with patch("gtm.saas.providers.request", return_value={"data": [
            {"technology": {"slug": "salesforce", "name": "Salesforce"}, "confidence": "low"},
        ]}) as transport:
            match = adapter.lookup(2, "company.example", "salesforce")
        self.assertEqual(match["confidence"], "low")
        self.assertEqual(transport.call_args.args[2], {"Authorization": "Bearer two"})
        self.assertEqual(transport.call_args.kwargs["body"],
                         {"company_domain": "company.example", "keyword_slug_or": ["salesforce"], "limit": 1})


@override_settings(SAAS_MODE="simulation", SAAS_SCHEDULE=False)
class IntakeTests(TestCase):
    def setUp(self):
        offline(self)
        self.apollo = SimulatedApolloIntake()
        self.theirstack = SimulatedTheirStack()

    def run_intake(self, *, manually=True):
        if manually:
            enqueue(AT, manual=True)
        drain(AT, adapters=(self.apollo, self.theirstack), clock=lambda: AT)
        return IntakeRun.objects.get(day=run_day(AT))

    def test_search_applies_departments_and_all_employee_boundaries(self):
        cases = [(50, 50), (51, 49), (51, 50), (299, 50), (300, 50), (500, 50), (501, 50), (1000, 50), (1001, 50)]
        for i, (size, sales) in enumerate(cases):
            fixture(f"case-{i}", employees=size, sales=sales)
        fixture("other-market", country="NL")
        for offer, expected in ((Offer.FIT, [2, 3, 4, 5]), (Offer.PREBUILT, [4, 5, 6, 7])):
            rows, _ = self.apollo.search(offer, ["case-5.example"], 1)
            self.assertEqual({r.name for r in rows}, {f"case-{i}" for i in expected if i != 5})

    @patch("gtm.saas.providers.PAGE_SIZE", 6)
    def test_manual_end_to_end_across_pages_and_retry_has_no_extra_crm_rows(self):
        fixture("00-on-list", lists=["Unrelated Apollo list"])
        fixture("01-existing-free-fit", offers=(Offer.FIT,))
        fixture("02-existing-prebuilt", offers=(Offer.PREBUILT,))
        fixture("03-suppressed")
        fixture("04-no-company", technology=None)
        fixture("05-no-tech", technology=[])
        Company.objects.create(identity_key="legacy", name="Legacy", domain="01-existing-free-fit.example")
        Prospect.objects.create(unresolved_company_name="Manual", website="https://www.02-existing-prebuilt.example/path")
        Suppression.objects.create(scope="company", key="03-suppressed.example", reason="Opt-out")
        for number in range(23):
            fixture(f"overlap-{number:02}")
        self.client.force_login(get_user_model().objects.create_user(username="operator"))
        with patch("gtm.saas.api.now", return_value=AT):
            response = self.client.post(reverse("api-saas-intake"), {}, content_type="application/json")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["state"], "queued")
        self.assertEqual(OfferAssignment.objects.count(), 0)
        with patch.object(self.theirstack, "lookup", wraps=self.theirstack.lookup) as checks:
            run = self.run_intake(manually=False)
        self.assertEqual(run.state, IntakeRun.State.COMPLETE)
        self.assertEqual(run.candidates.filter(status="qualified").count(), 20)
        self.assertEqual(Prospect.objects.filter(from_company_intake=True).count(), 20)
        self.assertEqual(OfferAssignment.objects.filter(offer=Offer.FIT).count(), 10)
        self.assertEqual(OfferAssignment.objects.filter(offer=Offer.PREBUILT).count(), 10)
        self.assertTrue(OfferAssignment.objects.filter(company__domain="overlap-00.example", offer=Offer.FIT).exists())
        self.assertTrue(Prospect.objects.filter(company__domain="overlap-19.example", campaign_ref__built_in_offer=Offer.PREBUILT).exists())
        self.assertFalse({call.args[1] for call in checks.call_args_list} & {
            f"{slug}.example" for slug in ("00-on-list", "01-existing-free-fit", "02-existing-prebuilt", "03-suppressed")
        })
        self.assertTrue(Exclusion.objects.filter(reason="Existing CRM company").exists())
        self.assertTrue(Exclusion.objects.filter(reason="Existing Calibre company").exists())
        self.assertTrue(Exclusion.objects.filter(reason="Permanently suppressed").exists())
        self.assertTrue(Exclusion.objects.filter(reason="On Apollo list Unrelated Apollo list").exists())
        self.assertEqual(self.client.get(reverse("api-saas-screening")).json()["rows"], [
            {"name": "05-no-tech", "reason": "Technology not found in TheirStack"},
            {"name": "04-no-company", "reason": "Company not found in TheirStack"},
        ])
        self.assertTrue(all(set(row) == {"name", "reason"}
                            for row in self.client.get(reverse("api-saas-exclusions")).json()["rows"]))
        self.assertEqual(run.candidates.filter(synced_at__isnull=True).count(), 0)
        self.assertEqual(SimulatedCompany.objects.filter(lists__contains=[LISTS[Candidate.Status.QUALIFIED]]).count(), 20)
        self.assertFalse(Enrollment.objects.exists() or WorkItem.objects.exists() or OutboxAction.objects.exists())
        rescreen_existing()
        self.assertEqual(latest_screen(Company.objects.get(domain="overlap-00.example")).reason, "apollo_saas")
        self.run_intake()
        self.assertEqual(OfferAssignment.objects.count(), 20)

    def test_rejection_and_unresolved_rows_stay_out_of_crm_on_replay(self):
        item = fixture("outside-range", employees=5100)
        row = self.apollo.row(item)
        missing = CompanyRow("Unresolved company")
        with patch.object(self.apollo, "search", return_value=([row, missing], False)):
            run = self.run_intake()
            self.assertEqual(dict(run.candidates.values_list("name", "status")),
                             {"outside-range": Candidate.Status.REJECTED, "Unresolved company": Candidate.Status.REVIEW})
            self.assertFalse(Prospect.objects.exists())
            self.assertFalse(Company.objects.exists())
            self.run_intake()
        self.assertEqual(run.candidates.count(), 2)

    def test_incomplete_search_resumes_without_requalifying_old_companies(self):
        fixture("small-batch")
        self.assertEqual(self.run_intake().state, IntakeRun.State.INCOMPLETE)
        fixture("late-company")
        run = self.run_intake()
        self.assertEqual(run.state, IntakeRun.State.INCOMPLETE)
        self.assertEqual(run.candidates.filter(status="qualified", offer=Offer.FIT).count(), 2)
        self.assertIn("exhausted", run.problems["fit"])

    def test_lost_list_update_response_is_read_back_without_repeating_the_addition(self):
        fixture("sync-candidate")
        update = self.apollo.change_memberships

        def accepted_but_lost(*args, **kwargs):
            update(*args, **kwargs)
            raise ProviderError("Connection lost after write.")

        with patch.object(self.apollo, "change_memberships", side_effect=accepted_but_lost):
            run = self.run_intake()
        self.assertIsNone(run.candidates.get().synced_at)
        with patch.object(self.apollo, "change_memberships", side_effect=AssertionError("Duplicate Apollo write")):
            self.run_intake(manually=False)
        self.assertIsNotNone(run.candidates.get().synced_at)

    def test_status_list_move_adds_and_verifies_before_removing_previous_status(self):
        puppet = fixture("state-change")
        with patch.object(self.apollo, "change_memberships", side_effect=ProviderError("Unavailable")):
            run = self.run_intake()
        puppet.refresh_from_db()
        puppet.lists = [LISTS[Candidate.Status.REVIEW], "Unrelated"]
        puppet.save()
        with patch.object(self.apollo, "change_memberships", wraps=self.apollo.change_memberships) as writes:
            self.run_intake(manually=False)
        self.assertEqual([call.kwargs["add"] for call in writes.call_args_list], [True, False])
        puppet.refresh_from_db()
        self.assertEqual(set(puppet.lists), {LISTS[Candidate.Status.QUALIFIED], "Unrelated"})
        self.assertIsNotNone(run.candidates.get().synced_at)

    def test_list_read_failure_stops_both_searches(self):
        with patch.object(self.apollo, "all_list_members", side_effect=ProviderError("List unavailable.", 403)):
            with patch.object(self.apollo, "search", side_effect=AssertionError("Search started without exclusions")):
                run = self.run_intake()
        self.assertEqual(run.problems, {"fit": "List unavailable.", "prebuilt": "List unavailable."})

    def test_theirstack_fails_over_on_rate_limit_and_quota_and_stays_on_active_account(self):
        run = enqueue(AT, manual=True)
        provider = Mock(credits=(3, 3, 3, 3))
        provider.lookup.side_effect = [
            ProviderError("Rate limited", 429, timedelta(minutes=1)), ProviderError("No credits", 402),
            {"slug": "salesforce"}, None, None,
        ]
        verification = Verification(run, provider, lambda: AT)
        self.assertEqual(verification.lookup("alpha.example", "salesforce")["slug"], "salesforce")
        self.assertIsNone(verification.lookup("beta.example", "salesforce"))
        self.assertEqual([(call.args[0], call.args[1]) for call in provider.lookup.call_args_list],
                         [(1, "alpha.example"), (2, "alpha.example"), (3, "alpha.example"), (4, "beta.example")])
        run.refresh_from_db()
        self.assertEqual(run.theirstack_slot, 4)
        Verification(run, provider, lambda: AT).lookup("gamma.example", "salesforce")
        self.assertEqual(provider.lookup.call_args.args[0], 4)
        self.assertEqual(AccountUsage.objects.get(slot=3).credits, 3)
        self.assertEqual(AccountUsage.objects.get(slot=4).credits, 0)

    def test_theirstack_resumes_after_all_four_cooldowns(self):
        run = enqueue(AT, manual=True)
        provider = Mock(credits=(9,) * 4)
        provider.lookup.side_effect = [ProviderError("Rate limited", 429, timedelta(seconds=slot))
                                       for slot in range(1, 5)]
        with self.assertRaises(ProviderError) as failed:
            Verification(run, provider, lambda: AT).lookup("one.example", "salesforce")
        self.assertEqual(failed.exception.retry, timedelta(seconds=1))
        provider.lookup.side_effect = None
        provider.lookup.return_value = {"slug": "salesforce"}
        self.assertEqual(Verification(run, provider, lambda: AT + timedelta(seconds=1)).lookup(
            "one.example", "salesforce"), {"slug": "salesforce"})
        self.assertEqual(provider.lookup.call_args.args[0], 1)

    @override_settings(SAAS_SCHEDULE=True)
    def test_schedule_starts_at_fixed_cet_on_weekdays_and_manual_can_start_early(self):
        self.assertIsNone(enqueue(AT - timedelta(seconds=1)))
        self.assertIsNone(enqueue(AT + timedelta(days=5)))
        scheduled = enqueue(AT)
        self.assertEqual(scheduled.pk, enqueue(AT, manual=True).pk)
        self.assertIsNotNone(enqueue(AT + timedelta(days=1) - timedelta(hours=4), manual=True))
        with patch.object(self.apollo, "search", wraps=self.apollo.search) as search:
            drain(AT, adapters=(self.apollo, self.theirstack), clock=lambda: AT)
        self.assertEqual([call.args[0] for call in search.call_args_list], [Offer.FIT, Offer.PREBUILT])

    def test_authenticated_post_required_and_get_does_not_enqueue(self):
        self.assertEqual(self.client.post(reverse("api-saas-intake")).status_code, 403)
        self.client.force_login(get_user_model().objects.create_user(username="reader"))
        self.assertEqual(self.client.get(reverse("api-saas-intake")).status_code, 200)
        self.assertFalse(IntakeRun.objects.exists())


@override_settings(SAAS_MODE="simulation", SAAS_SCHEDULE=True)
class IntakeConcurrencyTests(TransactionTestCase):
    def setUp(self):
        for offer in (Offer.FIT, Offer.PREBUILT):
            Campaign.objects.get_or_create(built_in_offer=offer, defaults={"name": offer.label})

    def test_manual_and_scheduled_calls_share_one_worker(self):
        offline(self)
        fixture("one-company")
        apollo, tech = SimulatedApolloIntake(), SimulatedTheirStack()
        entered, release = Event(), Event()
        search = apollo.search

        def paused_search(*args):
            entered.set()
            if not release.wait(8):
                raise AssertionError("Test failed to release the first worker.")
            return search(*args)

        def process():
            close_old_connections()
            try:
                drain(AT, adapters=(apollo, tech), clock=lambda: AT)
            finally:
                connection.close()

        with patch.object(apollo, "search", side_effect=paused_search), ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(process)
            try:
                self.assertTrue(entered.wait(8))
                self.assertEqual(enqueue(AT, manual=True).pk, IntakeRun.objects.get().pk)
                pool.submit(process).result(timeout=8)
            finally:
                release.set()
            first.result(timeout=8)
        self.assertEqual(IntakeRun.objects.count(), 1)
        self.assertEqual(OfferAssignment.objects.count(), 1)
        self.assertEqual(Prospect.objects.count(), 1)

    def test_restart_after_commit_before_page_checkpoint_does_not_repeat_lookup(self):
        offline(self)
        fixture("committed")
        apollo, tech = SimulatedApolloIntake(), SimulatedTheirStack()
        from .services import record_decision

        def commit_and_crash(*args, **kwargs):
            record_decision(*args, **kwargs)
            raise RuntimeError("Worker stopped after commit.")

        with patch("gtm.saas.services.record_decision", side_effect=commit_and_crash):
            with self.assertRaisesMessage(RuntimeError, "Worker stopped after commit"):
                drain(AT, adapters=(apollo, tech), clock=lambda: AT)
        with patch.object(tech, "lookup", side_effect=AssertionError("Lookup repeated after commit")):
            drain(AT, adapters=(apollo, tech), clock=lambda: AT)
        self.assertEqual(OfferAssignment.objects.count(), 1)
        self.assertEqual(Prospect.objects.count(), 1)
        self.assertEqual(Candidate.objects.count(), 1)
