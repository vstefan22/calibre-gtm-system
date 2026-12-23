import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from importlib import import_module
from os import environ
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connection
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.urls import reverse

from calibre.local_env import load_saas_environment
from gtm.crm.models import Campaign, Prospect
from gtm.intake import latest_screen, rescreen_existing
from gtm.models import Company, Enrollment, Offer, OfferAssignment, OutboxAction, Suppression, WorkItem

from .models import (
    AccountUsage,
    ApolloCompany,
    Candidate,
    Exclusion,
    IntakeRun,
    OfferRoute,
    SimulatedCompany,
    TechnologyCheck,
)
from .providers import (
    DUAL_CHECK,
    LISTS,
    Apollo,
    CompanyRow,
    ProviderError,
    SimulatedApolloIntake,
    SimulatedTheirStack,
    TheirStack,
    providers,
)
from .services import RequestObserver, ReviewConflict, Verification, cancel, decide_route, drain, enqueue, run_day

AT = datetime(2026, 6, 22, 9, tzinfo=timezone.utc)


class LocalEnvironmentTests(SimpleTestCase):
    def test_web_and_intake_worker_load_the_same_settings_and_keep_shell_overrides(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / ".env"
            path.write_text(
                "export CALIBRE_SAAS_MODE=live\nCALIBRE_SAAS_THEIRSTACK_KEY_3='placeholder'\nOTHER=ignored\n"
            )
            for args in (["runserver"], ["runworker", "--saas", "--loop"]):
                with patch.dict("os.environ", {"CALIBRE_SAAS_MODE": "simulation"}, clear=True):
                    load_saas_environment(args, path)
                    self.assertEqual(
                        dict(environ),
                        {
                            "CALIBRE_SAAS_MODE": "simulation",
                            "CALIBRE_SAAS_THEIRSTACK_KEY_3": "placeholder",
                        },
                    )
            for args in (["test"], ["migrate"], ["runworker", "--rescue"]):
                with patch.dict("os.environ", {}, clear=True):
                    load_saas_environment(args, path)
                    self.assertNotIn("CALIBRE_SAAS_MODE", environ)


def fixture(slug, *, offers=(Offer.FIT, Offer.PREBUILT), technology=("salesforce", "monday"), **kwargs):
    return SimulatedCompany.objects.create(
        **{
            "organization_id": slug,
            "domain": f"{slug}.example",
            "name": slug,
            "country": "US",
            "employees": 350,
            "sales": 50,
            "apollo_technologies": list(offers),
            "theirstack_technologies": list(technology) if technology is not None else None,
            **kwargs,
        }
    )


def offline(test):
    transport = patch(
        "gtm.saas.providers.build_opener", side_effect=AssertionError("External HTTP is forbidden in tests")
    )
    transport.start()
    test.addCleanup(transport.stop)


class ProviderContractTests(SimpleTestCase):
    def setUp(self):
        offline(self)
        self.apollo = Apollo("synthetic-key", {Offer.FIT: "sales-cloud-fixture", Offer.PREBUILT: "monday.com"})

    def test_company_list_updates_send_required_accounts_modality(self):
        with patch.object(self.apollo, "call") as transport:
            self.apollo.change_memberships("saved-account", {"Calibre · Qualified"}, add=True)
            self.apollo.change_memberships("saved-account", {"Calibre · Needs more info"}, add=False)
        self.assertEqual(
            [call.args for call in transport.call_args_list],
            [
                ("POST", "/labels/add_entity_ids_to_label_names"),
                ("POST", "/labels/remove_entity_ids_from_label_names"),
            ],
        )
        self.assertEqual(
            [call.kwargs["body"] for call in transport.call_args_list],
            [
                {"entity_ids": ["saved-account"], "label_names": ["Calibre · Qualified"], "modality": "accounts"},
                {"entity_ids": ["saved-account"], "label_names": ["Calibre · Needs more info"], "modality": "accounts"},
            ],
        )

    def test_http_error_shows_operation_without_query_values(self):
        opener = Mock()
        opener.open.side_effect = HTTPError(
            "https://api.apollo.io/api/v1/accounts/search?secret=hidden",
            422,
            "Invalid request",
            {},
            None,
        )
        with patch("gtm.saas.providers.build_opener", return_value=opener):
            with self.assertRaises(ProviderError) as failure:
                self.apollo.call("POST", "/accounts/search", query={"secret": "hidden"})
        self.assertEqual(failure.exception.status, 422)
        self.assertEqual(str(failure.exception), "Apollo POST /api/v1/accounts/search returned HTTP 422.")

    def test_company_search_request_and_both_result_buckets(self):
        opener = MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = b"""
          {"organizations":[{"id":"org-one","name":"One","primary_domain":"one.example"}],
           "accounts":[{"id":"account-two","organization_id":"org-two","name":"Two","domain":"two.example"}],
           "pagination":{"total_pages":2}}
        """
        with patch("gtm.saas.providers.build_opener", return_value=opener):
            rows, more = self.apollo.search(Offer.FIT, ["partners", "outbound"], 1)
            self.apollo.search(Offer.PREBUILT, ["partners", "outbound"], 2)
        calls = [args.args[0] for args in opener.open.call_args_list]
        self.assertEqual([call.get_method() for call in calls], ["POST", "POST"])
        self.assertEqual([urlsplit(call.full_url).path for call in calls], ["/api/v1/mixed_companies/search"] * 2)
        fit = parse_qs(urlsplit(calls[0].full_url).query)
        self.assertEqual(urlsplit(calls[1].full_url).query, "")
        prebuilt = json.loads(calls[1].data)
        department = "organization_department_or_subdepartment_counts[master_sales]"
        self.assertEqual(fit[department + "[min]"], ["50"])
        self.assertEqual(fit[department + "[max]"], ["500"])
        self.assertFalse(any("department" in key for key in prebuilt))
        self.assertEqual(fit["organization_num_employees_ranges[]"], ["51,500"])
        self.assertEqual(prebuilt["organization_num_employees_ranges"], ["300,1000"])
        self.assertEqual(fit["currently_using_any_of_technology_uids[]"], ["sales-cloud-fixture"])
        self.assertEqual(prebuilt["currently_using_any_of_technology_uids"], ["monday.com"])
        self.assertEqual(prebuilt["page"], 2)
        self.assertEqual(prebuilt["per_page"], 100)
        self.assertEqual(prebuilt["not_account_label_ids"], ["outbound", "partners"])
        self.assertEqual(prebuilt["organization_locations"], ["United States", "Australia", "UK", "Canada"])
        self.assertIn("account.estimated_num_employees", prebuilt["fields"])
        self.assertIn("account.country", prebuilt["fields"])
        self.assertCountEqual(fit["organization_locations[]"], ["United States", "United Kingdom", "Canada", "Australia"])
        for query in [fit, prebuilt]:
            self.assertNotIn("not_organization_websites_list[]", query)
            self.assertNotIn("not_account_label_ids[]", query)
        self.assertEqual(json.loads(calls[0].data), {"not_account_label_ids": ["outbound", "partners"]})
        self.assertTrue(more)
        self.assertEqual(
            [(row.organization_id, row.account_id) for row in rows], [("org-one", ""), ("org-two", "account-two")]
        )

    def test_managed_list_readback_fails_on_partial_membership(self):
        with patch.object(
            self.apollo,
            "call",
            side_effect=[
                {"accounts": [{"id": "a", "label_ids": ["q"]}], "pagination": {"total_pages": 2}},
                ProviderError("Temporary outage.", 429),
            ],
        ) as call:
            with self.assertRaisesMessage(ProviderError, "Temporary outage"):
                self.apollo.read_memberships(["a", "b", "c", "d"], {"Qualified": "q"})
        self.assertEqual(
            call.call_args_list[1].kwargs["body"], {"account_label_ids": ["q"], "page": 2, "per_page": 100}
        )

    def test_observed_company_search_dispatches_with_both_filters(self):
        self.apollo.observe = Mock()
        with patch("gtm.saas.providers.request", return_value={"organizations": []}) as transport:
            self.assertEqual(self.apollo.search(Offer.FIT, ["qualified"], 1), ([], False))
        self.apollo.observe.assert_called_once()
        self.assertEqual(transport.call_args.kwargs["body"], {"not_account_label_ids": ["qualified"]})
        self.assertEqual(
            transport.call_args.kwargs["query"]["organization_department_or_subdepartment_counts[master_sales][min]"],
            50,
        )

    def test_bulk_accounts_match_by_identity_and_reject_wrong_domain(self):
        candidates = [
            Candidate(name=key, domain=key + ".example", organization_id=key) for key in ("one", "two", "three")
        ]
        with patch.object(
            self.apollo,
            "call",
            return_value={
                "created_accounts": [{"id": "b", "organization_id": "two", "domain": "two.example"}],
                "existing_accounts": [
                    {"id": "a", "organization_id": "one", "domain": "one.example"},
                    {"id": "c", "organization_id": "three", "domain": "other.example"},
                ],
            },
        ) as call:
            self.assertEqual(self.apollo.resolve_accounts(candidates), {candidates[0].pk: "a", candidates[1].pk: "b"})
        self.assertEqual(call.call_count, 1)
        self.assertTrue(call.call_args.kwargs["body"]["run_dedupe"])

    def test_company_list_ids_require_only_the_directory_and_skip_people_lists(self):
        with patch.object(
            self.apollo,
            "call",
            return_value=[
                {"id": "outbound", "name": "Cold Outbound", "modality": "accounts"},
                {"_id": "partners", "name": "Partnership", "modality": "accounts"},
                {"id": "contacts", "name": "People", "modality": "contacts"},
            ],
        ) as call:
            self.assertEqual(self.apollo.company_lists(), {"outbound": "Cold Outbound", "partners": "Partnership"})
        call.assert_called_once_with("GET", "/labels")

    def test_company_search_uses_dotted_monday_uid_even_with_legacy_configuration(self):
        apollo = Apollo("fixture", {Offer.FIT: "Salesforce Sales Cloud", Offer.PREBUILT: "monday_com"})
        self.assertEqual(
            apollo.search_request(Offer.FIT, [], 1)["currently_using_any_of_technology_uids[]"],
            ["salesforce_sales_cloud"],
        )
        self.assertEqual(
            apollo.search_request(Offer.PREBUILT, [], 1)["currently_using_any_of_technology_uids"], ["monday.com"]
        )

    def test_theirstack_batches_domains_and_isolates_ambiguous_provider_rows(self):
        adapter = TheirStack(("one", "two", "three", "four"), (9, 9, 9, 9))
        data = {
            "data": [
                {
                    "domain": "alias.example",
                    "possible_domains": ["company.example"],
                    "technologies_found": [{"slug": "salesforce", "confidence": "low"}],
                },
                {"domain": "no-tech.example", "technologies_found": []},
                {"domain": "unrelated.example", "technologies_found": []},
            ]
        }
        domains = ["company.example", "no-tech.example", "unresolved.example"]
        with patch("gtm.saas.providers.request", return_value=data) as transport:
            results = adapter.lookup_batch(2, domains)
        self.assertEqual(
            {key: value["status"] for key, value in results.items()},
            {"company.example": "found", "no-tech.example": "found", "unresolved.example": "uncertain"},
        )
        self.assertEqual(results["company.example"]["signals"]["salesforce"]["status"], "detected")
        self.assertEqual(results["company.example"]["signals"]["monday"]["status"], "not_detected")
        self.assertEqual(results["no-tech.example"]["signals"]["salesforce"]["status"], "not_detected")
        self.assertEqual(results["unresolved.example"]["signals"]["monday"]["status"], "unknown")
        self.assertEqual(transport.call_args.args[2], {"Authorization": "Bearer two"})
        self.assertEqual(
            transport.call_args.kwargs["body"],
            {
                "company_domain_or": domains,
                "company_technology_slug_or": ["salesforce", "monday"],
                "expand_technology_slugs": ["salesforce", "monday"],
                "limit": 3,
            },
        )

    @override_settings(
        SAAS_MODE="live",
        SAAS_APOLLO_KEY="fixture",
        SAAS_APOLLO_TENANT="fixture",
        SAAS_APOLLO_SALESFORCE_UID="salesforce_sales_cloud",
        SAAS_APOLLO_MONDAY_UID="monday.com",
        SAAS_APOLLO_DAILY_PAGES=5,
        SAAS_THEIRSTACK_KEYS=("", " ", "", "only-key"),
        SAAS_THEIRSTACK_CREDITS=(10, 0, 5, 0),
    )
    def test_live_provider_accepts_one_key_in_any_slot_without_a_budget(self):
        _, adapter = providers()
        self.assertEqual(adapter.credits, {4: None})
        with patch("gtm.saas.providers.request", return_value={"data": []}) as transport:
            self.assertEqual(adapter.lookup_batch(4, ["company.example"])["company.example"]["status"], "no_match")
        self.assertEqual(transport.call_args.args[2], {"Authorization": "Bearer only-key"})

    def test_theirstack_requires_at_least_one_key(self):
        with self.assertRaisesMessage(ProviderError, "Configure at least one TheirStack API key."):
            TheirStack(("", " ", "", ""), (0, 0, 0, 0))


@override_settings(SAAS_MODE="simulation", SAAS_SCHEDULE=False)
class IntakeTests(TestCase):
    def setUp(self):
        offline(self)
        for offer in (Offer.FIT, Offer.PREBUILT):
            Campaign.objects.get_or_create(built_in_offer=offer, defaults={"name": offer.label})
        self.apollo = SimulatedApolloIntake()
        self.theirstack = SimulatedTheirStack()

    def run_intake(self, *, manually=True):
        if manually:
            enqueue(AT, manual=True)
        drain(AT, adapters=(self.apollo, self.theirstack), clock=lambda: AT)
        return IntakeRun.objects.filter(day=run_day(AT)).latest("number")

    def test_ambiguous_apollo_search_requires_receipt_before_another_paid_page(self):
        run = enqueue(AT, manual=True)
        RequestObserver(run)("apollo_search")
        with patch.object(self.apollo, "search", side_effect=AssertionError("Paid page blindly retried")):
            run = self.run_intake(manually=False)
        self.assertIn("Unresolved paid Apollo search", run.problems["fit"])
        self.assertEqual(run.state, "incomplete")

    def test_sync_noop_is_not_confirmation(self):
        fixture("noop", offers=(Offer.FIT,))
        with patch.object(self.apollo, "change_memberships", return_value=None):
            run = self.run_intake()
        candidate = run.candidates.get()
        self.assertEqual(candidate.sync_state, "verification_pending")
        self.assertIsNone(candidate.synced_at)
        later = AT + timedelta(minutes=6)
        with patch.object(self.apollo, "search", side_effect=AssertionError("Unexpected discovery")):
            drain(later, adapters=(self.apollo, self.theirstack), clock=lambda: later)
        candidate.refresh_from_db()
        self.assertEqual(candidate.sync_state, "confirmed")

    def test_history_tracks_missing_members_and_reconciliation(self):
        from uuid import uuid4

        self.client.force_login(get_user_model().objects.create_user(username="batch-reader"))
        fixture("match", offers=(Offer.FIT,))
        fixture("unmatched", offers=(Offer.FIT,), technology=[])
        run = self.run_intake()
        base = "/api/saas-intake/"
        for section in (
            "runs",
            "discovery-batches",
            "verification-batches",
            "sync-batches",
            "provider-requests",
            "credits",
            "companies",
            "synchronization",
        ):
            rows = self.client.get(base + section + "/").json()["rows"]
            self.assertTrue(rows)
            self.assertEqual(self.client.get(f"{base}{section}/{rows[0]['id']}/").status_code, 200)
        event = run.requests.get(kind="theirstack")
        data = self.client.get(f"{base}verification-batches/{event.pk}/").json()
        self.assertEqual([m["state"] for m in data["members"]], ["found", "no_match"])
        missing = data["members"][1]
        history = self.client.get(f"{base}companies/{missing['id']}/timeline/").json()
        self.assertEqual(history["status"], "review")
        self.assertEqual(history["attempts"][0]["request_id"], str(event.pk))
        self.assertEqual(history["synchronization"][0]["outcome"], "confirmed")
        self.assertEqual(event.estimated_credits, 3)
        self.assertEqual(event.reserved, 6)
        c = run.candidates.get(status="review")
        path = f"{base}synchronization/{c.pk}/reconcile/"
        data = {"version": 1, "key": str(uuid4())}
        self.assertEqual(self.client.post(path, data, content_type="application/json").status_code, 202)
        self.assertEqual(self.client.post(path, data, content_type="application/json").status_code, 200)
        self.assertEqual(
            self.client.post(path, {**data, "key": str(uuid4())}, content_type="application/json").status_code, 409
        )
        SimulatedCompany.objects.filter(name="unmatched").update(lists=["Untouched", LISTS["qualified"]])
        with patch.object(self.apollo, "search", side_effect=AssertionError("Reconciliation started discovery")):
            from django.utils.timezone import now

            drain(now(), adapters=(self.apollo, self.theirstack))
        self.assertEqual(set(SimulatedCompany.objects.get(name="unmatched").lists), {"Untouched", LISTS["review"]})

    def test_unmatched_review_preserves_batch_and_prior_decision(self):
        from uuid import uuid4

        self.client.force_login(get_user_model().objects.create_user(username="technology-review"))
        fixture("missing-tech", offers=(Offer.FIT,), technology=[])
        run = self.run_intake()
        c = run.candidates.get()
        path = f"/api/saas-intake/decisions/{c.pk}/review/"
        data = {
            "key": str(uuid4()),
            "version": 1,
            "decision": "qualify",
            "evidence": "Confirmed Salesforce in fixture evidence",
        }
        for _ in range(2):
            self.assertEqual(self.client.post(path, data, content_type="application/json").status_code, 200)
        c.refresh_from_db()
        self.assertEqual(c.evidence["previous_decision"]["status"], "review")
        self.assertEqual(c.status, "qualified")
        self.assertEqual(Prospect.objects.count(), 1)
        self.assertEqual(run.requests.get(kind="theirstack").members.get().outcome, "no_match")

    def test_sales_filter_match_can_qualify_without_exact_sales_count(self):
        fixture("sales-filter-match", offers=(Offer.FIT,))
        row = self.apollo.row
        with patch.object(self.apollo, "row", side_effect=lambda item: replace(row(item), payload={})):
            run = self.run_intake()
        self.assertEqual(run.requests.filter(kind="theirstack").count(), 1)
        self.assertEqual(run.candidates.get().status, Candidate.Status.QUALIFIED)

    def test_sales_count_below_filter_is_held_before_paid_verification(self):
        fixture("sales-filter-contradiction", offers=(Offer.FIT,))
        row = self.apollo.row
        with patch.object(
            self.apollo,
            "row",
            side_effect=lambda item: replace(
                row(item),
                payload={"departmental_head_count": {"sales": 49}},
            ),
        ):
            run = self.run_intake()
        self.assertFalse(run.requests.filter(kind="theirstack").exists())
        self.assertIn("below", ApolloCompany.objects.get(state="held").reason)

    def test_search_applies_departments_and_all_employee_boundaries(self):
        cases = [(50, 50), (51, 49), (51, 50), (299, 50), (300, 50), (500, 50), (501, 50), (1000, 50), (1001, 50)]
        for i, (size, sales) in enumerate(cases):
            fixture(f"case-{i}", employees=size, sales=sales, lists=["Skip"] if i == 5 else [])
        fixture("other-market", country="NL")
        for offer, expected in ((Offer.FIT, [2, 3, 4, 5]), (Offer.PREBUILT, [4, 5, 6, 7])):
            rows, _ = self.apollo.search(offer, ["Skip"], 1)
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
        Prospect.objects.create(
            unresolved_company_name="Manual", website="https://www.02-existing-prebuilt.example/path"
        )
        Suppression.objects.create(scope="company", key="03-suppressed.example", reason="Opt-out")
        for number in range(23):
            fixture(f"overlap-{number:02}")
        self.client.force_login(get_user_model().objects.create_user(username="operator"))
        with patch("gtm.saas.api.now", return_value=AT):
            response = self.client.post(reverse("api-saas-intake"), {}, content_type="application/json")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["state"], "queued")
        self.assertEqual(OfferAssignment.objects.count(), 0)
        with patch.object(self.theirstack, "lookup_batch", wraps=self.theirstack.lookup_batch) as checks:
            run = self.run_intake(manually=False)
        self.assertEqual(run.state, IntakeRun.State.COMPLETE)
        self.assertEqual(run.candidates.filter(status="qualified").count(), 20)
        self.assertEqual(Prospect.objects.filter(from_company_intake=True).count(), 20)
        self.assertEqual(OfferAssignment.objects.filter(offer=Offer.FIT).count(), 10)
        self.assertEqual(OfferAssignment.objects.filter(offer=Offer.PREBUILT).count(), 10)
        self.assertTrue(OfferAssignment.objects.filter(company__domain="overlap-00.example", offer=Offer.FIT).exists())
        self.assertTrue(
            Prospect.objects.filter(
                company__domain="overlap-19.example", campaign_ref__built_in_offer=Offer.PREBUILT
            ).exists()
        )
        self.assertFalse(
            {domain for call in checks.call_args_list for domain in call.args[1]}
            & {
                f"{slug}.example"
                for slug in ("00-on-list", "01-existing-free-fit", "02-existing-prebuilt", "03-suppressed")
            }
        )
        self.assertTrue(Exclusion.objects.filter(reason="Existing CRM company").exists())
        self.assertTrue(Exclusion.objects.filter(reason="Existing Calibre company").exists())
        self.assertTrue(Exclusion.objects.filter(reason="Permanently suppressed").exists())
        self.assertFalse(ApolloCompany.objects.filter(company__domain="00-on-list.example").exists())
        self.assertEqual(
            self.client.get(reverse("api-saas-screening")).json()["rows"],
            [
                {
                    "name": "05-no-tech",
                    "reason": "No matching company confirmed under the combined TheirStack technology filter",
                },
                {
                    "name": "04-no-company",
                    "reason": "No matching company confirmed under the combined TheirStack technology filter",
                },
            ],
        )
        self.assertTrue(
            all(
                set(row) == {"name", "reason"} for row in self.client.get(reverse("api-saas-exclusions")).json()["rows"]
            )
        )
        self.assertEqual(run.candidates.filter(synced_at__isnull=True).count(), 0)
        self.assertEqual(
            SimulatedCompany.objects.filter(lists__contains=[LISTS[Candidate.Status.QUALIFIED]]).count(), 20
        )
        self.assertFalse(Enrollment.objects.exists() or WorkItem.objects.exists() or OutboxAction.objects.exists())
        rescreen_existing()
        self.assertEqual(latest_screen(Company.objects.get(domain="overlap-00.example")).reason, "apollo_saas")
        self.run_intake(manually=False)
        self.assertEqual(OfferAssignment.objects.count(), 20)

    def test_rejection_and_unresolved_rows_stay_out_of_crm_on_replay(self):
        item = fixture("outside-range", employees=5100)
        row = self.apollo.row(item)
        missing = CompanyRow("Unresolved company")
        with patch.object(self.apollo, "search", return_value=([row, missing], False)):
            run = self.run_intake()
            self.assertEqual(
                dict(run.candidates.values_list("name", "status")),
                {"outside-range": Candidate.Status.REJECTED, "Unresolved company": Candidate.Status.REVIEW},
            )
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
        with patch.object(self.apollo, "managed_lists", side_effect=AssertionError("Idle worker called Apollo")):
            self.run_intake(manually=False)
        with patch.object(self.apollo, "change_memberships", side_effect=AssertionError("Duplicate Apollo write")):
            self.run_intake()
        self.assertIsNotNone(run.candidates.get().synced_at)

    def test_status_list_move_adds_and_verifies_before_removing_previous_status(self):
        puppet = fixture("state-change")
        with patch.object(self.apollo, "change_memberships", side_effect=ProviderError("Unavailable")):
            run = self.run_intake()
        puppet.refresh_from_db()
        puppet.lists = [LISTS[Candidate.Status.REVIEW], "Unrelated"]
        puppet.save()
        with patch.object(self.apollo, "change_memberships", wraps=self.apollo.change_memberships) as writes:
            self.run_intake()
        self.assertEqual([call.kwargs["add"] for call in writes.call_args_list], [True, False])
        puppet.refresh_from_db()
        self.assertEqual(set(puppet.lists), {LISTS[Candidate.Status.QUALIFIED], "Unrelated"})
        self.assertIsNotNone(run.candidates.get().synced_at)

    def test_list_read_failure_stops_both_searches(self):
        with patch.object(self.apollo, "company_lists", side_effect=ProviderError("List unavailable.", 403)):
            with patch.object(self.apollo, "search", side_effect=AssertionError("Search started without exclusions")):
                run = self.run_intake()
        self.assertEqual(run.problems, {"provider": "List unavailable."})

    def test_fresh_search_uses_list_ids_without_reading_members_or_domains(self):
        fixture("new-fit", offers=(Offer.FIT,))
        fixture("new-prebuilt", offers=(Offer.PREBUILT,))
        fixture("no-website-on-list", lists=["Cold Outbound"], domain="")
        fixture("partner", lists=["Partnership"])
        with patch.object(
            self.apollo, "list_members", create=True, side_effect=AssertionError("Discovery expanded list members")
        ):
            run = self.run_intake()
        pages = run.discovery_pages.all()
        self.assertEqual(pages.count(), 2)
        for page in pages:
            self.assertEqual(page.filters["not_account_label_ids"], ["Cold Outbound", "Partnership"])
        self.assertEqual(
            set(Prospect.objects.values_list("company__domain", flat=True)), {"new-fit.example", "new-prebuilt.example"}
        )

    def test_carryover_trusts_original_discovery_after_list_change(self):
        for number in range(12):
            fixture(f"carry-fit-{number:02}", offers=(Offer.FIT,))
            fixture(f"carry-prebuilt-{number:02}", offers=(Offer.PREBUILT,))
        self.run_intake()
        member = SimulatedCompany.objects.get(organization_id="carry-fit-10")
        member.lists = ["New company list"]
        member.save(update_fields=["lists", "domain"])
        with patch.object(self.apollo, "list_members", create=True) as memberships:
            second = self.run_intake()
        memberships.assert_not_called()
        self.assertFalse(second.exclusions.filter(reason="On Apollo list New company list").exists())
        self.assertTrue(Prospect.objects.filter(company__domain="carry-fit-10.example").exists())
        self.assertTrue(Prospect.objects.filter(company__domain="carry-fit-11.example").exists())

    def ledger(self, *names):
        return [
            TechnologyCheck.objects.create(
                scope="simulation", organization_id=name, domain=f"{name}.example", technology=DUAL_CHECK
            )
            for name in names
        ]

    def test_theirstack_fails_over_on_rate_limit_and_quota_and_stays_on_active_account(self):
        run = enqueue(AT, manual=True)
        provider = Mock(credits=dict.fromkeys(range(1, 5), 3))
        provider.lookup_batch.side_effect = [
            ProviderError("Rate limited", 429, timedelta(minutes=1)),
            ProviderError("No credits", 402),
            {"alpha.example": {"status": "matched"}},
            {"beta.example": {"status": "missing_company"}},
            {"gamma.example": {"status": "missing_company"}},
        ]
        alpha, beta, gamma = self.ledger("alpha", "beta", "gamma")
        verification = Verification(run, provider, lambda: AT, RequestObserver(run))
        verification.submit([alpha, beta])
        self.assertEqual(
            [(call.args[0], call.args[1][0]) for call in provider.lookup_batch.call_args_list],
            [(1, "alpha.example"), (2, "alpha.example"), (3, "alpha.example"), (4, "beta.example")],
        )
        run.refresh_from_db()
        self.assertEqual(run.theirstack_slot, 4)
        Verification(run, provider, lambda: AT, RequestObserver(run)).submit([gamma])
        self.assertEqual(provider.lookup_batch.call_args.args[0], 4)
        self.assertEqual(AccountUsage.objects.get(slot=3).credits, 3)
        self.assertEqual(AccountUsage.objects.get(slot=4).credits, 0)

    def test_theirstack_resumes_after_all_cooldowns(self):
        run = enqueue(AT, manual=True)
        provider = Mock(credits={1: 9, 3: None})
        (check,) = self.ledger("one")
        provider.lookup_batch.side_effect = [
            ProviderError("Rate limited", 429, timedelta(seconds=slot)) for slot in (1, 3)
        ]
        with self.assertRaises(ProviderError) as failed:
            Verification(run, provider, lambda: AT, RequestObserver(run)).submit([check])
        self.assertEqual(failed.exception.retry, timedelta(seconds=1))
        check.refresh_from_db()
        self.assertFalse(check.in_flight)
        provider.lookup_batch.side_effect = None
        provider.lookup_batch.return_value = {"one.example": {"status": "matched"}}
        Verification(run, provider, lambda: AT + timedelta(seconds=1), RequestObserver(run)).submit([check])
        self.assertEqual(provider.lookup_batch.call_args.args[0], 1)

    def test_theirstack_skips_empty_slots_and_splits_batches_on_credit_cap(self):
        run = enqueue(AT, manual=True)
        adapter = TheirStack(("one", "", "three", ""), (3, 50, 0, 99))
        checks = self.ledger("first", "second", "third")

        def response(*args, **kwargs):
            return {
                "data": [
                    {"domain": domain, "technologies_found": [{"slug": "salesforce"}]}
                    for domain in kwargs["body"]["company_domain_or"]
                ]
            }

        with patch("gtm.saas.providers.request", side_effect=response) as transport:
            Verification(run, adapter, lambda: AT, RequestObserver(run)).submit(checks)
        self.assertEqual(
            [call.args[2]["Authorization"] for call in transport.call_args_list], ["Bearer one", "Bearer three"]
        )
        self.assertEqual(dict(AccountUsage.objects.values_list("slot", "credits")), {1: 3, 3: 6})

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

    def test_quotas_and_same_day_manual_runs_reuse_saved_companies(self):
        for offer in (Offer.FIT, Offer.PREBUILT):
            slug = "salesforce" if offer == Offer.FIT else "monday"
            misses = 2 if offer == Offer.FIT else 1
            for number in range(25):
                fixture(f"{offer}-{number:02}", offers=(offer,), technology=(slug,) if number >= misses else [])
        with patch.object(self.theirstack, "lookup_batch", wraps=self.theirstack.lookup_batch) as checks:
            first = self.run_intake()
            self.assertEqual([len(call.args[1]) for call in checks.call_args_list], [10, 2, 10, 1])
        self.assertEqual(first.state, IntakeRun.State.COMPLETE)
        self.assertEqual(first.apollo_pages, 2)
        self.assertEqual(ApolloCompany.objects.filter(state="waiting").count(), 27)
        page = first.discovery_pages.get(offer=Offer.PREBUILT)
        self.assertEqual(page.filters.pop("currently_using_any_of_technology_uids"), ["monday.com"])
        page.filters["currently_using_any_of_technology_uids[]"] = ["monday_com"]
        page.save(update_fields=["filters"])
        with patch.object(self.apollo, "search", side_effect=AssertionError("Saved queue must be used first")):
            second = self.run_intake()
        self.assertEqual((second.number, second.state, second.apollo_pages), (2, IntakeRun.State.COMPLETE, 0))
        self.assertEqual(OfferAssignment.objects.count(), 40)

    def test_cancel_during_apollo_saves_response_and_stale_cancel_cannot_cancel_resume(self):
        item = fixture("cancel-apollo", offers=(Offer.FIT,))
        original = self.apollo.search
        first = enqueue(AT, manual=True)
        with (
            patch.object(
                self.apollo,
                "search",
                side_effect=lambda *args: (
                    original(*args),
                    cancel(first.pk, first.generation, AT),
                )[0],
            ) as search,
            patch.object(self.theirstack, "lookup_batch") as lookup,
        ):
            self.run_intake(manually=False)
        first.refresh_from_db()
        self.assertEqual(first.state, IntakeRun.State.INCOMPLETE)
        self.assertIsNone(first.retry_at)
        self.assertTrue(first.cancelled_at)
        self.assertEqual(search.call_count, 1)
        lookup.assert_not_called()
        saved = ApolloCompany.objects.get(state=ApolloCompany.State.WAITING)
        self.assertEqual(saved.company["domain"], item.domain)
        token = first.generation
        resumed = enqueue(AT, manual=True)
        self.assertFalse(cancel(first.pk, token, AT))
        self.assertNotEqual(resumed.generation, token)
        self.run_intake(manually=False)
        self.assertEqual(OfferAssignment.objects.count(), 1)

    def test_cancel_during_theirstack_saves_response_before_crm_without_repeating_lookup(self):
        fixture("cancel-check", offers=(Offer.FIT,))
        original = self.theirstack.lookup_batch
        run = enqueue(AT, manual=True)

        def cancelled_response(*args, **kwargs):
            result = original(*args, **kwargs)
            cancel(run.pk, run.generation, AT)
            return result

        with patch.object(self.theirstack, "lookup_batch", side_effect=cancelled_response):
            self.run_intake(manually=False)
        self.assertFalse(Prospect.objects.exists())
        self.assertEqual(TechnologyCheck.objects.get().result["signals"]["salesforce"]["status"], "detected")
        with patch.object(self.theirstack, "lookup_batch", side_effect=AssertionError("Completed lookup repeated")):
            self.run_intake()
        self.assertEqual(Prospect.objects.count(), 1)

    def test_rediscovery_after_cancel_keeps_the_original_source_for_a_dual_match(self):
        item = fixture("rediscovered", offers=(Offer.PREBUILT,))
        run = enqueue(AT, manual=True)
        original = self.theirstack.lookup_batch

        def cancelled_response(*args, **kwargs):
            result = original(*args, **kwargs)
            cancel(run.pk, run.generation, AT)
            return result

        with patch.object(self.theirstack, "lookup_batch", side_effect=cancelled_response):
            self.run_intake(manually=False)
        self.assertFalse(Prospect.objects.exists())
        item.apollo_technologies = [Offer.FIT, Offer.PREBUILT]
        item.save(update_fields=["apollo_technologies"])
        tomorrow = AT + timedelta(days=1)
        enqueue(tomorrow, manual=True)
        with patch.object(self.theirstack, "lookup_batch", side_effect=AssertionError("Saved check was repeated")):
            drain(tomorrow, adapters=(self.apollo, self.theirstack), clock=lambda: tomorrow)
        candidate = Candidate.objects.get()
        self.assertEqual(candidate.offer, Offer.PREBUILT)
        self.assertEqual(candidate.evidence["source_offer"], Offer.PREBUILT)

    def test_dual_signals_route_both_directions_and_dual_matches_keep_the_search_offer(self):
        fixture("fit-monday", offers=(Offer.FIT,), technology=("monday",))
        fixture("prebuilt-salesforce", offers=(Offer.PREBUILT,), technology=("salesforce",))
        fixture("fit-both", offers=(Offer.FIT,))
        fixture("prebuilt-both", offers=(Offer.PREBUILT,))
        fixture("fit-neither", offers=(Offer.FIT,), technology=[])
        with patch.object(self.theirstack, "lookup_batch", wraps=self.theirstack.lookup_batch) as requests:
            run = self.run_intake()
        self.assertEqual(requests.call_count, 2)
        self.assertEqual(
            dict(run.candidates.filter(status="qualified").values_list("name", "offer")),
            {
                "fit-monday": Offer.PREBUILT,
                "prebuilt-salesforce": Offer.FIT,
                "fit-both": Offer.FIT,
                "prebuilt-both": Offer.PREBUILT,
            },
        )
        self.assertEqual(run.candidates.get(name="fit-neither").status, Candidate.Status.REVIEW)
        fit_monday = run.candidates.get(name="fit-monday")
        self.assertEqual(fit_monday.evidence["source_offer"], Offer.FIT)
        self.assertEqual(fit_monday.evidence["technology"]["signals"]["monday"]["status"], "detected")
        self.assertEqual(run.requests.filter(kind="theirstack").count(), 2)
        self.assertEqual(sum(run.requests.filter(kind="theirstack").values_list("estimated_credits", flat=True)), 12)

    def test_company_lookup_records_both_signals_for_the_original_per_company_charge(self):
        run = enqueue(AT, manual=True)
        adapter = TheirStack(("one", "", "", ""), (0, 0, 0, 0))
        checks = self.ledger(*(f"company-{i}" for i in range(10)))

        def response(*args, **kwargs):
            kwargs["receipt"](30)
            domains = kwargs["body"]["company_domain_or"]
            return {
                "data": [
                    {
                        "domain": domain,
                        "technologies_found": [
                            {"technology": {"slug": "salesforce"}},
                            {"technology": {"slug": "monday"}},
                        ],
                    }
                    for domain in domains
                ]
            }

        with patch("gtm.saas.providers.request", side_effect=response) as transport:
            Verification(run, adapter, lambda: AT, RequestObserver(run)).submit(checks)
        self.assertEqual(transport.call_count, 1)
        self.assertEqual(
            transport.call_args.kwargs["body"],
            {
                "company_domain_or": [check.domain for check in checks],
                "company_technology_slug_or": ["salesforce", "monday"],
                "expand_technology_slugs": ["salesforce", "monday"],
                "limit": 10,
            },
        )
        self.assertEqual(AccountUsage.objects.get().credits, 30)
        self.assertEqual(run.requests.get(kind="theirstack").provider_credits, 30)

    def test_manual_review_immediately_qualifies_above_cap_and_retries_are_idempotent(self):
        for number in range(10):
            fixture(f"fit-{number:02}", offers=(Offer.FIT,), technology=("salesforce",))
        fixture("manual-accept", offers=(Offer.PREBUILT,), technology=("salesforce",))
        fixture("manual-reject", offers=(Offer.PREBUILT,), technology=("salesforce",))
        original = self.apollo.search

        def omit_sales(offer, *args):
            rows, more = original(offer, *args)
            if offer == Offer.PREBUILT:
                rows = [replace(row, payload={"label_ids": []}) for row in rows]
            return rows, more

        with patch.object(self.apollo, "search", side_effect=omit_sales):
            run = self.run_intake()
        self.assertEqual(run.candidates.filter(offer=Offer.FIT, status="qualified").count(), 10)
        self.assertEqual(OfferRoute.objects.filter(state="review").count(), 2)
        self.assertEqual(run.candidates.filter(offer=Offer.PREBUILT).count(), 0)
        self.client.force_login(get_user_model().objects.create_user(username="manual-review-operator"))
        queue = self.client.get(reverse("api-saas-manual-review")).json()["rows"]
        self.assertEqual(len(queue), 2)
        self.assertIn("at least 50", queue[0]["missing_facts"][0])
        self.assertEqual(queue[0]["source_offer"], Offer.PREBUILT)
        self.assertEqual(queue[0]["proposed_offer"], Offer.FIT)
        entries = {item["company_name"]: item for item in queue}

        def decide(name, decision):
            return self.client.post(
                reverse("api-saas-manual-decision", args=[entries[name]["id"]]),
                {"decision": decision},
                content_type="application/json",
            )

        with (
            patch("gtm.saas.api.now", return_value=AT),
            patch(
                "gtm.saas.providers.request",
                side_effect=AssertionError("Manual review called a provider"),
            ),
        ):
            first = decide("manual-accept", "qualify")
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.json(), decide("manual-accept", "qualify").json())
            self.assertEqual(decide("manual-accept", "disqualify").status_code, 409)
            self.assertEqual(decide("manual-reject", "disqualify").status_code, 200)
            status = self.client.get(reverse("api-saas-intake")).json()
        self.assertEqual((status["offers"][0]["qualified"], status["offers"][0]["manual_qualified"]), (10, 1))
        self.assertTrue(Prospect.objects.filter(company__domain="manual-accept.example").exists())
        self.assertFalse(Prospect.objects.filter(company__domain="manual-reject.example").exists())
        self.assertEqual(run.candidates.get(name="manual-reject").status, Candidate.Status.REJECTED)
        self.assertEqual(self.client.get(reverse("api-saas-manual-review")).json()["rows"], [])

    def test_crossovers_obey_destination_employee_and_sales_boundaries(self):
        fixture("too-small-for-prebuilt", offers=(Offer.FIT,), technology=("monday",), employees=299)
        fixture("minimum-prebuilt", offers=(Offer.FIT,), technology=("monday",), employees=300)
        fixture("maximum-fit", offers=(Offer.PREBUILT,), technology=("salesforce",), employees=500, sales=50)
        fixture("too-big-for-fit", offers=(Offer.PREBUILT,), technology=("salesforce",), employees=501)
        fixture("too-few-in-sales", offers=(Offer.PREBUILT,), technology=("salesforce",), sales=49)
        run = self.run_intake()
        self.assertEqual(
            dict(run.candidates.values_list("name", "status")),
            {
                "too-small-for-prebuilt": "rejected",
                "minimum-prebuilt": "qualified",
                "maximum-fit": "qualified",
                "too-big-for-fit": "rejected",
                "too-few-in-sales": "rejected",
            },
        )

    def test_full_destination_preserves_crossover_for_next_run_without_another_lookup(self):
        for number in range(10):
            fixture(f"fit-{number:02}", offers=(Offer.FIT,), technology=("salesforce",))
            fixture(f"prebuilt-{number:02}", offers=(Offer.PREBUILT,), technology=("monday",))
        fixture("aaa-crossover", offers=(Offer.PREBUILT,), technology=("salesforce",))
        first = self.run_intake()
        route = OfferRoute.objects.get(state=OfferRoute.State.READY)
        self.assertEqual(route.destination, Offer.FIT)
        self.assertEqual(first.candidates.filter(offer=Offer.FIT).count(), 10)
        with patch.object(self.theirstack, "lookup_batch", side_effect=AssertionError("Routed company rechecked")):
            second = self.run_intake()
        self.assertEqual(second.candidates.get().name, "aaa-crossover")
        self.assertEqual(second.candidates.get().offer, Offer.FIT)

    def test_legacy_detection_is_reused_without_charging_for_the_unknown_signal(self):
        item = fixture("legacy-company", offers=(Offer.FIT,), technology=("salesforce",))
        TechnologyCheck.objects.create(
            scope="simulation",
            organization_id=item.organization_id,
            domain=item.domain,
            technology="salesforce",
            result={"status": "matched", "slug": "salesforce"},
        )
        with patch.object(self.theirstack, "lookup_batch", side_effect=AssertionError("Legacy result queried again")):
            run = self.run_intake()
        decision = run.candidates.get()
        self.assertEqual(decision.status, Candidate.Status.QUALIFIED)
        self.assertEqual(decision.evidence["technology"]["signals"]["monday"]["status"], "unknown")

    def test_queued_cancellation_through_api_creates_no_provider_requests(self):
        self.client.force_login(get_user_model().objects.create_user(username="cancel-operator"))
        with patch("gtm.saas.api.now", return_value=AT):
            active = self.client.post(reverse("api-saas-intake"), {}, content_type="application/json").json()
            result = self.client.post(
                reverse("api-saas-intake"),
                {
                    "action": "cancel",
                    "run_id": active["run_id"],
                    "generation": active["generation"],
                },
                content_type="application/json",
            )
        self.assertEqual(result.json()["state"], "incomplete")
        self.assertTrue(result.json()["cancelled"])
        with patch.object(self.apollo, "company_lists", side_effect=AssertionError("Cancelled run dispatched")):
            self.run_intake(manually=False)

    def test_uncertain_batch_never_replays_and_does_not_stop_the_other_offer(self):
        fixture("uncertain-fit", offers=(Offer.FIT,))
        fixture("prebuilt-only", offers=(Offer.PREBUILT,))
        actual_lookup = self.theirstack.lookup_batch

        def provider(*args, **kwargs):
            if "uncertain-fit.example" in args[1]:
                raise ProviderError("Timeout after request dispatch.")
            return actual_lookup(*args, **kwargs)

        with patch.object(self.theirstack, "lookup_batch", side_effect=provider) as requests:
            run = self.run_intake()
            self.run_intake()
        self.assertEqual(
            [call.args[1] for call in requests.call_args_list], [["uncertain-fit.example"], ["prebuilt-only.example"]]
        )
        self.assertEqual(run.candidates.get(offer=Offer.FIT).status, Candidate.Status.REVIEW)
        self.assertEqual(run.candidates.get(offer=Offer.PREBUILT).status, Candidate.Status.QUALIFIED)

    def test_interrupted_provider_dispatch_cannot_repeat_a_company(self):
        fixture("interrupted-request", offers=(Offer.FIT,))
        with patch.object(self.theirstack, "lookup_batch", side_effect=RuntimeError("Process ended in flight")):
            with self.assertRaisesMessage(RuntimeError, "Process ended in flight"):
                self.run_intake()
        self.assertTrue(TechnologyCheck.objects.get().in_flight)
        with patch.object(self.theirstack, "lookup_batch", side_effect=AssertionError("Uncertain lookup was replayed")):
            run = self.run_intake(manually=False)
        self.assertFalse(Prospect.objects.exists())
        self.assertEqual(run.candidates.get().status, Candidate.Status.REVIEW)
        self.assertIn("without a stored response", run.candidates.get().reason)

    def test_legacy_migration_archives_old_candidate_buffer_and_preserves_decisions(self):
        from .services import record_decision

        item = fixture("already-qualified", offers=(Offer.FIT,))
        run = enqueue(AT, manual=True)
        record_decision(run, self.apollo.row(item), Offer.FIT, Candidate.Status.QUALIFIED, "Legacy decision")
        run.state = IntakeRun.State.RUNNING
        run.checkpoints = {"fit": {"page": 2, "rows": [{"domain": "old-buffer.example"}]}}
        run.save()
        module = import_module("gtm.saas.migrations.0002_apollocompany_apollopage_providerrequest_and_more")
        module.archive_legacy_pages(apps, Mock(connection=connection))
        run.refresh_from_db()
        self.assertEqual(run.state, IntakeRun.State.INCOMPLETE)
        self.assertEqual(run.candidates.filter(status=Candidate.Status.QUALIFIED).count(), 1)
        self.assertEqual(
            ApolloCompany.objects.get(company__domain="old-buffer.example").state, ApolloCompany.State.HELD
        )
        self.assertFalse(run.checkpoints)

    def test_apollo_partnership_leak_is_archived_but_never_verified(self):
        partner = fixture("red-pill-labs", lists=["Partnership"], technology=[])
        with (
            patch.object(self.apollo, "search", return_value=([self.apollo.row(partner)], False)) as search,
            patch.object(
                self.theirstack,
                "lookup_batch",
            ) as verify,
        ):
            run = self.run_intake()
        self.assertTrue(all("Partnership" in call.args[1] for call in search.call_args_list))
        verify.assert_not_called()
        self.assertFalse(Candidate.objects.exists())
        self.assertEqual(ApolloCompany.objects.filter(state="held").count(), 2)
        self.assertIn("server-side exclusion", run.problems[Offer.FIT])

    def test_apollo_wrong_technology_response_and_person_fields_remain_outside_screening(self):
        self.client.force_login(get_user_model().objects.create_user(username="archive-operator"))
        from .providers import company_row

        row = company_row(
            {
                "id": "company-one",
                "name": "Other CRM",
                "primary_domain": "other.example",
                "technology_uids": ["other-crm"],
                "contacts": [{"email": "hidden@example.test"}],
                "industry": "Software",
            },
            "organization",
        )
        with (
            patch.object(self.apollo, "search", return_value=([row], False)),
            patch.object(
                self.theirstack,
                "lookup_batch",
            ) as verify,
        ):
            self.run_intake()
        verify.assert_not_called()
        item = ApolloCompany.objects.filter(state="held").first()
        entry = self.client.get(reverse("api-saas-candidate", args=[item.pk])).json()
        self.assertEqual(entry["company"]["industry"], "Software")
        self.assertNotIn("contacts", entry["company"])
        self.assertIn("contradicts", entry["page_problem"])

    @override_settings(SAAS_MODE="live", SAAS_APOLLO_TENANT="fixture", SAAS_APOLLO_DAILY_PAGES=1)
    def test_one_page_budget_preserves_a_search_for_prebuilt(self):
        fixture("fit-only", offers=(Offer.FIT,))
        fixture("prebuilt-only", offers=(Offer.PREBUILT,))
        with patch.object(self.apollo, "search", wraps=self.apollo.search) as pages:
            run = self.run_intake()
        self.assertEqual([call.args[0] for call in pages.call_args_list], [Offer.PREBUILT])
        self.assertEqual(run.apollo_pages, 1)

    @override_settings(SAAS_SCHEDULE=True)
    def test_next_day_schedule_uses_carryover_before_refreshing_search(self):
        for offer in (Offer.FIT, Offer.PREBUILT):
            for index in range(21):
                fixture(f"{offer}-{index:02}", offers=(offer,))
        self.run_intake()
        tomorrow = AT + timedelta(days=1)
        with patch.object(self.apollo, "search", side_effect=AssertionError("Saved queue must be used first")):
            drain(tomorrow, adapters=(self.apollo, self.theirstack), clock=lambda: tomorrow)
        run = IntakeRun.objects.get(day=tomorrow.date())
        self.assertEqual(run.state, IntakeRun.State.COMPLETE)
        self.assertEqual(run.apollo_pages, 0)
        self.assertEqual(run.candidates.filter(status=Candidate.Status.QUALIFIED).count(), 20)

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

    def test_concurrent_manual_decisions_commit_one_outcome(self):
        offline(self)
        fixture("manual-race", offers=(Offer.PREBUILT,), technology=("salesforce",))
        apollo, tech = SimulatedApolloIntake(), SimulatedTheirStack()
        row = apollo.row
        with patch.object(apollo, "row", side_effect=lambda item: replace(row(item), payload={})):
            drain(AT, adapters=(apollo, tech), clock=lambda: AT)
        route = OfferRoute.objects.get(state=OfferRoute.State.REVIEW)
        operator = get_user_model().objects.create_user(username="manual-race-operator")
        start = Event()

        def decide(value):
            close_old_connections()
            try:
                if not start.wait(8):
                    raise AssertionError("Test did not start the decisions.")
                decide_route("simulation", route.pk, value, operator, AT)
                return value
            except ReviewConflict:
                return "conflict"
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(decide, action) for action in ("qualify", "disqualify")]
            start.set()
            outcomes = {future.result(timeout=8) for future in futures}
        self.assertIn("conflict", outcomes)
        self.assertEqual(Candidate.objects.count(), 1)
        self.assertEqual(Prospect.objects.count(), int("qualify" in outcomes))
        self.assertEqual(OfferAssignment.objects.count(), int("qualify" in outcomes))

    def test_restart_after_commit_before_page_checkpoint_does_not_repeat_lookup(self):
        offline(self)
        fixture("committed")
        apollo, tech = SimulatedApolloIntake(), SimulatedTheirStack()
        from .services import settle_batch

        def commit_and_crash(*args, **kwargs):
            settle_batch(*args, **kwargs)
            raise RuntimeError("Worker stopped after commit.")

        with patch("gtm.saas.services.settle_batch", side_effect=commit_and_crash):
            with self.assertRaisesMessage(RuntimeError, "Worker stopped after commit"):
                drain(AT, adapters=(apollo, tech), clock=lambda: AT)
        with patch.object(tech, "lookup_batch", side_effect=AssertionError("Lookup repeated after commit")):
            drain(AT, adapters=(apollo, tech), clock=lambda: AT)
        self.assertEqual(OfferAssignment.objects.count(), 1)
        self.assertEqual(Prospect.objects.count(), 1)
        self.assertEqual(Candidate.objects.count(), 1)
