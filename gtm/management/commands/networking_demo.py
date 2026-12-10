from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from gtm.clock import now
from gtm.networking.models import NetworkingSettings
from gtm.networking.providers import FixtureProvider, provider_name
from gtm.networking.services import config_for, default_week, drain, queue


class Command(BaseCommand):
    help = "Prepare a synthetic Networking week with midweek travel and a recoverable online failure."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="preview")

    def handle(self, *args, **options):
        if provider_name() != "fixture":
            raise CommandError("The networking demo requires the fixture provider.")
        owner = get_user_model().objects.filter(username=options["username"], is_active=True).first()
        if not owner:
            raise CommandError("Create the synthetic operator with manage.py demo first.")
        with transaction.atomic():
            config = NetworkingSettings.objects.select_for_update().get(pk=config_for(owner).pk)
            config.country, config.city, config.zone = "NL", "Maastricht", "Europe/Amsterdam"
            config.save(update_fields=["country", "city", "zone"])
            week = default_week(config)
            start, end = week + timedelta(days=2), week + timedelta(days=6)
            matching = config.travel.filter(start=start, end=end, country="BA", city="Banja Luka",
                                            zone="Europe/Sarajevo", uncertain=False)
            if config.travel.filter(start__lte=end, end__gte=start).exclude(pk__in=matching).exists():
                raise CommandError("This week overlaps existing travel. Use an isolated preview database.")
            if not matching.exists():
                config.travel.create(start=start, end=end, country="BA", city="Banja Luka", zone="Europe/Sarajevo")
        run = queue(config.pk, week)
        drain(now(), schedule=False)
        run.refresh_from_db()
        if run.status != "success":
            raise CommandError("The fixture run did not finish. Drain queued work and retry.")
        failed = queue(config.pk, week)
        drain(now(), adapter=FixtureProvider(fail_online=True), schedule=False)
        failed.refresh_from_db()
        if failed.status != "partial":
            raise CommandError("The fixture partial run did not finish.")
        self.stdout.write(f"Networking week {week}: Maastricht, Banja Luka, and earlier online results. Use Retry search to recover.")
