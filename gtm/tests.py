from datetime import datetime, timedelta, timezone

from django.db import DatabaseError, transaction
from django.test import TestCase

from .calendar import shift_months

from .fixtures import fit_pass, prebuilt_pass, row
from .intake import VERSION, import_batch, latest_screen, rescreen_existing
from .models import (
    Company, Enrollment, Evidence, ExperimentPair, Message, Offer, OfferAssignment,
    OutboxAction, Reentry, Screening, SimulatedApolloUpdate, SimulatedApolloWrite, Suppression, TouchEvent, WorkItem,
)
from .planning import schedule
from .simulator import SimulatedApollo
from .worker import refresh_events, run_worker

NOW = datetime(2026, 12, 7, 16, tzinfo=timezone.utc)


class IntakeTests(TestCase):
    def test_retired_offer_cannot_dispatch_or_be_reassigned(self):
        import_batch([row("retired", offers={"adobe": {"live": True}})], NOW, "old")
        screen = Screening.objects.get()
        self.assertFalse(screen.results)
        self.assertIn("adobe", screen.evidence.facts["offers"])
        original = OfferAssignment.objects.create(company=screen.company, screening=screen, offer="adobe")
        import_batch([row("retired")], NOW + timedelta(days=1), "again")
        run_worker(NOW + timedelta(days=1))
        self.assertEqual(OfferAssignment.objects.get(), original)
        self.assertEqual(original.get_offer_display(), "Retired offer")
        self.assertFalse(Enrollment.objects.exists())
        self.assertFalse(OutboxAction.objects.exists())

    def test_duplicates_alias_history_and_immutable_assignment(self):
        company = row("original")
        company["aliases"] = ["alias"]
        import_batch([company], NOW, "first")
        import_batch([company], NOW, "first")
        import_batch([company], NOW, "copied")
        self.assertEqual(Evidence.objects.count(), 1)
        self.assertEqual(Screening.objects.count(), 1)
        assigned = OfferAssignment.objects.get()
        alias = {**company, "identity_key": "alias"}
        alias["facts"] = {**company["facts"], "offers": {
            Offer.FIT: dict(named_tool=False), Offer.PREBUILT: prebuilt_pass(),
        }}
        import_batch([alias], NOW + timedelta(days=1), "changed")
        self.assertEqual(Company.objects.count(), 1)
        self.assertEqual(Screening.objects.count(), 2)
        self.assertEqual(OfferAssignment.objects.get().pk, assigned.pk)
        with self.assertRaises(DatabaseError), transaction.atomic():
            OfferAssignment.objects.update(offer=Offer.PREBUILT)

    def test_balanced_pairs_and_odd_remainder(self):
        dual = {Offer.FIT: fit_pass(), Offer.PREBUILT: prebuilt_pass()}
        import_batch([row(f"dual-{index}", offers=dual) for index in range(5)], NOW, "first")
        self.assertEqual(OfferAssignment.objects.filter(offer=Offer.FIT).count(), 2)
        self.assertEqual(OfferAssignment.objects.filter(offer=Offer.PREBUILT).count(), 2)
        self.assertEqual(Company.objects.filter(assignment__isnull=True).count(), 1)
        import_batch([row("dual-last", offers=dual)], NOW, "next")
        for pair in ExperimentPair.objects.all():
            self.assertCountEqual(pair.offerassignment_set.values_list("offer", flat=True), [Offer.FIT, Offer.PREBUILT])
        self.assertEqual(ExperimentPair.objects.count(), 3)

    def test_prebuilt_requires_a_named_product_and_ignores_legacy_workflow_scope(self):
        fit_fail = {Offer.FIT: {"named_tool": False}}
        import_batch([
            row("prebuilt-legacy", offers={**fit_fail, Offer.PREBUILT: {"named_product": True, "in_scope": False}}),
            row("prebuilt-current", offers={**fit_fail, Offer.PREBUILT: prebuilt_pass()}),
            row("prebuilt-unknown", offers={**fit_fail, Offer.PREBUILT: {}}),
        ], NOW, "prebuilt-policy")
        for key in ("prebuilt-legacy", "prebuilt-current"):
            company = Company.objects.get(identity_key=key)
            self.assertEqual(company.assignment.offer, Offer.PREBUILT)
            result = latest_screen(company).results[Offer.PREBUILT]
            self.assertEqual(result["status"], "pass")
            self.assertEqual(set(result["checks"]), {"market", "named_product"})
        self.assertEqual(
            Screening.objects.get(company__identity_key="prebuilt-unknown").results[Offer.PREBUILT]["status"],
            "unknown",
        )

    def test_independent_source_is_no_longer_a_common_screening_check(self):
        dual = {Offer.FIT: fit_pass(), Offer.PREBUILT: prebuilt_pass()}
        unknown = row("missing-source", offers=dual)
        del unknown["facts"]["identity"]
        conflict = row("conflicting-source", offers=dual)
        conflict["facts"]["identity"]["identity"] = "conflict"
        import_batch([unknown, conflict], NOW, "independent-source-policy")

        self.assertCountEqual(OfferAssignment.objects.values_list("offer", flat=True), [Offer.FIT, Offer.PREBUILT])
        for screening in Screening.objects.all():
            for result in screening.results.values():
                self.assertEqual(result["status"], "pass")
                self.assertNotIn("identity", result["checks"])

    def test_rescue_keeps_one_signal_in_review_without_an_independent_source(self):
        rescue = dict(
            product=True, operator=True, footprint=True, owner=True, impact=True,
            failure_dates=[NOW.date().isoformat()], review_coverage="full",
            low_reviews=10, bug_reviews=3, rating=3.7,
        )
        candidate = row("rescue-candidate", offers={Offer.RESCUE: rescue})
        del candidate["facts"]["identity"]
        import_batch([candidate], NOW, "rescue-policy")

        result = Screening.objects.get().results[Offer.RESCUE]
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["checks"]["current"]["status"], "pass")
        self.assertEqual(result["checks"]["persistent"]["status"], "fail")
        self.assertFalse(OfferAssignment.objects.exists())

    def test_re_screen_preserves_earlier_results_and_opening_assignment(self):
        import_batch([row("existing")], NOW, "existing")
        company = Company.objects.get()
        assigned = company.assignment
        prior = company.screenings.get()
        evidence = prior.evidence
        evidence.facts["offers"][Offer.PREBUILT] = {"named_product": True, "in_scope": False}
        evidence.facts["identity"]["identity"] = None
        evidence.save(update_fields=["facts"])
        prior.version = "preview-2"
        prior.results[Offer.PREBUILT]["status"] = "unknown"
        prior.results[Offer.PREBUILT]["checks"]["identity"] = {"status": "unknown"}
        prior.save(update_fields=["version", "results"])

        rescreen_existing()
        rescreen_existing()

        current = latest_screen(company)
        self.assertEqual(current.version, VERSION)
        self.assertEqual(current.results[Offer.PREBUILT]["status"], "pass")
        self.assertNotIn("in_scope", current.results[Offer.PREBUILT]["checks"])
        self.assertNotIn("identity", current.results[Offer.PREBUILT]["checks"])
        self.assertEqual(company.screenings.count(), 2)
        previous = company.screenings.get(version="preview-2").results[Offer.PREBUILT]
        self.assertEqual(previous["status"], "unknown")
        self.assertIn("identity", previous["checks"])
        self.assertEqual(OfferAssignment.objects.get(company=company).pk, assigned.pk)
        self.assertEqual(Evidence.objects.count(), 1)

    def test_drupal_content_not_complexity_and_conflicts_are_screened(self):
        facts = dict(live=True, drupal7=True, organization=True, substantial=True)
        import_batch([
            row("substantial", offers={Offer.DRUPAL: facts}),
            row("personal", offers={Offer.DRUPAL: {**facts, "organization": False}}),
            row("minimal", offers={Offer.DRUPAL: {**facts, "substantial": False}}),
            row("historical", offers={Offer.DRUPAL: {**facts, "drupal7": None}}),
            row("conflict", offers={Offer.DRUPAL: {**facts, "drupal7": "conflict"}}),
        ], NOW, "drupal")
        self.assertEqual(list(OfferAssignment.objects.values_list("company__identity_key", flat=True)), ["substantial"])
        self.assertEqual(Screening.objects.get(company__identity_key="historical").results["drupal"]["status"], "unknown")
        self.assertEqual(Screening.objects.get(company__identity_key="conflict").results["drupal"]["status"], "conflict")


def send(enrollment, at=NOW, kind="sent", revision=1, **details):
    return SimulatedApolloUpdate.objects.create(
        provider_id=f"mail-{enrollment.pk}", revision=revision, enrollment=enrollment,
        kind=kind, occurred_at=at, details=details,
    )


class WorkerTests(TestCase):
    def enrolled(self):
        import_batch([row("studio")], NOW - timedelta(days=1), "studio")
        run_worker(NOW - timedelta(hours=5))
        return Enrollment.objects.get()

    def test_creates_all_63_calls_and_zero_non_us_calls(self):
        uk = row("london", "GB")
        uk["roster"][0]["phone"] = "+12025550101"
        import_batch([row(f"studio-{index}") for index in range(63)] + [uk], NOW - timedelta(days=1), "volume")
        run_worker(NOW - timedelta(hours=5))
        self.assertEqual(Enrollment.objects.filter(state="active").count(), 64)
        for enrollment in Enrollment.objects.all():
            send(enrollment, NOW - timedelta(hours=4))
        run_worker(NOW)
        run_worker(NOW)
        self.assertEqual(WorkItem.objects.filter(channel="call", state="ready").count(), 63)
        self.assertFalse(WorkItem.objects.filter(channel="call", message__enrollment__company__country="GB").exists())
        self.assertEqual(SimulatedApolloWrite.objects.filter(operation="create_task").count(), 63)

    def test_late_reply_to_existing_message_is_processed_once(self):
        enrollment = self.enrolled()
        send(enrollment, NOW - timedelta(hours=4))
        run_worker(NOW)
        item = WorkItem.objects.get()
        original_message = Message.objects.get()
        late = NOW + timedelta(days=20)
        send(enrollment, late, "reply", 2)
        run_worker(late)
        run_worker(late)
        item.refresh_from_db()
        enrollment.refresh_from_db()
        self.assertEqual(Message.objects.get().pk, original_message.pk)
        self.assertEqual(TouchEvent.objects.filter(kind="reply").count(), 1)
        self.assertEqual(item.state, "held")
        self.assertEqual(item.reason, "Reply needs review")
        self.assertEqual(enrollment.state, "stopped")
        self.assertEqual(SimulatedApolloWrite.objects.get(operation="create_task").status, "skipped")

    def test_late_accepted_task_is_skipped_after_opt_out_without_retry(self):
        enrollment = self.enrolled()
        update = send(enrollment, NOW - timedelta(hours=4))
        adapter = SimulatedApollo(delayed_keys=[f"task:{update.provider_id}:call:1"])
        run_worker(NOW, adapter)
        action = OutboxAction.objects.get(operation="create_task")
        self.assertEqual(action.state, "uncertain")
        send(enrollment, NOW, "opt_out", 2, scope="person")
        run_worker(NOW, adapter)
        self.assertEqual(WorkItem.objects.get().state, "held")
        self.assertEqual(OutboxAction.objects.get(pk=action.pk).state, "uncertain")
        SimulatedApolloWrite.objects.filter(operation_key=action.key).update(visible=True)
        run_worker(NOW, adapter)
        action.refresh_from_db()
        self.assertEqual((action.state, action.attempts), ("confirmed", 1))
        self.assertEqual(SimulatedApolloWrite.objects.get(operation_key=action.key).status, "skipped")
        self.assertEqual(Suppression.objects.count(), 1)

    def test_late_accepted_enrollment_is_stopped_after_opt_out(self):
        import_batch([row("studio")], NOW, "studio")
        refresh_events(SimulatedApollo(), NOW)
        schedule(NOW)
        action = OutboxAction.objects.get(operation="enroll")
        adapter = SimulatedApollo(delayed_keys=[action.key])
        run_worker(NOW, adapter)
        send(action.enrollment, NOW, "opt_out", scope="company")
        run_worker(NOW, adapter)
        self.assertEqual(Enrollment.objects.get().state, "stopping")
        SimulatedApolloWrite.objects.filter(operation_key=action.key).update(visible=True)
        run_worker(NOW, adapter)
        self.assertEqual(Enrollment.objects.get().state, "stopped")
        self.assertEqual(SimulatedApolloWrite.objects.get(operation_key=action.key).status, "stopped")
        self.assertEqual(OutboxAction.objects.get(pk=action.pk).attempts, 1)
        self.assertFalse(WorkItem.objects.exists())

    def test_handoff_waits_two_business_days_and_reentry_preserves_suppression(self):
        enrollment = self.enrolled()
        send(enrollment, NOW - timedelta(hours=4))
        send(enrollment, NOW, "complete", 2)
        run_worker(NOW)
        run_worker(NOW + timedelta(days=1))
        self.assertEqual(Enrollment.objects.count(), 1)
        run_worker(NOW + timedelta(days=2))
        second = Enrollment.objects.get(slot__rank=2)
        send(second, NOW + timedelta(days=2), "hard_bounce")
        run_worker(NOW + timedelta(days=2))
        run_worker(NOW + timedelta(days=2))
        executive = Enrollment.objects.get(slot__rank=3)
        sent_at = NOW + timedelta(days=2, hours=1)
        send(executive, sent_at)
        send(executive, sent_at + timedelta(hours=1), "opt_out", 2, scope="person")
        run_worker(sent_at + timedelta(hours=1))
        due = shift_months(sent_at, 3)
        renewed = row("studio")
        renewed["roster"][2]["apollo_id"] = "sim-reimported-executive"
        import_batch([renewed], due - timedelta(days=1), "fresh")
        run_worker(due - timedelta(minutes=1))
        self.assertFalse(Screening.objects.filter(reason="reentry").exists())
        run_worker(due)
        entry = Reentry.objects.get(enrollment=executive)
        self.assertEqual(entry.disposition, "Suppressed for email")
        self.assertEqual(entry.screening.reason, "reentry")
        self.assertFalse(Enrollment.objects.filter(round=2).exists())
        self.assertEqual(OfferAssignment.objects.get().pk, executive.assignment_id)

    def test_fresh_executive_reentry_keeps_the_opening_assignment(self):
        first = self.enrolled()
        first.state = Enrollment.State.FINISHED
        first.save(update_fields=["state"])
        company = first.company
        executive = Enrollment.objects.create(
            company=company, assignment=first.assignment, slot=company.roster.get(rank=3),
            state=Enrollment.State.ACTIVE,
        )
        send(executive, NOW)
        send(executive, NOW + timedelta(hours=1), "complete", revision=2)
        run_worker(NOW + timedelta(hours=1))
        due = shift_months(NOW, 3)
        import_batch([row("studio")], due - timedelta(days=1), "post-pilot")
        run_worker(due)
        run_worker(due)
        next_round = Enrollment.objects.get(round=2)
        self.assertEqual(next_round.assignment_id, first.assignment_id)
        self.assertEqual(next_round.slot_id, executive.slot_id)
        self.assertEqual(next_round.state, Enrollment.State.ACTIVE)
        self.assertEqual(Reentry.objects.get().disposition, "Released")

    def test_partial_pilot_roster_allows_enrollment(self):
        import_batch([row("small", roster_size=2)], NOW, "roster")
        run_worker(NOW)
        self.assertEqual(OfferAssignment.objects.count(), 1)
        self.assertEqual(Enrollment.objects.count(), 1)
