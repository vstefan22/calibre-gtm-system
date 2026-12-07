from time import sleep

from django.core.management.base import BaseCommand

from gtm.clock import now
from gtm.worker import run_worker


class Command(BaseCommand):
    help = "Reconcile and dispatch simulated Apollo work."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Run every five seconds until stopped.")

    def handle(self, *args, **options):
        while True:
            run_worker(now())
            if not options["loop"]:
                self.stdout.write("Completed simulated Apollo worker cycle.")
                return
            sleep(5)
