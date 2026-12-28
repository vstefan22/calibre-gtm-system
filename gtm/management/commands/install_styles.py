from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from gtm.styles import install, catalog


class Command(BaseCommand):
    help = "Import the verified writing library for one operator."

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, username, **options):
        owner = get_user_model().objects.get(username=username)
        install(owner)
        for channel in ("linkedin", "blog"):
            self.stdout.write(f"{channel} · {len(catalog(owner, channel))} enabled profiles")
