from urllib.parse import urlsplit

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Case, IntegerField, Q, Value, When
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response

from gtm.api import WorkspaceAPI

from .models import Candidate, Report
from .services import browser_url, update_evidence

QUEUES = {
    "recurring": "Recurring problem", "historical": "Historical instability",
    "needs_evidence": "Needs evidence", "rejected": "Rejected",
}


class PublicURL(serializers.URLField):
    def __init__(self, **kwargs):
        super().__init__(max_length=500, **kwargs)

    def to_internal_value(self, value):
        value = super().to_internal_value(value)
        if not browser_url(value):
            raise serializers.ValidationError("Use a valid HTTPS source URL.")
        return value


class Sourced(serializers.Serializer):
    source = PublicURL()
    evidence = serializers.CharField(max_length=1000)


class Publisher(Sourced):
    domain = serializers.CharField(max_length=253)
    name = serializers.CharField(max_length=160)
    country = serializers.RegexField(r"^[A-Z]{2}$")
    independent = serializers.BooleanField(allow_null=True)
    employees = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    small_founder_led = serializers.CharField(max_length=600, required=False, allow_blank=True)

    def validate_domain(self, value):
        validated = PublicURL().run_validation(f"https://{value}")
        host = urlsplit(validated).hostname
        if validated != f"https://{host}":
            raise serializers.ValidationError("Enter a normalized company domain without a path or port.")
        return host.removeprefix("www.")


class Buyer(Sourced):
    name = serializers.CharField(max_length=120)
    role = serializers.ChoiceField(["Founder", "CTO", "Product lead"])


class Commercial(Sourced):
    kind = serializers.ChoiceField(["paying_customers", "paid_transactions", "paid_contract"])


class Fix(serializers.Serializer):
    failure = serializers.CharField(max_length=200)
    source = PublicURL()
    released = serializers.DateField(allow_null=True, required=False)


class ReportInput(serializers.ModelSerializer):
    url = PublicURL()
    kind = serializers.ChoiceField(["review", "issue"])
    published = serializers.DateField()

    class Meta:
        model = Report
        fields = ["source", "external_id", "author", "published", "url", "kind", "rating",
                  "excerpt", "vendor_response", "failure", "consequence", "technical"]

    def validate(self, attrs):
        if attrs["published"] > timezone.localdate():
            raise serializers.ValidationError("The report date cannot be in the future.")
        if attrs.get("technical") is True and not attrs.get("excerpt"):
            raise serializers.ValidationError("Include the passage describing the technical problem.")
        return attrs


class EvidenceInput(serializers.Serializer):
    product_url = PublicURL(required=False)
    publisher = Publisher(required=False, allow_null=True)
    active = Sourced(required=False, allow_null=True)
    commercial = Commercial(required=False, allow_null=True)
    buyer = Buyer(required=False, allow_null=True)
    shopify = serializers.BooleanField(required=False, allow_null=True)
    active_users = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    engineering = Sourced(required=False, allow_null=True)
    fixes = Fix(many=True, required=False, max_length=100)
    reports = ReportInput(many=True, required=False, max_length=1000)


def row(candidate):
    return {"id": candidate.pk, "name": candidate.name, "url": candidate.url,
            "company_id": candidate.company_id, "company": candidate.company.name if candidate.company else "",
            "status": candidate.status, "checked_on": candidate.checked_on}


class QueueAPI(WorkspaceAPI):
    def get(self, request):
        queue = serializers.ChoiceField(choices=QUEUES).run_validation(request.query_params.get("queue", "recurring"))
        rows = Candidate.objects.filter(fixture=not settings.RESCUE_LIVE).select_related("company")
        if queue == "historical":
            rows = rows.exclude(company__rescue_candidates__status="recurring")
        rows = rows.filter(status=queue)
        if query := request.query_params.get("q", "").strip()[:250]:
            rows = rows.filter(Q(name__icontains=query) | Q(company__name__icontains=query))
        rows = rows.annotate(priority=Case(
            When(facts__active_users__gte=100, facts__active_users__lte=10000, then=Value(0)),
            When(facts__engineering__source__isnull=False, then=Value(1)), default=Value(2), output_field=IntegerField(),
        ))
        selected = []
        seen = set()
        for candidate in rows.order_by("priority", "-checked_on", "name", "pk").iterator():
            key = candidate.company_id or candidate.pk
            if key not in seen:
                selected.append(candidate)
                seen.add(key)
        page = Paginator(selected, 40).get_page(request.query_params.get("page"))
        return Response({"rows": [row(candidate) for candidate in page], "historical_enabled": bool(settings.RESCUE_HISTORY_SOURCES),
                         "page": {"number": page.number, "pages": page.paginator.num_pages, "count": page.paginator.count}})


class EvidenceAPI(WorkspaceAPI):
    def get(self, request, candidate_id):
        candidate = get_object_or_404(Candidate.objects.select_related("company"), pk=candidate_id, fixture=not settings.RESCUE_LIVE)
        return Response({
            **row(candidate), "facts": candidate.facts,
            "discovery": list(candidate.hits.order_by("-created_at").values_list("url", flat=True).distinct()[:30]),
            "reports": ReportInput(candidate.reports.order_by("-published"), many=True).data,
            "history": list(candidate.decisions.order_by("-created_at").values("checked_on", "status", "details")[:20]),
            "related": [row(item) for item in candidate.company.rescue_candidates.exclude(pk=candidate.pk).select_related("company")]
            if candidate.company_id else [],
        })

    def post(self, request, candidate_id):
        get_object_or_404(Candidate, pk=candidate_id, fixture=not settings.RESCUE_LIVE)
        if not isinstance(request.data, dict) or request.data.keys() - EvidenceInput().fields.keys():
            raise serializers.ValidationError("The file contains unsupported evidence fields.")
        form = EvidenceInput(data=request.data)
        form.is_valid(raise_exception=True)
        facts = dict(form.validated_data)
        reports = facts.pop("reports", [])
        if "fixes" in facts:
            facts["fixes"] = [{**fix, "released": fix["released"].isoformat() if fix.get("released") else None}
                             for fix in facts["fixes"]]
        product_url = facts.pop("product_url", "")
        result = update_evidence(candidate_id, facts, reports, timezone.now(), product_url=product_url)
        return Response(row(result))
