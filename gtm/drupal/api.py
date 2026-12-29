import csv
import io
from datetime import date

from django.conf import settings
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.urls import path
from rest_framework import serializers
from rest_framework.response import Response

from gtm.api import WorkspaceAPI
from gtm.clock import now

from . import ai, imports
from . import services as s
from .models import Batch, Config, Release, Review, Usage


class Options(serializers.ModelSerializer):
    concurrency = serializers.IntegerField(min_value=1, max_value=8)
    interval = serializers.IntegerField(min_value=2, max_value=30)
    pages = serializers.IntegerField(min_value=1, max_value=6)

    class Meta:
        model = Config
        fields = (
            "mode",
            "scheduled",
            "paused",
            "concurrency",
            "interval",
            "pages",
            "model",
            "daily",
            "per_import",
        )
        read_only_fields = ("mode", "paused")

    def validate_model(self, value):
        if value and value not in settings.DRUPAL_MODELS:
            raise serializers.ValidationError("Select a configured model")
        return value


def batches():
    return Batch.objects.filter(mode=settings.DRUPAL_MODE).defer("payload")


def today():
    return now().astimezone(ai.CET).date()


class Dashboard(WorkspaceAPI):
    def get(self, request):
        cfg = s.config()
        counts = dict(s.candidates().values_list("status").annotate(n=Count("pk")))
        usage = Usage.objects.filter(day=today(), candidate__batch__mode=cfg.mode)
        paid = Usage.objects.filter(candidate__batch__mode=cfg.mode, state="completed")
        companies = (
            s.candidates()
            .filter(status__in=["qualified", "released"])
            .values("identity")
            .distinct()
            .count()
        )
        return Response(
            dict(
                date=now().date(),
                cost_per_qualified=ai.spent(paid) / 1e6 / companies
                if companies
                else None,
                options=Options(cfg).data,
                models=list(settings.DRUPAL_MODELS),
                counts=counts,
                rows=batches().aggregate(
                    total=Sum("total"), processed=Sum("processed")
                ),
                released=Release.objects.filter(day=today()).count(),
                spend=ai.spent(usage.filter(state="completed")) / 1e6,
                reserved=ai.spent(usage.exclude(state="completed")) / 1e6,
                provider="Simulated"
                if cfg.mode == "simulation"
                else "Configured"
                if cfg.model
                and settings.DRUPAL_KEY
                and settings.DRUPAL_CONTACT
                and cfg.daily
                and cfg.per_import
                else "Setup required",
            )
        )


class Settings(WorkspaceAPI):
    def get(self, request):
        return Response(Options(s.config()).data)

    @transaction.atomic
    def patch(self, request):
        serializer = Options(
            Config.objects.select_for_update().get(pk=s.config().pk),
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    post = patch


class Control(WorkspaceAPI):
    @transaction.atomic
    def post(self, request, release=False):
        cfg = Config.objects.select_for_update().get(pk=s.config().pk)
        action = "release" if release else request.data.get("action")
        if action == "release":
            if today().weekday() > 4 or cfg.paused:
                return Response(
                    {"detail": "Release requires a weekday and active screening."},
                    status=400,
                )
            cfg.requested = today()
        elif action in ("resume", "pause"):
            cfg.paused = action == "pause"
            if not cfg.paused:
                s.candidates().filter(status="budget").update(
                    status="imported", due=None
                )
        elif action in ("cancel", "restart"):
            batch = get_object_or_404(
                batches().select_for_update(),
                id=serializers.UUIDField().run_validation(request.data.get("batch")),
            )
            batch.cancelled = action == "cancel"
            batch.save(update_fields=["cancelled"])
            if batch.cancelled:
                s.candidates().filter(
                    batch=batch, status__in=s.ACTIVE + ["budget"]
                ).update(status="cancelled", lease=None, reason="Import cancelled")
            else:
                s.candidates().filter(batch=batch, status="cancelled").update(
                    status="imported", due=None, reason="Import restarted"
                )
        else:
            return Response({"detail": "Unknown action"}, status=400)
        cfg.save()
        return Response({"action": action}, status=202)


def paginate(query, params):
    page = Paginator(query, 50).get_page(params.get("page", 1))
    return Response(
        dict(
            rows=list(page.object_list),
            total=page.paginator.count,
            page=page.number,
            pages=page.paginator.num_pages,
        )
    )


class Imports(WorkspaceAPI):
    def get(self, request):
        return paginate(
            batches()
            .order_by("-created_at")
            .values("id", "name", "created_at", "total", "processed", "cancelled")
            .annotate(
                errors=Count(
                    "rows", filter=Q(rows__candidate=None) & Q(rows__isnull=False)
                ),
                duplicates=Count("rows", filter=Q(rows__issue="Duplicate")),
            ),
            request.GET,
        )

    def post(self, request, preview=False, paste=False):
        try:
            if paste:
                buf = io.StringIO()
                writer = csv.writer(buf)
                writer.writerow(["website"])
                for line in request.data.get("urls", "").splitlines():
                    if line.strip():
                        writer.writerow([line.strip()])
                data, name = buf.getvalue().encode(), "Pasted websites"
            else:
                file = request.FILES.get("file")
                if not file or file.size > 50 * 1024**2:
                    raise ValueError("Select a CSV file up to 50 MB")
                data, name = file.read(), file.name
            info = imports.inspect(data, request.data.get("column"))
            cfg = s.config()
            if preview:
                estimate = (
                    0
                    if cfg.mode == "simulation"
                    else ai.ceiling(cfg.model) * info["total"] / 1e6
                    if cfg.model
                    else None
                )
                return Response({**info, "maximum": estimate})
            batch = imports.submit(data, name, info)
            return Response({"id": batch.id, "total": batch.total}, status=202)
        except (ValueError, csv.Error, ai.Stop) as exc:
            return Response({"detail": str(exc)}, status=400)


def filtered(params):
    query = s.candidates()
    if params.get("batch"):
        batch_id = serializers.UUIDField().run_validation(params["batch"])
        query = query.filter(
            pk__in=imports.ImportRow.objects.filter(batch_id=batch_id).values(
                "candidate_id"
            )
        )
    for key in ["status", "country"]:
        if params.get(key):
            query = query.filter(**{key: params[key]})
    if params.get("reason"):
        query = query.filter(reason__icontains=params["reason"])
    if params.get("q"):
        query = query.filter(
            Q(name__icontains=params["q"])
            | Q(url__icontains=params["q"])
            | Q(final__icontains=params["q"])
        )
    sort = params.get("sort", "-created_at")
    return query.order_by(
        sort
        if sort.removeprefix("-")
        in ("name", "url", "country", "status", "created_at", "qualified")
        else "-created_at",
        "pk",
    )


FIELDS = (
    "id",
    "url",
    "final",
    "name",
    "country",
    "status",
    "reason",
    "checked",
    "qualified",
    "due",
    "version",
    "batch_id",
)


class Candidates(WorkspaceAPI):
    def get(self, request, pk=None):
        if not pk:
            return paginate(filtered(request.GET).values(*FIELDS), request.GET)
        c = get_object_or_404(s.candidates(), pk=pk)
        assessments = list(
            c.assessment_set.order_by("-created_at").values(
                "id", "model", "prompt", "created_at", "result", "sources"
            )
        )
        for row in assessments:
            row["sources"] = [page["url"] for page in row["sources"]]
        return Response(
            {
                **{k: getattr(c, k) for k in FIELDS},
                "company": Release.objects.filter(candidate=c)
                .values_list("company_id", flat=True)
                .first(),
                "imports": list(
                    c.entries.values("batch__name", "number", "raw", "issue")[:50]
                ),
                "fetches": list(c.fetch_set.order_by("-created_at").values()),
                "decisions": list(c.decision_set.order_by("-created_at").values()),
                "reviews": list(c.review_set.order_by("-created_at").values()),
                "assessments": assessments,
                "usage": list(c.usage_set.order_by("-created_at").values()),
            }
        )


class Actions(WorkspaceAPI):
    @transaction.atomic
    def post(self, request, pk, rescreen=False):
        c = get_object_or_404(s.candidates().select_for_update(of=("self",)), pk=pk)
        data = request.data
        if (
            c.version != data.get("version")
            or c.status in ("screening", "released")
            or batches().filter(pk=c.batch_id, cancelled=True).exists()
        ):
            return Response(
                {"detail": "This record changed or is locked. Refresh the website."},
                status=409,
            )
        action = "rescreen" if rescreen else data.get("action")
        reason = str(data.get("reason", "")).strip()
        evidence = {}
        try:
            if (
                action not in ("correct", "reject", "exclude", "rescreen", "reconcile")
                or not reason
            ):
                raise ValueError("Supply a review action and explanation")
            if action == "correct":
                observed = date.fromisoformat(data.get("observed", ""))
                if not (now() - s.FRESH).date() <= observed <= now().date():
                    raise ValueError("Supply evidence observed within seven days")
                evidence = dict(
                    source=imports.normalize(data.get("source", "")),
                    excerpt=data.get("excerpt", "").strip(),
                    observed=observed.isoformat(),
                )
                if not evidence["excerpt"] or len(evidence["excerpt"]) > 4000:
                    raise ValueError("Supply a supporting excerpt")
                if data.get("documented") is True:
                    evidence["property"] = c.final or c.url
                if data.get("name"):
                    evidence["name"] = data["name"].strip()[:160]
                if data.get("country"):
                    country = data["country"].upper()
                    if country == "UK":
                        country = "GB"
                    if (
                        len(country) != 2
                        or not country.isascii()
                        or not country.isalpha()
                    ):
                        raise ValueError("Supply a two-letter country")
                    evidence["country"] = country
                if len(evidence) == 3:
                    raise ValueError(
                        "Confirm Drupal 7 or supply a corrected organization or country"
                    )
            if action == "reconcile":
                if not c.usage_set.filter(state__in=["uncertain", "reserved"]).update(
                    state="reconciled"
                ):
                    raise ValueError("No unsettled request")
        except (ValueError, TypeError, AttributeError) as exc:
            return Response({"detail": str(exc)}, status=400)
        Review.objects.create(
            candidate=c,
            actor=request.user.get_username(),
            action=action,
            reason=reason,
            evidence=evidence,
        )
        c.due = None
        c.failures = 0
        s.record(
            c,
            {"reject": "rejected", "exclude": "excluded"}.get(action, "imported"),
            reason,
            evidence,
        )
        return Response({"status": c.status}, status=202)


class Export(WorkspaceAPI):
    def get(self, request):
        if request.GET.get("errors"):
            batch = get_object_or_404(
                batches(),
                pk=serializers.UUIDField().run_validation(request.GET["errors"]),
            )
            fields = ("number", "issue", "raw")
            query = batch.rows.exclude(issue="").order_by("number")
        else:
            fields = FIELDS
            query = filtered(request.GET)

        def stream():
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(fields)
            for row in query.values_list(*fields).iterator():
                writer.writerow(
                    [
                        "'" + v
                        if isinstance(v, str)
                        and v.lstrip().startswith(("=", "+", "-", "@"))
                        else v
                        for v in row
                    ]
                )
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate()
            yield buf.getvalue()

        return StreamingHttpResponse(
            stream(),
            content_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=drupal.csv"},
        )


urlpatterns = [
    path("dashboard/", Dashboard.as_view()),
    path("settings/", Settings.as_view()),
    path("imports/", Imports.as_view()),
    path("imports/preview/", Imports.as_view(), {"preview": True}),
    path("websites/", Imports.as_view(), {"paste": True}),
    path("candidates/", Candidates.as_view()),
    path("candidates/<uuid:pk>/", Candidates.as_view()),
    path("candidates/<uuid:pk>/review/", Actions.as_view()),
    path("candidates/<uuid:pk>/rescreen/", Actions.as_view(), {"rescreen": True}),
    path("controls/", Control.as_view()),
    path("release/", Control.as_view(), {"release": True}),
    path("export/", Export.as_view()),
]
