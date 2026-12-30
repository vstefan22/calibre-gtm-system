from time import sleep

from django.core.management.base import BaseCommand
from django.utils import timezone

from gtm.blog.jobs import drain as drain_blog
from gtm.blog.services import editorial_now, model_for
from gtm.clock import now
from gtm.linkedin.jobs import drain as drain_editorial
from gtm.networking.services import drain as drain_networking
from gtm.rescue.jobs import drain as drain_rescue
from gtm.saas.services import drain as drain_saas
from gtm.worker import run_worker


class Command(BaseCommand):
    help = "Process simulated Apollo or provider-specific background work."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Run every five seconds until stopped.")
        parser.add_argument("--ownership", action="store_true", help="Only process queued public ownership research.")
        providers = parser.add_mutually_exclusive_group()
        providers.add_argument("--contacts", action="store_true", help="Process reserved simulated contact records only.")
        providers.add_argument("--measurement", action="store_true", help="Evaluate commercial evidence only, without dispatch.")
        providers.add_argument("--drupal", action="store_true", help="Screen Drupal websites and release qualified inventory.")
        providers.add_argument("--saas", action="store_true", help="Process only Apollo company screening.")
        providers.add_argument("--rescue", action="store_true", help="Process only Software Rescue discovery.")
        providers.add_argument("--blog", action="store_true", help="Process only Blog editorial jobs.")
        providers.add_argument("--networking", action="store_true", help="Process only networking discovery jobs.")
        providers.add_argument("--editorial", action="store_true", help="Process only ChatGPT editorial jobs.")

    def handle(self, *args, **options):
        while True:
            if options["contacts"]:
                from gtm.contacts.services import drain
                drain(now())
            elif options["drupal"]:
                from gtm.drupal.services import drain
                drain()
            elif options["measurement"]:
                from gtm.measurement.issues import sweep
                sweep(now(), force=not options["loop"])
            elif options["ownership"]:
                from django.conf import settings
                from gtm.saas.ownership.worker import drain
                if settings.SAAS_OWNERSHIP_MODE in {"comparison","enforced"}:
                    drain(settings.SAAS_OWNERSHIP_MODE)
            elif options["rescue"]:
                drain_rescue(timezone.now())
            elif options["saas"]:
                drain_saas()
            elif options["blog"]:
                drain_blog(editorial_now(), provider=model_for()[0])
            elif options["editorial"]:
                drain_editorial(now(), live=True)
            elif options["networking"]:
                drain_networking(now())
            else:
                run_worker(now())
                from gtm.measurement.issues import sweep
                sweep(now())
            if not options["loop"]:
                self.stdout.write("Completed worker cycle.")
                return
            sleep(5)
