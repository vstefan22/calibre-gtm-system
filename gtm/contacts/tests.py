from datetime import timedelta
from django.test import TestCase, SimpleTestCase
from django.contrib.auth import get_user_model
from django.utils.timezone import now
from gtm.models import Enrollment, Suppression, OfferAssignment
from gtm.intake import import_batch
from gtm.crm.models import Prospect
from gtm.planning import schedule
from gtm.fixtures import row
from .models import Discovery, Operation, SimulatedPerson, Settings, Event
from .services import drain
from . import rules


class CommercialRules(SimpleTestCase):
    def test_relevance(self):
        for offer, role, ctx in [
            ("drupal", "Executive Director", {"structure": "nonprofit"}),
            ("rescue", "CTO", {"problem": "crash"}),
            ("prebuilt", "Head of Delivery", {"function": "client delivery"}),
            ("fit", "CMO", {"function": "marketing"}),
        ]:
            with self.subTest(role=role):
                self.assertIsNotNone(
                    rules.assess(offer, role, ctx, {}, rules.defaults(offer), 1)
                )
        for role in ["Salesforce Administrator", "Intern", "Assistant to CEO"]:
            self.assertIsNone(
                rules.assess("fit", role, {}, {}, rules.defaults("fit"), 1)
            )


class DiscoveryTests(TestCase):
    def setUp(self):
        self.at = now()
        import_batch([row("tools", roster_size=0)], self.at, "new")
        self.job = Discovery.objects.get()
        self.client.force_login(
            get_user_model().objects.create_user(username="preview")
        )

    def person(self, key, role, **attrs):
        name = "Test " + key
        proof = dict(
            employer="tools.example",
            name=name,
            title=role,
            excerpt=f"{name} is {role}",
            source="https://tools.example/team",
            confidence="confirmed",
            **attrs.pop("proof", {}),
        )
        return SimulatedPerson.objects.create(
            domain="tools.example",
            person="sim-" + key,
            title=role,
            name=name,
            observed=self.at,
            evidence=proof,
            zone="America/New_York",
            email=attrs.pop("email", key + "@tools.example"),
            **attrs,
        )

    def work(self):
        drain(self.at)
        self.job.refresh_from_db()
        self.assertNotEqual(self.job.state, "failed", self.job.reason)

    def test_ready_single_no_release(self):
        self.person("finance", "CFO")
        self.work()
        self.assertTrue(self.job.ready)
        self.assertEqual(Prospect.objects.get().email, "finance@tools.example")
        schedule(self.at)
        self.assertFalse(Enrollment.objects.exists())
        self.assertEqual(Event.objects.filter(kind="ready").count(), 1)

    def test_progressive_availability_and_complement(self):
        self.person("fin", "CFO", email="")
        self.person("ops", "COO")
        self.person("tech", "IT Director")
        self.person("fin2", "Finance Director")
        self.work()
        self.assertEqual(self.job.buyers.get(position=1).person.title, "CFO")
        self.assertEqual(self.job.active.email, "ops@tools.example")
        self.assertEqual(self.job.buyers.get(position=3).person.title, "IT Director")
        self.assertEqual(Operation.objects.count(), 2)
        self.job.due = self.at
        self.job.save()
        self.work()
        self.assertEqual(Operation.objects.count(), 2)

    def test_override(self):
        self.person("fin", "CFO")
        self.person("ops", "COO", proof={"procurement": True})
        self.work()
        self.assertEqual(self.job.active.email, "ops@tools.example")
        self.assertTrue(self.job.buyers.get(position=1).decision["override"])
        self.assertEqual(Operation.objects.count(), 1)

    def test_block_before_spend(self):
        self.person("fin", "CFO")
        Suppression.objects.create(scope="company", key="tools", reason="stop")
        self.work()
        self.assertFalse(Operation.objects.exists())
        self.assertFalse(self.job.ready)

    def test_phone_only_and_reuse(self):
        self.person("ops", "COO", email="", phone="+12025550102", response="pending")
        self.job.workflow = "call_only"
        self.job.save()
        self.work()
        self.assertEqual(self.job.state, "pending")
        SimulatedPerson.objects.update(response="ok")
        self.at += timedelta(minutes=2)
        self.work()
        self.assertTrue(self.job.ready)
        Settings.objects.update(call_target=120)
        self.job.due = self.at
        self.job.save()
        self.work()
        self.assertEqual(Operation.objects.get().consumed, 9)

    def test_non_us(self):
        self.person("ops", "COO", phone="+12025550102")
        company = OfferAssignment.objects.get().company
        company.country = "GB"
        company.save()
        self.job.workflow = "call_only"
        self.job.save()
        self.work()
        self.assertFalse(self.job.ready)
        self.assertFalse(Operation.objects.exists())

    def test_budget(self):
        self.person("finance", "CFO")
        Settings.objects.create(pk=1, email_daily=0)
        self.work()
        self.assertEqual(self.job.state, "budget")
        self.assertFalse(Operation.objects.exists())

    def test_conflicting_or_old_verification(self):
        self.person("fin", "CFO", proof={"contradicted": True})
        self.person("ops", "COO", proof={"historical": True})
        self.person("junior", "Administrator")
        self.work()
        self.assertFalse(Operation.objects.exists())
        self.assertFalse(self.job.ready)

    def test_manual_data_preserved(self):
        Prospect.objects.update(contact_name="Manually entered")
        self.person("ops", "COO")
        self.work()
        self.assertEqual(self.job.state, "review")
        self.assertEqual(Prospect.objects.get().contact_name, "Manually entered")

    def test_uncertain_reservation_reconciled_once(self):
        p = self.person("chief", "CFO", response="uncertain")
        self.work()
        self.assertEqual(self.job.state, "reconciling")
        for response in ("uncertain", "confirmed"):
            p.response = response
            p.save()
            self.job.due = self.at
            self.job.save()
            self.work()
        self.assertEqual(Operation.objects.get().consumed, 1)
        self.assertEqual(Operation.objects.get().reserved, 0)
        self.assertTrue(self.job.ready)

    def test_masked_candidate_and_saved_contact(self):
        self.person("chief", "CFO", masked=True)
        self.person("ops", "COO", saved_id="sim-existing")
        self.work()
        self.assertEqual(Operation.objects.get().kind, "identity")
        self.assertEqual(self.job.active.email, "chief@tools.example")
        self.assertEqual(self.job.buyers.get(position=2).email_status, "verified")

    def test_preparing_next_person_preserves_current(self):
        from gtm.models import Message

        self.person("finance", "CFO", phone="+12025550101")
        self.person("ops", "COO")
        self.work()
        first = self.job.buyers.get(position=1)
        enrollment = Enrollment.objects.create(
            company=self.job.assignment.company,
            assignment=self.job.assignment,
            slot=first.slot,
            state="active",
        )
        for step in (1, 3):
            Message.objects.create(
                enrollment=enrollment,
                step=step,
                revision=1,
                sent_at=self.at,
                provider_id=f"sim-{step}",
            )
            self.job.due = self.at
            self.job.save()
            self.work()
            self.assertEqual(Operation.objects.filter(kind="phone").count(), 1)
            self.assertEqual(self.job.active_id, first.contact_id)
            self.assertEqual(
                self.job.buyers.get(position=2).email_status,
                "deferred" if step == 1 else "verified",
            )

    def test_stale_employment_retires_auto_projection(self):
        self.person("chief", "CFO")
        self.work()
        self.at += timedelta(days=31)
        import_batch(
            [{k: v for k, v in row("tools").items() if k != "roster"}],
            self.at,
            "refresh",
        )
        self.work()
        self.assertFalse(self.job.ready)
        self.assertIsNone(Prospect.objects.get().contact_id)
        self.assertTrue(Event.objects.filter(kind="unready").exists())

    def test_pending_does_not_purchase_backup_numbers(self):
        self.person("chief", "CFO", response="pending", phone="+12025550101")
        self.person("ops", "COO", phone="+12025550102")
        self.job.workflow = "call_only"
        self.job.save()
        self.work()
        self.assertEqual(Operation.objects.count(), 1)
        self.assertFalse(self.job.ready)

    def test_same_role_stable_and_independent_of_email(self):
        self.person("z", "CFO")
        self.person("a", "CFO", email="")
        self.work()
        self.assertEqual(self.job.buyers.get(position=1).person.person, "sim-a")
        self.assertEqual(self.job.active.email, "z@tools.example")

    def test_centralized_purchasing_reuses_qualified_parent(self):
        self.person("finance", "CFO")
        child = row("brand", roster_size=0)
        child["facts"].update(purchasing="centralized", buying_domain="tools.example")
        import_batch([child], self.at, "brand")
        self.work()
        linked = Discovery.objects.get(assignment__company__domain="brand.example")
        self.assertEqual(
            linked.context["buying_company"], str(self.job.assignment.company_id)
        )
        self.assertFalse(linked.ready)
        self.assertFalse(linked.buyers.exists())
        self.assertEqual(Operation.objects.count(), 1)
        Suppression.objects.create(scope="company", key="tools", reason="opt out")
        linked.due = self.at
        linked.save()
        self.work()
        linked.refresh_from_db()
        self.assertEqual(linked.state, "blocked")
        self.assertNotIn("buying_company", linked.context)

    def test_endpoints(self):
        from uuid import uuid4

        self.person("ops", "COO")
        self.work()
        url = "/api/contacts/"
        for endpoint in [
            "dashboard",
            "settings",
            "strategies",
            "usage",
            "jobs",
            "report",
        ]:
            self.assertEqual(self.client.get(url + endpoint + "/").status_code, 200)
        company = url + f"companies/{self.job.assignment.company_id}/"
        response = self.client.get(company).json()
        self.assertEqual(response["buyers"][0]["email"], "ops@tools.example")
        key = str(uuid4())
        for _ in range(2):
            self.assertEqual(
                self.client.post(
                    company + "refresh/", {"key": key}, content_type="application/json"
                ).status_code,
                202,
            )
        self.assertEqual(Event.objects.filter(key=key).count(), 1)
        self.work()
        self.assertEqual(Operation.objects.count(), 1)
        self.assertEqual(
            self.client.post(
                url + "backfill/preview/", {}, content_type="application/json"
            ).status_code,
            200,
        )
        b = self.job.buyers.get()
        self.client.post(
            url + f"candidates/{b.pk}/exclude/",
            {"key": str(uuid4())},
            content_type="application/json",
        )
        self.work()
        self.assertFalse(self.job.ready)
        self.assertFalse(
            self.job.assignment.company.roster.filter(ended_at=None).exists()
        )


class AdapterTests(SimpleTestCase):
    def test_bulk_and_poll(self):
        from unittest.mock import Mock
        from .apollo import ApolloPeople, ProviderError

        with self.assertRaises(ProviderError):
            ApolloPeople("simulation", "fixture")
        transport = Mock(
            return_value={
                "matches": [{"id": "one", "phone_enrichment": {"status": "pending"}}],
                "request_id_str": "987654321123456789",
            }
        )
        with self.settings(CONTACTS_AUTHORIZED_TENANT="simulation"):
            adapter = ApolloPeople("simulation", "fixture", transport=transport)
        matches, token = adapter.enrich(["one", "one"], phone=True)
        self.assertEqual(list(matches), ["one"])
        self.assertEqual(transport.call_args.kwargs["query"]["poll_only"], "true")
        adapter.poll(token)
        self.assertTrue(
            transport.call_args.args[1].endswith("/webhook_result/987654321123456789")
        )


class VolumeTests(TestCase):
    def test_four_offers(self):
        from django.core.management import call_command

        call_command("contacts_demo", count=100)
        self.assertEqual(Discovery.objects.filter(ready=True).count(), 100)
        self.assertEqual(
            Discovery.objects.values("assignment__offer").distinct().count(), 4
        )
        self.assertFalse(Operation.objects.filter(kind="phone").exists())

    def test_queue_replay_ten_thousand(self):
        from gtm.models import Company, SourceRun, Evidence, Screening
        from .intake import queue

        at = now()
        source = SourceRun.objects.create(
            source="Synthetic fixture",
            key="contacts-bulk",
            content_hash="fixture",
            row_count=10000,
        )
        companies = Company.objects.bulk_create(
            [
                Company(
                    identity_key=f"bulk-{i}",
                    name=f"Sample {i}",
                    domain=f"bulk-{i}.example",
                )
                for i in range(10000)
            ],
            batch_size=500,
        )
        entries = Evidence.objects.bulk_create(
            [
                Evidence(
                    company=c,
                    source_run=source,
                    observed_at=at,
                    url=f"https://{c.domain}",
                    facts={},
                    content_hash="sample",
                    excerpt="sample",
                )
                for c in companies
            ],
            batch_size=500,
        )
        screens = Screening.objects.bulk_create(
            [
                Screening(
                    company=e.company,
                    evidence=e,
                    reason="apollo_saas",
                    version="bulk",
                    results={"fit": {"status": "pass"}},
                )
                for e in entries
            ],
            batch_size=500,
        )
        assignments = OfferAssignment.objects.bulk_create(
            [
                OfferAssignment(company=s.company, screening=s, offer="fit")
                for s in screens
            ],
            batch_size=500,
        )
        queue(assignments)
        queue(assignments)
        self.assertEqual(Discovery.objects.count(), 10000)
        self.assertFalse(Operation.objects.exists())
