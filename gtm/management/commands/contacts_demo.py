from datetime import timedelta
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from gtm.clock import now
from gtm.contacts.models import SimulatedPerson, Discovery
from gtm.contacts.services import drain
from gtm.fixtures import row, fit_pass
from gtm.intake import import_batch
from gtm.models import Company, Enrollment, WorkItem, OutboxAction


def samples(at, count):
    for n in range(count):
        lane = n % 4
        cases = [
            (
                {"fit": fit_pass(), "prebuilt": {"named_product": False}},
                "CFO",
                "COO",
                "IT Director",
            ),
            (
                {
                    "prebuilt": {"named_product": True},
                    "fit": dict.fromkeys(fit_pass(), False),
                },
                "COO",
                "CFO",
                "IT Director",
            ),
            (
                {
                    "drupal": dict(
                        live=True, drupal7=True, organization=True, substantial=True
                    )
                },
                "Digital Director",
                "Executive Director",
                "IT Director",
            ),
            (
                {
                    "rescue": dict(
                        product=True,
                        operator=True,
                        footprint=True,
                        owner=True,
                        impact=True,
                        rating=3,
                        low_reviews=20,
                        bug_reviews=12,
                        review_coverage="full",
                        failure_dates=[
                            (at - timedelta(days=d)).date().isoformat()
                            for d in (12, 23)
                        ],
                    )
                },
                "CTO",
                "Head of Product",
                "CEO",
            ),
        ]
        offers, *titles = cases[lane]
        r = row(
            f"contacts-demo-{n:03}",
            country="US" if lane != 2 else "GB",
            offers=offers,
            roster_size=0,
        )
        r["facts"].update(
            [
                {"function": "sales"},
                {"software": "Monday.com"},
                {"structure": "nonprofit"},
                {"problem": "crash"},
            ][lane]
        )
        for i, title in enumerate(titles):
            name = ("Alex Morgan", "Jamie Parker", "Taylor Reed")[i]
            yield (
                r,
                SimulatedPerson(
                    person=f"sim-contacts-{n}-{i}",
                    name=name,
                    domain=r["domain"],
                    title=title,
                    zone="America/New_York",
                    observed=at,
                    email=f"buyer{i}@" + r["domain"] if n % 5 or i else "",
                    phone=f"+120255501{n % 100:02}" if lane != 2 else "",
                    evidence=dict(
                        employer=r["domain"],
                        name=name,
                        title=title,
                        source=r["url"],
                        excerpt=f"{name} is the current {title}.",
                        confidence="confirmed",
                    ),
                ),
            )


class Command(BaseCommand):
    help = "Seed four offers and run the simulated buyer worker in an empty preview database."

    def add_arguments(self, parser):
        parser.add_argument("--count", type=int, default=100)

    @transaction.atomic
    def handle(self, count, **kwargs):
        if Company.objects.exists() or not 1 <= count <= 100:
            raise CommandError("Use an empty PostgreSQL preview with 1–100 companies.")
        at = now()
        data = list(samples(at, count))
        import_batch([r for r, _ in data[::3]], at, "contacts-demo")
        SimulatedPerson.objects.bulk_create([p for _, p in data])
        drain(at, count)
        if Discovery.objects.filter(ready=True).count() != count or any(
            m.objects.exists() for m in [Enrollment, WorkItem, OutboxAction]
        ):
            raise CommandError("Preview readiness or isolation failed.")
        self.stdout.write(
            f"{count} ready companies. Zero enrollments, tasks or outbound operations."
        )
