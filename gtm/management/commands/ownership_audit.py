from gtm.saas.ownership.decisions import RULE
from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
from gtm.saas.ownership.queue import historical
from gtm.saas.ownership.worker import drain
from gtm.saas.models import OwnershipCheck
from gtm.saas.providers import scope
from django.db.models import Count


class Command(BaseCommand):
    help = "Compare historical ownership claims using free public sources. Never runs intake or synchronization."

    def add_arguments(self, parser):
        parser.add_argument("--queue", action="store_true")
        parser.add_argument("--replay-cache", action="store_true")
        parser.add_argument("--report")
        parser.add_argument("--reference")
        parser.add_argument("--research", action="store_true")

    def handle(self, **options):
        if settings.SAAS_OWNERSHIP_MODE != "comparison":
            raise CommandError("Set CALIBRE_SAAS_OWNERSHIP_MODE=comparison for this command only")
        if options["queue"]:
            historical()
        if options["research"]:
            drain("comparison", all_due=True)
        checks = OwnershipCheck.objects.filter(mode="comparison", scope=scope(), rule=RULE)
        if options["replay_cache"]:
            from gtm.saas.ownership.worker import replay_cached

            for pk in checks.filter(cycle=1).values_list("pk", flat=True):
                replay_cached(pk)
        self.stdout.write(str(list(checks.values("state").annotate(n=Count("pk")))))
        if options["report"]:
            from gtm.saas.ownership.report import report

            report(checks, options["report"], options["reference"])
