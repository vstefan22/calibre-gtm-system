from time import sleep

from django.core.management.base import BaseCommand
from django.utils import timezone

from gtm.blog.jobs import drain as drain_blog
from gtm.blog.services import editorial_now, model_for
from gtm.clock import now
from gtm.linkedin.jobs import drain as drain_editorial
from gtm.networking.services import drain as drain_networking
from gtm.rescue.jobs import drain as drain_rescue
from gtm.worker import run_worker


class Command(BaseCommand):
    help = "Process simulated Apollo or provider-specific background work."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Run every five seconds until stopped.")
        providers = parser.add_mutually_exclusive_group()
        providers.add_argument("--rescue", action="store_true", help="Process only Software Rescue discovery.")
        providers.add_argument("--blog", action="store_true", help="Process only Blog editorial jobs.")
        providers.add_argument("--networking", action="store_true", help="Process only networking discovery jobs.")
        providers.add_argument("--editorial", action="store_true", help="Process only ChatGPT editorial jobs.")

    def handle(self, *args, **options):
        while True:
            if options["rescue"]:
                drain_rescue(timezone.now())
            elif options["blog"]:
                drain_blog(editorial_now(), provider=model_for()[0])
            elif options["editorial"]:
                drain_editorial(now(), live=True)
            elif options["networking"]:
                drain_networking(now())
            else:
                run_worker(now())
            if not options["loop"]:
                self.stdout.write("Completed worker cycle.")
                return
            sleep(5)
