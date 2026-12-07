from datetime import datetime, timedelta, timezone

from django.core.management.base import BaseCommand, CommandError

from gtm.calendar import shift_months
from gtm.fixtures import fit_pass, prebuilt_pass, row
from gtm.intake import import_batch
from gtm.models import (
    Company, Enrollment, Evidence, ExperimentPair, Message, Offer, OfferAssignment,
    OutboxAction, Reentry, Screening, SimulatedApolloUpdate, SimulatedApolloWrite,
    SourceRun, Suppression, TouchEvent, WorkItem,
)
from gtm.planning import schedule
from gtm.simulator import SimulatedApollo
from gtm.worker import refresh_events, run_worker


AT = datetime(2026, 12, 7, 16, tzinfo=timezone.utc)


def require(condition, explanation):
    if not condition:
        raise CommandError(explanation)


def add_update(enrollment, kind, occurred_at, revision=1, **details):
    return SimulatedApolloUpdate.objects.create(
        provider_id=f"verification-{enrollment.pk}", revision=revision, enrollment=enrollment,
        kind=kind, occurred_at=occurred_at, details=details,
    )


class Command(BaseCommand):
    help = "Independently replay synthetic preview acceptance cases in a fresh, migrated PostgreSQL database."

    def handle(self, *args, **options):
        if Company.objects.exists() or SourceRun.objects.exists():
            raise CommandError("Use a fresh migrated database. This replay leaves synthetic audit records.")
        self.routing()
        self.calls_and_reply()
        self.late_enrollment()
        self.reentry()

    def routing(self):
        both = {Offer.FIT: fit_pass(), Offer.PREBUILT: prebuilt_pass()}
        rows = [row(f"verify-overlap-{index}", offers=both, roster_size=2) for index in range(5)]
        import_batch(rows, AT, "verification-overlap")
        import_batch(rows, AT, "verification-overlap")
        import_batch(rows, AT, "verification-overlap-copy")
        require(Company.objects.count() == Evidence.objects.count() == Screening.objects.count() == 5,
                "Duplicate import changed identity, evidence or screening counts.")
        before = dict(OfferAssignment.objects.values_list("company_id", "offer"))
        require(len(before) == 4 and ExperimentPair.objects.count() == 2, "Expected two pairs and one waiting company.")
        changed = row(rows[0]["identity_key"], roster_size=2)
        import_batch([changed, row("verify-overlap-last", offers=both, roster_size=2)], AT + timedelta(hours=1),
                     "verification-routing-refresh")
        after = dict(OfferAssignment.objects.values_list("company_id", "offer"))
        require(all(after.get(company) == offer for company, offer in before.items()), "An opening offer changed.")
        require(ExperimentPair.objects.count() == 3, "The odd remainder did not form a new pair.")
        for pair in ExperimentPair.objects.all():
            require(set(pair.offerassignment_set.values_list("offer", flat=True)) == {Offer.FIT, Offer.PREBUILT},
                    "A SaaS pair did not allocate one of each offer.")
        self.stdout.write("PASS duplicate import and permanent 50/50 allocation across three pairs")

    def calls_and_reply(self):
        uk = row("verify-uk", "GB")
        uk["roster"][0]["phone"] = "+12025550101"
        rows = [row(f"verify-us-{index:02d}") for index in range(63)] + [uk]
        import_batch(rows, AT - timedelta(days=1), "verification-calls")
        run_worker(AT - timedelta(hours=5))
        enrollments = Enrollment.objects.filter(company__identity_key__in=[entry["identity_key"] for entry in rows])
        require(enrollments.count() == 64, "Expected 64 actual simulated enrollments.")
        for enrollment in enrollments:
            add_update(enrollment, "sent", AT - timedelta(hours=4))
        run_worker(AT)
        run_worker(AT)
        tasks = WorkItem.objects.filter(channel="call", state="ready")
        require(tasks.count() == 63 and SimulatedApolloWrite.objects.filter(operation="create_task").count() == 63,
                "Expected 63 ready calls and 63 unique simulated writes.")
        require(not WorkItem.objects.filter(channel="call", message__enrollment__company__country="GB").exists(),
                "UK account with Email 1 and an Apollo phone incorrectly received a call.")
        self.stdout.write("PASS exactly 63 US call tasks and zero UK call tasks")
        enrollment = enrollments.get(company__identity_key="verify-us-00")
        item = tasks.get(message__enrollment=enrollment)
        original = item.message
        late = AT + timedelta(days=8)
        add_update(enrollment, "reply", late, revision=2)
        run_worker(late)
        run_worker(late)
        item.refresh_from_db()
        require(item.state == "held" and item.reason == "Reply needs review", "Late reply did not hold the call.")
        require(Message.objects.get(provider_id=original.provider_id).pk == original.pk
                and TouchEvent.objects.filter(message=original, kind="reply").count() == 1,
                "Late reply failed to update the existing message exactly once.")
        require(SimulatedApolloWrite.objects.get(operation="create_task", remote_id=item.remote_id).status == "skipped",
                "Held call was not skipped in the simulator.")
        self.stdout.write("PASS a late revision held and remotely skipped its existing call")

    def late_enrollment(self):
        later = AT + timedelta(days=9)
        import_batch([row("verify-late")], later, "verification-late-enrollment")
        refresh_events(SimulatedApollo(), later)
        schedule(later)
        action = OutboxAction.objects.get(enrollment__company__identity_key="verify-late", operation="enroll")
        adapter = SimulatedApollo(delayed_keys=[action.key])
        run_worker(later, adapter)
        action.refresh_from_db()
        require(action.state == "uncertain", "Expected an accepted write with hidden readback.")
        add_update(action.enrollment, "opt_out", later, scope="company")
        run_worker(later, adapter)
        require(Enrollment.objects.get(pk=action.enrollment_id).state == "stopping",
                "Opt-out did not hold the unresolved enrollment.")
        SimulatedApolloWrite.objects.filter(operation_key=action.key).update(visible=True)
        run_worker(later, adapter)
        action.refresh_from_db()
        require((action.state, action.attempts) == ("confirmed", 1), "Original enrollment was blindly retried.")
        require(SimulatedApolloWrite.objects.get(operation_key=action.key).status == "stopped",
                "Late accepted enrollment was not stopped.")
        self.stdout.write("PASS late accepted enrollment stopped after opt-out with one dispatch attempt")

    def reentry(self):
        key = "verify-return"
        fixture = row(key)
        # This verified founder owns the initial workflow and can occupy the first slot.
        fixture["roster"][0]["executive"] = True
        fixture["roster"][0]["role"] = "Founder and workflow owner"
        later = AT + timedelta(days=10)
        import_batch([fixture], later, "verification-executive")
        run_worker(later)
        enrollment = Enrollment.objects.get(company__identity_key=key)
        require(enrollment.slot.executive, "The original buyer was not the founder.")
        sent_at = later + timedelta(hours=1)
        add_update(enrollment, "sent", sent_at)
        add_update(enrollment, "opt_out", sent_at + timedelta(minutes=5), revision=2, scope="person")
        run_worker(sent_at + timedelta(minutes=5))
        due = shift_months(sent_at, 3)
        fixture["roster"][0]["apollo_id"] = "sim-verify-return-refreshed"
        import_batch([fixture], due - timedelta(days=1), "verification-executive-refresh")
        run_worker(due - timedelta(minutes=1))
        require(not Screening.objects.filter(company=enrollment.company, reason="reentry").exists(),
                "The executive was screened before the three-month boundary.")
        run_worker(due)
        entry = Reentry.objects.get(enrollment=enrollment)
        require(entry.due_at == due and entry.screening.reason == "reentry" and entry.disposition == "Suppressed for email",
                "The due re-screen did not preserve the opt-out.")
        require(Suppression.objects.filter(scope="person", key=enrollment.slot.contact.person_key).exists()
                and not Enrollment.objects.filter(company=enrollment.company, round=2).exists()
                and OfferAssignment.objects.get(company=enrollment.company).pk == enrollment.assignment_id,
                "Re-entry changed the opt-out, created outreach or replaced the opening offer.")
        self.stdout.write("PASS three-calendar-month re-screen preserves suppression after an Apollo ID change")
