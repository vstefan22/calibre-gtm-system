from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from gtm.clock import now
from gtm.fixtures import demo_rows
from gtm.intake import import_batch
from gtm.models import Enrollment, SimulatedApolloUpdate, SourceRun, WorkItem
from gtm.worker import run_worker


class Command(BaseCommand):
    help = "Load synthetic screening, routing and Apollo activity, then print a local sign-in URL."

    def handle(self, *args, **options):
        at = now()
        # The documented clock puts all US tasks inside Monday's New York window.
        import_batch(demo_rows(), at - timedelta(days=1), "calibre-preview")
        run_worker(at)
        enrollments = Enrollment.objects.filter(round=1, slot__rank=1).select_related("company")
        for enrollment in enrollments:
            key = enrollment.company.identity_key
            SimulatedApolloUpdate.objects.get_or_create(
                provider_id=f"sim-email-{key}", revision=1,
                defaults={"enrollment": enrollment, "kind": "sent", "occurred_at": at - timedelta(hours=4)},
            )
        run_worker(at)
        enrollment = enrollments.get(company__identity_key="reply-hold")
        SimulatedApolloUpdate.objects.get_or_create(
            provider_id="sim-email-reply-hold", revision=2,
            defaults={"enrollment": enrollment, "kind": "reply", "occurred_at": at - timedelta(minutes=5)},
        )
        run_worker(at)
        work = WorkItem.objects.filter(channel="call", state="ready").count()
        operator, created = get_user_model().objects.get_or_create(username="preview")
        if created:
            password = uuid4().hex
            operator.set_password(password)
            operator.save(update_fields=["password"])
            self.stdout.write(f"Local sign-in at http://127.0.0.1:8000/login/ with preview / {password}")
        self.stdout.write(f"Loaded {SourceRun.objects.get(key='calibre-preview').row_count} synthetic companies. {work} calls ready.")
