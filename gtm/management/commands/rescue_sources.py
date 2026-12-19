import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from gtm.rescue.api import EvidenceInput
from gtm.rescue.catalog import import_snapshot
from gtm.rescue.jobs import benchmark, drain
from gtm.rescue.models import Candidate
from gtm.rescue.providers import PROVIDERS, key_for
from gtm.rescue.services import update_evidence


class Command(BaseCommand):
    help = "Load approved Rescue evidence, import catalog seeds, or run the search benchmark."

    def add_arguments(self, parser):
        choices = parser.add_mutually_exclusive_group(required=True)
        choices.add_argument("--benchmark", action="store_true")
        choices.add_argument("--catalog", nargs=2, metavar=("PLATFORM", "FILE"))
        choices.add_argument("--evidence", nargs=2, metavar=("CANDIDATE", "FILE"))

    def handle(self, *args, **options):
        if options["catalog"]:
            platform, path = options["catalog"]
            if platform not in ("ios", "android"):
                raise CommandError("Use ios or android.")
            if not settings.RESCUE_LIVE:
                raise CommandError("Live catalog seeds require read-only Rescue commissioning.")
            self.stdout.write(f"Imported {import_snapshot(path, platform)} catalog records.")
        elif options["evidence"]:
            candidate, path = options["evidence"]
            form = EvidenceInput(data=json.loads(Path(path).read_text(encoding="utf-8")))
            if not form.is_valid():
                raise CommandError(str(form.errors))
            facts = dict(form.data)
            reports = list(form.validated_data.get("reports", []))
            facts.pop("reports", None)
            product_url = facts.pop("product_url", "")
            result = update_evidence(candidate, facts, reports, timezone.now(), product_url=product_url)
            self.stdout.write(f"{result.name} · {result.status}")
        else:
            if settings.RESCUE_LIVE and any(not key_for(provider) for provider in PROVIDERS):
                raise CommandError("Live benchmarking requires both approved free search credentials.")
            runs = benchmark(timezone.now())
            drain(timezone.now(), benchmarking=True, limit=100)
            discovered = []
            for run in runs:
                run.refresh_from_db()
                candidates = Candidate.objects.filter(hits__run=run).distinct()
                products = set(candidates.values_list("pk", flat=True))
                discovered.append(products)
                qualified = candidates.filter(status="recurring").values("company_id").distinct().count()
                calls = run.attempts.count() if settings.RESCUE_LIVE else run.cursor
                ratio = round(calls / qualified, 2) if qualified else None
                self.stdout.write(json.dumps({"provider": run.provider, "status": run.status, "searches": calls,
                                              "products": len(products), "qualified": qualified,
                                              "searches_per_qualification": ratio}))
            self.stdout.write(json.dumps({"overlap": len(discovered[0] & discovered[1])}))
