from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import get_object_or_404
from django.utils.timezone import now
from rest_framework import serializers
from rest_framework.response import Response

from gtm.api import WorkspaceAPI, page_data
from gtm.models import Offer

from .models import ApolloCompany, Candidate, Exclusion, IntakeRun, OfferRoute
from .providers import scope
from .services import CET, OFFERS, TARGET, ReviewConflict, cancel, decide_route, enqueue, run_day, syncable_candidates, target, totals


def run_status(at):
    day = run_day(at)
    current_scope = scope()
    runs = IntakeRun.objects.filter(scope=current_scope)
    run = (runs.filter(state__in=[IntakeRun.State.QUEUED, IntakeRun.State.RUNNING]).first()
           or runs.filter(day=day).order_by("-number").first())
    counts = totals(run) if run else {}
    operations = run.requests if run else None
    pending = syncable_candidates(current_scope)
    saved = ApolloCompany.objects.filter(page__run__scope=current_scope, state=ApolloCompany.State.WAITING)
    queues = {row["page__offer"]: row["count"] for row in saved.values("page__offer").annotate(count=Count("pk"))}
    routes = OfferRoute.objects.filter(verification__scope=current_scope)
    crossovers = dict(routes.filter(state=OfferRoute.State.READY).values_list("destination").annotate(count=Count("pk")))
    manual = dict(routes.filter(candidate__manual=True, candidate__status=Candidate.Status.QUALIFIED).annotate(
        decision_day=TruncDate("decided_at", tzinfo=CET),
    ).filter(decision_day=day).values_list("destination").annotate(count=Count("pk")))
    requests = {row["kind"]: row["count"] for row in operations.values("kind").annotate(count=Count("pk"))} if run else {}
    credits = (operations.filter(kind__in=["theirstack", "apollo_search"]).values("kind").annotate(
        reported=Sum("provider_credits"), estimated=Sum("estimated_credits"),
    ) if run else [])
    return {
        "day": run.day if run else day, "mode": settings.SAAS_MODE, "state": run.state if run else "idle",
        "run_id": run.pk if run else None, "generation": run.generation if run else None,
        "phase": run.phase if run else "", "scheduled": settings.SAAS_SCHEDULE,
        "cancelled": bool(run and run.cancelled_at),
        "manual_review_pending": routes.filter(state=OfferRoute.State.REVIEW).count(),
        "offers": [{"id": offer, "name": Offer(offer).label, "qualified": counts.get(offer, 0),
                    "saved": queues.get(offer, 0), "target": target(run, offer) if run else TARGET,
                    "saved_crossovers": crossovers.get(offer, 0), "manual_qualified": manual.get(offer, 0),
                    "problem": run.problems.get(offer, "") if run else ""} for offer in OFFERS],
        "requests": requests, "retries": operations.filter(retry=True).count() if run else 0,
        "credits": {item["kind"]: {"reported": item["reported"], "estimated": item["estimated"]} for item in credits},
        "provider_problem": run.problems.get("provider", "") if run else "",
        "sync_pending": pending.count(),
        "sync_error": (run.problems.get("sync", "") if run else "")
                      or pending.exclude(sync_error="").values_list("sync_error", flat=True).first() or "",
    }


class CancelRequest(serializers.Serializer):
    run_id = serializers.UUIDField()
    generation = serializers.UUIDField()


class IntakeAPI(WorkspaceAPI):
    def get(self, request):
        return Response(run_status(now()))

    def post(self, request):
        at = now()
        if request.data.get("action") == "cancel":
            form = CancelRequest(data=request.data)
            form.is_valid(raise_exception=True)
            if not cancel(at=at, **form.validated_data):
                return Response({"detail": "That screening run is no longer active."}, status=409)
        else:
            enqueue(at, manual=True)
        return Response(run_status(at), status=202)


class ApolloCandidatesAPI(WorkspaceAPI):
    def get(self, request, candidate_id=None):
        items = ApolloCompany.objects.filter(page__run__scope=scope()).select_related("page__run")
        if candidate_id:
            item = get_object_or_404(items, pk=candidate_id)
            return Response({"company": item.payload, "filters": item.page.filters, "page_problem": item.page.problem,
                             "reason": item.reason})
        page = Paginator(items.order_by("-page__created_at", "position"), 50).get_page(request.query_params.get("page"))
        return Response({"page": page_data(page), "rows": [{
            "id": item.pk, "name": item.company.get("name", ""), "domain": item.company.get("domain", ""),
            "offer": Offer(item.page.offer).label, "fetched_at": item.page.created_at,
            "state": item.get_state_display(), "reason": item.reason,
        } for item in page]})


class ManualReviewAPI(WorkspaceAPI):
    def get(self, request):
        items = OfferRoute.objects.filter(
            verification__scope=scope(), state=OfferRoute.State.REVIEW,
        ).select_related("source__page").order_by("created_at", "pk")
        page = Paginator(items, 50).get_page(request.query_params.get("page"))
        return Response({"page": page_data(page), "rows": [{
            "id": item.pk, "company_name": item.source.company["name"], "domain": item.source.company["domain"],
            "source_offer": item.source.page.offer, "proposed_offer": item.destination,
            "missing_facts": item.missing_facts, "signals": item.evidence["signals"],
            "apollo": {"company": item.source.payload, "filters": item.source.page.filters,
                       "fetched_at": item.source.page.created_at},
        } for item in page]})


class ReviewRequest(serializers.Serializer):
    decision = serializers.ChoiceField(choices=["qualify", "disqualify"])


class ManualReviewDecisionAPI(WorkspaceAPI):
    def post(self, request, route_id):
        form = ReviewRequest(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            route = decide_route(scope(), route_id, form.validated_data["decision"], request.user, now())
        except ReviewConflict as error:
            return Response({"detail": str(error)}, status=409)
        except OfferRoute.DoesNotExist:
            return Response({"detail": "Manual review not found."}, status=404)
        candidate = route.candidate
        return Response({"status": candidate.status, "assigned_offer": candidate.offer if candidate.company_id else None,
                         "company_id": candidate.company_id})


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
