from datetime import datetime, timedelta
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.exceptions import ValidationError
from gtm.crm.models import Deal
from gtm.models import Company
from .events import History, ZONE, END, staffed
from .capture import ingest
from .models import Fact
from .registry import GATES, COMMON

AT = datetime(2027, 2, 4, 12, tzinfo=ZONE)


class EvidenceTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(
            identity_key="synthetic", name="Test.invalid", domain="test.invalid"
        )
        self.deal = Deal.objects.create(
            company=self.company, company_label=self.company.name, stage="Discovery"
        )

    def row(self, kind="signature", ref="A", **extra):
        return dict(
            kind=kind,
            external=ref,
            reference=ref,
            occurred=AT.isoformat(),
            company=str(self.company.pk),
            evidence="Reserved simulator",
            **extra,
        )

    def sign(self, style="blueprint", ref="A", amount=3000, **extra):
        return self.row(
            ref=ref, amount=amount, data=dict(binding=True, type=style), **extra
        )

    def save(self, *rows):
        return ingest(list(rows), "preview", END)

    def test_binding_and_replay(self):
        self.save(self.sign())
        self.assertTrue(self.save(self.sign())[0]["replay"])
        for k in ("nda", "free", "nonbinding"):
            with self.assertRaises(ValidationError):
                self.save(self.sign(k, "B"))
        with self.assertRaises(ValidationError):
            self.save(self.sign("pilot", "B", 0))
        self.save(self.sign("implementation", "B", 50000))
        h = History(AT)
        self.assertEqual(len(h.wins), 1)
        self.assertEqual(len(h.builds), 1)
        self.assertEqual(len(Fact.objects.all()), 2)

    def test_qualification(self):
        gates = dict.fromkeys(COMMON + GATES["fit"], "pass")
        row = self.row(
            "assessment",
            deal=str(self.deal.pk),
            offer="fit",
            data=dict(gates=gates, spend=35000, recurring=5000),
        )
        self.save(row)
        self.deal.refresh_from_db()
        self.assertIsNone(self.deal.qualified_date)
        row.update(revision=2, reason="Invoice")
        row["data"].update(spend=50000, recurring=15000, fee=50000, months=0, extras=0)
        result = self.save(row)[0]["assessment"]
        self.assertEqual((result["savings"], result["break_even"]), (55000, 17.1))
        self.assertEqual(len(History(AT).index["qualified"]), 1)

    def test_atomic_and_sla(self):
        with self.assertRaises(ValidationError):
            self.save(self.sign(), self.row("payment", "B", amount=4000))
        self.assertFalse(Fact.objects.exists())
        self.assertEqual(
            staffed(datetime(2027, 3, 26, 16, 30, tzinfo=ZONE), {}),
            datetime(2027, 3, 29, 9, 30, tzinfo=ZONE),
        )
        original = self.row("inquiry")
        self.save(original, {**original, "external": "B"})
        self.assertEqual(len(History(AT).open), 1)
        self.save(
            {
                **original,
                "kind": "response",
                "external": "C",
                "occurred": (AT + timedelta(hours=2)).isoformat(),
                "data": {"human": True},
            }
        )
        self.assertFalse(History(END).open)

    def test_experiment_checkpoint(self):
        from .stats import experiment_review

        row = dict(assigned=50, mature=50, converted=10)
        arms = {"A": row, "B": row}
        self.assertIn("pending", experiment_review(arms, AT, AT))
        self.assertIn("replicate", experiment_review(arms, AT, END))
        self.assertIn(
            "Descriptive",
            experiment_review({**arms, "B": dict(row, converted=0)}, AT, END),
        )
        self.assertIn(
            "incomplete",
            experiment_review({**arms, "B": dict(row, mature=49)}, AT, END),
        )

    def test_transport_and_revised_offer(self):
        from .events import Event
        from .diagnostics import diagnostics
        from .metrics import Report
        from .issues import findings

        events = [
            Event(
                "message",
                "u",
                AT,
                "m",
                {"domain": "sender.invalid", "receiving_provider": "fixture"},
                "m",
            ),
            Event("deferred", "u", AT, "d", ref="m"),
            Event("deferred", "u", AT, "d2", ref="m"),
            Event("accepted", "u", AT, "a", ref="m"),
            Event("message", "v", AT, "n", ref="n"),
            Event("wait", "u", AT, "w", ref="w", due=AT + timedelta(days=2)),
            Event("buyer_action", "u", AT + timedelta(days=1), "act"),
            Event("paid_offer", "u", AT, "t", ref="t"),
            Event("paid_offer", "u", AT + timedelta(days=2), "t2", ref="t2"),
            Event(
                "signature",
                "u",
                AT + timedelta(days=3),
                "s",
                {"offer_ref": "t2", "type": "pilot"},
                "s",
            ),
        ]
        h = History(END, events)
        grouped = {
            (r["dimension"], r["label"]): dict(r["counts"]) for r in diagnostics(h)
        }
        self.assertEqual(
            grouped["Receiving provider", "fixture"],
            {"submitted": 1, "deferred": 1, "accepted": 1},
        )
        self.assertEqual(grouped["Sending domain", "Unknown"]["transport_unknown"], 1)
        report = Report(h)
        metric = report.metric("P4")
        self.assertEqual((metric["top"], metric["bottom"]), (1, 1))
        self.assertNotIn("wait:w", findings(report))

    def test_register(self):
        from .metrics import Report, RULES
        from .stats import wilson, required

        report = Report(History(AT))
        for code in RULES:
            self.assertEqual(report.metric(code)["id"], code)
        self.assertEqual(required(0, 0.001, 0.9), 2302)
        self.assertEqual([round(x, 1) for x in wilson(9, 30)], [16.7, 47.9])
        self.assertEqual(report.plan["day"], 24)

    def test_financial(self):
        from .metrics import Report

        self.save(
            self.sign(),
            self.sign("implementation", "B", 50000),
            self.row("credit", "C", amount=3000, data={"parent": "B", "prepaid": "A"}),
            self.row(
                "installment",
                "D",
                amount=3000,
                due=AT.isoformat(),
                data={"parent": "A"},
            ),
            self.row("payment", "E", amount=3000, data={"parent": "D"}),
        )
        report = Report(History(AT))
        self.assertEqual(report.ledger.summary["booked"], 50000)
        self.assertEqual(report.metric("V4")["value"], 100)
        self.assertEqual(report.metric("P5")["value"], 100)
        self.assertEqual(report.plan["signatures"], 1)
        self.assertEqual(report.metric("F7")["bottom"], 0)

    def test_late_collection_and_post_sprint_build(self):
        from .metrics import Report

        june = END + timedelta(days=21)
        self.save(
            self.sign(),
            self.row(
                "installment",
                "I",
                amount=3000,
                due=AT.isoformat(),
                data={"parent": "A"},
            ),
            self.row("payment", "P", amount=3000, data={"parent": "I"})
            | {"occurred": (AT + timedelta(days=1)).isoformat()},
        )
        ingest(
            [self.sign("implementation", "B", 50000) | {"occurred": june.isoformat()}],
            "preview",
            june,
        )
        report = Report(History(june))
        self.assertEqual(report.ledger.summary["first_50k"]["reference"], "B")
        first = report.metric("P5")
        self.assertEqual(
            (first["top"], first["settled_due"], first["bottom"]), (0, 1, 1)
        )

    def test_sweep_and_api(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient
        from .issues import sweep
        from .models import Issue

        user = get_user_model().objects.create_user("preview")
        client = APIClient()
        client.force_authenticate(user)
        with self.settings(CALIBRE_PREVIEW_TIME=AT.isoformat()):
            for path in [
                "issues/summary",
                "intelligence/catalog",
                "intelligence/overview",
                "intelligence/metrics/P1",
                "issues",
                "intelligence/companies",
            ]:
                result = client.get("/api/crm/" + path + "/")
                self.assertEqual(result.status_code, 200, result.data)
            path = "/api/crm/measurement-imports/"
            record = {"rows": [self.row("inquiry")]}
            self.assertTrue(client.post(path, record, format="json").data["preview"])
            self.assertFalse(Fact.objects.exists())
            result = client.post(path, {**record, "apply": True}, format="json")
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(Issue.objects.count(), 1)
            sweep(END)
            self.assertEqual(Issue.objects.get().severity, "critical")
            self.save(
                self.row("response", ref="B", data={"human": True})
                | {"reference": "A", "occurred": END.isoformat()}
            )
            sweep(END, True)
            self.assertEqual(Issue.objects.get().state, "resolved")

    def test_all_metrics_with_records(self):
        from .metrics import Report, RULES
        from .events import Event
        from .registry import KINDS

        events = []
        for k in KINDS:
            if k in ("settings", "signature_void"):
                continue
            d = dict(
                result="pass",
                assessment={"passed": True},
                gates={},
                type="implementation",
                outcome="won",
                rate=0.1,
                target=True,
                person="p",
                planned_end=AT.isoformat(),
                parent="A",
                verified=True,
            )
            events.append(Event(k, "u", AT, k, d, "A", AT))
        report = Report(History(END, events))
        for k in RULES:
            with self.subTest(code=k):
                self.assertEqual(report.metric(k, detail=True)["id"], k)

    def test_forecast_horizons_and_objectives(self):
        from .metrics import Report

        plans = [
            dict(
                name=name,
                p=p,
                fee=fee,
                hours=4,
                delay=1,
                cost=100,
                units=10,
                viable=True,
            )
            for name, p, fee in [
                ("Salesforce", 0.04, 50000),
                ("Drupal", 0.15, 8000),
                ("Rescue", 0.2, 5000),
            ]
        ]
        self.save(
            self.row(
                "settings",
                data={
                    "scenarios": {
                        "base": {"p": 0.001, "win": 0.2, "cycle": 40, "changes": plans}
                    }
                },
            )
        )
        r = Report(History(AT))
        sc = r.plan["scenarios"]["base"]
        self.assertEqual(sc["required"], 2302)
        self.assertEqual(sc["changes"][0]["name"], "Rescue")
        self.save(self.row("settings", "B", data={"mode": "growth"}))
        self.assertEqual(
            Report(History(AT)).plan["scenarios"]["base"]["changes"][0]["name"],
            "Salesforce",
        )

    def test_maturity_and_corrections(self):
        from .metrics import Report

        self.save(
            self.row("attempt", "try"),
            self.sign() | {"occurred": (AT + timedelta(days=35)).isoformat()},
        )
        self.assertEqual(Report(History(AT)).metric("P1")["counts"], {"immature": 1})
        r = Report(History(END))
        self.assertEqual(r.metric("P1", 30)["counts"], {"late": 1})
        self.assertEqual(r.metric("P1", 60)["top"], 1)
        self.save(
            self.row("signature_void", "v", data={"parent": "A"})
            | {"occurred": END.isoformat()}
        )
        self.assertEqual(Report(History(END)).plan["signatures"], 0)
        self.assertEqual(Report(History(END - timedelta(days=1))).plan["signatures"], 1)

    def test_sprint_and_reversal(self):
        from .events import Event, START
        from .planning import sprint

        for k in ["rescue", "migration", "pilot", "implementation", "blueprint"]:
            for when, expected in [
                (START, 1),
                (END - timedelta(seconds=1), 1),
                (END, 0),
            ]:
                signed = Event("signature", "u", when, "contract", {"type": k}, "A")
                h = History(
                    END,
                    [Event("attempt", "u", START - timedelta(days=50), "old"), signed],
                )
                self.assertEqual(sprint(h)["signatures"], expected)
                self.assertEqual(len(h.wins), 1)
        self.save(
            self.sign(),
            self.row(
                "installment",
                "D",
                amount=3000,
                due=AT.isoformat(),
                data={"parent": "A"},
            ),
            self.row("payment", "E", amount=3000, data={"parent": "D"}),
            self.row("refund", "F", amount=2500, data={"parent": "E"}),
        )
        from .metrics import Report

        r = Report(History(END))
        self.assertEqual(r.plan["signatures"], 1)
        self.assertEqual(r.ledger.summary["booked"], 500)
        self.assertEqual(r.ledger.summary["collected"], 500)

    def test_statistical_and_commitment_grades(self):
        from .events import Event
        from .metrics import Report

        events = [
            Event(
                "commercial",
                str(i),
                AT,
                str(i),
                dict(result="pass" if i < 9 else "fail"),
            )
            for i in range(30)
        ]
        r = Report(History(AT, events))
        self.assertEqual(
            (r.metric("Q2")["grade"], r.metric("Q2")["confidence"]),
            ("critical", "provisional"),
        )
        self.save(
            self.row("seller_promise", "seller", due=AT.isoformat()),
            self.row("buyer_promise", "buyer", due=AT.isoformat()),
            self.row("fulfilled", "done") | {"reference": "seller"},
        )
        r = Report(History(END))
        self.assertEqual(r.metric("D7")["value"], 100)
        self.assertEqual(r.metric("B2")["value"], 0)

    def test_daylight_saving_response(self):
        from .events import Event
        from .metrics import Report

        before = datetime(2027, 3, 28, 1, 40, tzinfo=ZONE)
        after = datetime(2027, 3, 28, 3, 20, tzinfo=ZONE)
        h = History(
            END,
            [
                Event("inquiry", "u", before, "a", ref="obligation"),
                Event("response", "u", after, "b", {"human": True}, "obligation"),
            ],
        )
        self.assertEqual(Report(h).metric("R5")["top"], 1)

    def test_recovery_and_recurrence(self):
        from .issues import sweep
        from .models import Issue

        self.save(self.row("incident", "mailbox"))
        sweep(AT)
        self.save(
            self.row("recovered", "ok")
            | {
                "reference": "mailbox",
                "occurred": (AT + timedelta(minutes=2)).isoformat(),
            }
        )
        sweep(AT + timedelta(minutes=6))
        sweep(AT + timedelta(minutes=12))
        self.assertEqual(Issue.objects.get().state, "resolved")
        self.save(
            self.row("incident", "again")
            | {
                "reference": "mailbox",
                "occurred": (AT + timedelta(minutes=14)).isoformat(),
            }
        )
        sweep(END)
        self.assertTrue(Issue.objects.get().history.filter(action="reopened").exists())

    def test_rejection_audit(self):
        from .audits import sample, assess
        from gtm.fixtures import row
        from gtm.intake import import_batch
        from .metrics import Report

        import_batch([row("ri-review")], AT, "ri-review")
        self.assertGreater(sample(AT, "operator"), 0)
        self.assertEqual(sample(AT, "operator"), 0)
        case = Fact.objects.get(source="audit", kind="audit_approval")
        assess(
            "operator", AT, dict(id=str(case.pk), result="pass", evidence="Verified")
        )
        self.assertEqual(Report(History(AT)).metric("A2")["top"], 1)


class PreviewChecks(TestCase):
    @override_settings(CALIBRE_PREVIEW_TIME="2026-12-07T16:00:00+00:00")
    def test_crm_replay(self):
        from django.core.management import call_command
        from io import StringIO

        call_command("verify_crm_preview", stdout=StringIO())

    def test_outreach_replay(self):
        from django.core.management import call_command
        from io import StringIO

        call_command("verify_preview", stdout=StringIO())


class ConcurrentEvidenceTests(TransactionTestCase):
    def test_signature_retry(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import connections

        company = Company.objects.create(
            identity_key="retry", name="Retry.invalid", domain="retry.invalid"
        )
        record = dict(
            kind="signature",
            external="duplicate",
            reference="duplicate",
            occurred=AT.isoformat(),
            company=str(company.pk),
            evidence="Reserved simulator",
            amount=3000,
            data=dict(binding=True, type="blueprint"),
        )
        ready = Barrier(2)

        def submit(i):
            try:
                ready.wait(timeout=10)
                return ingest([record], str(i), AT)[0]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, range(2)))
        self.assertEqual(len({row["id"] for row in results}), 1)
        self.assertEqual(sum(bool(row.get("replay")) for row in results), 1)
        self.assertEqual(Fact.objects.filter(kind="signature").count(), 1)
