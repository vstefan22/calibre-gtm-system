from django.core.management.base import BaseCommand

from gtm.intake import VERSION, rescreen_existing


class Command(BaseCommand):
    help = "Re-screen stored company evidence using the current preview rules."

    def handle(self, *args, **options):
        rescreen_existing()
        self.stdout.write(f"Screened existing evidence using {VERSION}.")
