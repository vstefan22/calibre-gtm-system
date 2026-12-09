from time import sleep

from django.core.management.base import BaseCommand

from gtm.clock import now
from gtm.linkedin.jobs import drain as drain_editorial
from gtm.worker import run_worker


class Command(BaseCommand):
    help = "Process simulated Apollo work or ChatGPT editorial jobs."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Run every five seconds until stopped.")
        parser.add_argument("--editorial", action="store_true", help="Process only ChatGPT editorial jobs.")

    def handle(self, *args, **options):
        while True:
            if options["editorial"]:
                drain_editorial(now(), live=True)
            else:
                run_worker(now())
            if not options["loop"]:
                self.stdout.write("Completed worker cycle.")
                return
            sleep(5)
