from django.conf import settings
from django.core.paginator import Paginator
from django.utils.timezone import now
from rest_framework.response import Response

from gtm.api import WorkspaceAPI, page_data
from gtm.models import Offer

from .models import Candidate, Exclusion, IntakeRun
from .providers import scope
from .services import OFFERS, TARGET, enqueue, run_day, syncable_candidates, totals


def run_status(at):
    day = run_day(at)
    current_scope = scope()
    run = IntakeRun.objects.filter(scope=current_scope, day=day).first()
    counts = totals(run) if run else {}
    pending = syncable_candidates(current_scope)
    return {
        "day": day, "mode": settings.SAAS_MODE, "state": run.state if run else "idle",
        "scheduled": settings.SAAS_SCHEDULE,
        "offers": [{"id": offer, "name": Offer(offer).label, "qualified": counts.get(offer, 0),
                    "target": TARGET, "problem": run.problems.get(offer, "") if run else ""} for offer in OFFERS],
        "provider_problem": run.problems.get("provider", "") if run else "",
        "sync_pending": pending.count(),
        "sync_error": (run.problems.get("sync", "") if run else "")
                      or pending.exclude(sync_error="").values_list("sync_error", flat=True).first() or "",
    }


class IntakeAPI(WorkspaceAPI):
    def get(self, request):
        return Response(run_status(now()))

    def post(self, request):
        at = now()
        enqueue(at, manual=True)
        return Response(run_status(at), status=202)


class ScreeningLogAPI(WorkspaceAPI):
    excluded = False

    def get(self, request):
        if self.excluded:
            rows = Exclusion.objects.filter(run__scope=scope())
        else:
            rows = Candidate.objects.filter(scope=scope(), status__in=[Candidate.Status.REVIEW, Candidate.Status.REJECTED])
        page = Paginator(rows.order_by("-created_at", "pk").values("name", "reason"), 50).get_page(
            request.query_params.get("page"),
        )
        return Response({"page": page_data(page), "rows": list(page)})
