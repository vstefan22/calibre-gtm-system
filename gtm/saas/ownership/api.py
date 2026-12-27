from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.urls import path
from .decisions import RULE
from rest_framework import serializers
from rest_framework.response import Response
from gtm.api import WorkspaceAPI, page_data
from ..models import OwnershipCheck
from ..providers import scope, safe_domain
from ..services import ReviewConflict
from .services import display_mode, review, summary, failures


class Action(serializers.Serializer):
    action = serializers.ChoiceField(choices=["release", "keep", "disqualify", "correct_parent", "recheck"])
    note = serializers.CharField(min_length=8, max_length=1000)
    key = serializers.UUIDField()
    version = serializers.IntegerField(min_value=1)
    parent = serializers.CharField(required=False, max_length=240, allow_blank=True)
    domain = serializers.CharField(required=False, max_length=253, allow_blank=True)

    def validate(self, data):
        if data["action"] == "correct_parent" and (not data.get("parent") or not safe_domain(data.get("domain", ""))):
            raise serializers.ValidationError("Provide the corrected name and domain.")
        data["domain"] = safe_domain(data.get("domain", ""))
        return data


def entry(job):
    return dict(
        id=job.pk,
        created_at=job.created_at,
        claim=job.claim,
        reason=job.reason,
        state=job.state,
        version=job.version,
        cycle=job.cycle,
        relationship=job.relationship,
        finding=job.finding,
        due=job.due,
        expires=job.expires,
        attempts=job.attempts,
        mode=job.mode,
        rule=job.rule,
    )


class Summary(WorkspaceAPI):
    def get(self, request):
        return Response(summary())


class Queue(WorkspaceAPI):
    def get(self, request, pk=None):
        jobs = OwnershipCheck.objects.filter(scope=scope(), mode=display_mode(), rule=RULE)
        if pk:
            job = get_object_or_404(jobs, pk=pk)
            return Response(
                {
                    **entry(job),
                    "observations": list(
                        job.observations.values(
                            "source_id", "source__page__offer", "source__payload", "original_state", "original_reason"
                        )
                    ),
                    "evidence": list(job.evidence.order_by("-created_at").values()),
                    "requests": list(job.requests.order_by("-created_at").values()),
                    "reviews": list(
                        job.reviews.order_by("-created_at").values(
                            "created_at", "actor_id", "action", "note", "previous", "parent", "domain"
                        )
                    ),
                }
            )
        params = request.query_params
        q = params.get("q", "").strip()[:253]
        if q:
            jobs = jobs.filter(
                Q(claim__name__icontains=q) | Q(claim__domain__icontains=q) | Q(claim__parent__icontains=q)
            )
        for key, field in (
            ("offer", "observations__source__page__offer"),
            ("relationship", "relationship"),
            ("state", "state"),
        ):
            if params.get(key):
                jobs = jobs.filter(**{field: params[key]})
        if params.get("date"):
            date = serializers.DateField().run_validation(params["date"])
            jobs = jobs.filter(created_at__date=date)
        if params.get("decision") in ("manual", "automatic"):
            jobs = jobs.filter(reviews__isnull=params["decision"] == "automatic")
        if params.get("failed") == "1":
            jobs = jobs.filter(pk__in=failures())
        page = Paginator(jobs.distinct().order_by("-created_at", "pk"), 40).get_page(params.get("page"))
        return Response({"rows": [entry(j) for j in page], "page": page_data(page), **summary()})


class Decision(WorkspaceAPI):
    def post(self, request, pk, recheck=False):
        form = Action(data={**request.data, **({"action": "recheck"} if recheck else {})})
        form.is_valid(raise_exception=True)
        try:
            return Response(entry(review(pk, request.user, **form.validated_data)))
        except OwnershipCheck.DoesNotExist:
            return Response(status=404)
        except ReviewConflict as e:
            return Response({"detail": str(e)}, status=409)


urlpatterns = [
    path("", Queue.as_view()),
    path("summary/", Summary.as_view()),
    path("<uuid:pk>/", Queue.as_view()),
    path("<uuid:pk>/review/", Decision.as_view()),
    path("<uuid:pk>/recheck/", Decision.as_view(), {"recheck": True}),
]
