from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from gtm.api import WorkspaceAPI
from gtm.linkedin.models import Brief as LinkedInBrief

from . import handoff, jobs, services
from .contracts import (
    EditInput, FeedbackInput, MeasurementInput, PublicationInput, SettingsInput, SourceInput, Text, VersionInput,
)
from .models import Article, Export, Publication, Run, Source, Suitability


def today():
    return timezone.localdate(services.editorial_now())


def fields(item, names):
    return {name: getattr(item, name) for name in names.split()}


def source_data(source):
    return {
        **fields(source, "id kind title url excerpt locator provenance suitability access permission checked_on expires_on filename alt fixture previous_id"),
        "download": f"/api/blog/sources/{source.pk}/file/" if source.file else "",
        "superseded": source.source_set.exists(),
    }


def run_data(run, *, detail=False):
    data = fields(run, "id stage status provider model error attempts created_at article_id revision_id")
    data["result_article"] = run.output.get("article")
    if detail:
        data["input_version"] = run.inputs.get("prompt_version")
        data["history"] = [fields(step, "number status usage error evidence") for step in run.history.all()]
    return data


def publication_data(item):
    return {
        **fields(item, "id url published_at created_at checklist previous_id export_id"),
        "revision": item.export.revision_id, "number": item.export.revision.number,
        "offer": item.article.brief.offer, "cta": item.export.revision.copy["cta"],
        "destination": item.export.destinations.get(item.export.revision.copy["cta_key"], {}).get("url"),
        "measurements": [fields(entry, "id observed_on metrics attribution evidence notes")
                         for entry in item.measurements.order_by("-observed_on")],
    }


def settings_data(config):
    voice = services.voice_for(config)
    return {
        **fields(config, "version site_ready site_host scheduling cadence_days launch_batch destinations source_ids"),
        **fields(voice, "samples guidance"), "voice_version": voice.number,
        "provider": services.model_for()[0],
    }


def summary(article, config, date):
    brief = article.brief
    live = article.live
    rechecks = (handoff.review_issues(live.export.revision, handoff.latest_review(live.export.revision), date)
                if live else [])
    reviews, production, _ = handoff.readiness(article, config, date)
    run = article.runs.order_by("-created_at").first()
    return {
        **fields(article, "id state reason current_id"),
        "brief": {**services.snapshot_brief(brief), **fields(brief, "id overlap_id linkedin_id version"),
                  "source_ids": list(brief.sources.values_list("pk", flat=True))},
        "title": article.current.copy["title"] if article.current else brief.title,
        "fixture": article.current.fixture if article.current else brief.fixture,
        "live": {"id": live.pk, "url": live.url, "number": live.export.revision.number} if live else None,
        "ready": not production, "review_export": not reviews, "rechecks": rechecks,
        "run": run_data(run) if run else None,
    }


def review_data(review):
    return {
        **fields(review, "id cleared reasons created_at checked_on"),
        "claims": [{**fields(claim, "id wording locator kind finding rationale context evidence_excerpt calculation recheck_on"),
                    "source": source_data(claim.source) if claim.source else None}
                   for claim in review.claims.select_related("source").order_by("created_at")],
    }


class BlogAPI(WorkspaceAPI):
    def handle_exception(self, exc):
        if isinstance(exc, DjangoValidationError):
            return Response({"detail": " ".join(exc.messages)}, status=400)
        if isinstance(exc, services.StaleEdit):
            return Response({"detail": " ".join(str(item) for item in exc.detail)}, status=409)
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


class QueueAPI(BlogAPI):
    def get(self, request):
        config = services.configuration(request.user)
        date = today()
        articles = Article.objects.filter(brief__owner=request.user).select_related(
            "brief", "current", "live__export__revision",
        ).order_by("created_at")
        discover = Run.objects.filter(owner=request.user, stage="mine").order_by("-created_at")[:10]
        return Response({"settings": settings_data(config), "articles": [summary(item, config, date) for item in articles],
                         "discovery": [run_data(item) for item in discover]})

    def post(self, request):
        article = services.add_brief(request.user, request.data)
        return Response({"id": article.pk}, status=201)


class TopicInput(serializers.Serializer):
    note = Text(4500, allow_blank=True, default="")
    urls = serializers.ListField(child=Text(1000), max_length=6, default=list)


class TopicsAPI(BlogAPI):
    def post(self, request):
        data = services.validate(TopicInput, request.data)
        return Response(run_data(jobs.queue_mine(request.user, today(), **data)), status=202)


class LinkedInInput(serializers.Serializer):
    brief = serializers.UUIDField()
    suitability = serializers.ChoiceField(choices=Suitability)


class LinkedInAPI(BlogAPI):
    def get(self, request):
        briefs = LinkedInBrief.objects.filter(batch__owner=request.user).order_by("-created_at")[:100]
        return Response([fields(item, "id angle reader takeaway") for item in briefs])

    def post(self, request):
        data = services.validate(LinkedInInput, request.data)
        article = services.import_linkedin(request.user, data["brief"], data["suitability"])
        return Response({"id": article.pk}, status=201)


class ArticleAPI(BlogAPI):
    def get(self, request, article_id):
        article = get_object_or_404(Article.objects.select_related("brief", "current__voice", "live__export__revision"),
                                    pk=article_id, brief__owner=request.user)
        config = services.configuration(request.user)
        date = today()
        revision_id = request.query_params.get("revision")
        revision = (get_object_or_404(article.revisions.select_related("voice"), pk=revision_id)
                    if revision_id else article.current)
        review, production, destinations = handoff.readiness(article, config, date)
        return Response({
            **summary(article, config, date), "review_issues": review, "production_issues": production,
            "destinations": destinations,
            "revision": {**fields(revision, "id number copy fixture created_at previous_id"),
                         "voice_version": revision.voice.number, "style": revision.inputs.get("style"), "instructions": revision.inputs["voice"]["guidance"],
                         "sources": [source_data(row) for row in services.sources_for(
                             request.user, revision.inputs["selected_sources"],
                         )],
                         "previous_copy": revision.previous.copy if revision.previous else None,
                         "checks": [review_data(item) for item in revision.reviews.order_by("-created_at")],
                         "approval": fields(revision.approval, "id created_at actor_id")
                         if hasattr(revision, "approval") else None} if revision else None,
            "revisions": [fields(item, "id number created_at fixture")
                          for item in article.revisions.order_by("-number")],
            "publications": [publication_data(item) for item in article.publications.select_related(
                "export__revision", "article__brief",
            ).order_by("-created_at")],
            "feedback": [fields(item, "id kind text created_at revision_id")
                         for item in article.feedback.exclude(kind="brief").order_by("-created_at")],
            "runs": [run_data(run) for run in article.runs.order_by("-created_at")[:15]],
        })

    @transaction.atomic
    def post(self, request, article_id):
        article = services.locked_article(request.user, article_id)
        version = services.validate(BriefVersion, request.data)["version"]
        services.update_brief(article, request.user, request.data, version)
        return Response({"id": article.pk})


class BriefVersion(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)


class DraftInput(VersionInput):
    style = serializers.SlugField(required=False, allow_blank=True)
    instruction = Text(2500, allow_blank=True, default="")


class HandoffInput(VersionInput):
    mode = serializers.ChoiceField(choices=["review", "production"])


class ArticleActionAPI(BlogAPI):
    action = ""

    @transaction.atomic
    def post(self, request, article_id):
        article = services.locked_article(request.user, article_id)
        form = {
            "draft": DraftInput, "edit": EditInput, "approval": VersionInput, "feedback": FeedbackInput,
            "export": HandoffInput, "publication": PublicationInput,
        }[self.action]
        data = services.validate(form, request.data)
        date = today()
        expected = data["revision"]
        match self.action:
            case "draft":
                services.guard(article, expected)
                return Response(run_data(jobs.queue_draft(article, request.user, date, data["instruction"], style=data.get("style", ""))), status=202)
            case "edit":
                result = services.edit_article(article, request.user, data, date)
                return Response({"revision": result.pk}, status=201)
            case "approval":
                approval = handoff.approve(article, request.user, expected, date)
                return Response({"id": approval.pk, "revision": approval.revision_id})
            case "feedback":
                result = services.feedback(article, request.user, data, date)
                return Response({"id": result.pk}, status=201)
            case "export":
                result = handoff.build_export(article, request.user, expected, data["mode"], date)
                return Response({"id": result.pk, "download": f"/api/blog/exports/{result.pk}/file/"})
            case "publication":
                return Response(publication_data(handoff.confirm_publication(article, request.user, data, services.editorial_now())))


class MeasurementAPI(BlogAPI):
    def post(self, request, publication_id):
        item = get_object_or_404(Publication, pk=publication_id, article__in=Article.objects.all(), article__brief__owner=request.user)
        data = services.validate(MeasurementInput, request.data)
        entry = handoff.record_measurement(item, request.user, data, today())
        return Response({"id": entry.pk}, status=201)


class ExportAPI(BlogAPI):
    def get(self, request, export_id):
        item = get_object_or_404(Export.objects.select_related("revision"), pk=export_id, revision__article__in=Article.objects.all(),
                                 revision__article__brief__owner=request.user)
        response = HttpResponse(item.contents, content_type="text/markdown; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{item.revision.copy["slug"]}-{item.mode}-v{item.revision.number}.md"'
        response["X-Content-Type-Options"] = "nosniff"
        return response


class RunAPI(BlogAPI):
    def get(self, request, run_id):
        return Response(run_data(get_object_or_404(Run.objects.current(), pk=run_id, owner=request.user), detail=True))

    def post(self, request, run_id):
        return Response(run_data(jobs.retry(request.user, run_id)), status=202)


class SettingsAPI(BlogAPI):
    def get(self, request):
        return Response(settings_data(services.configuration(request.user)))

    def post(self, request):
        data = services.validate(SettingsInput, request.data)
        return Response(settings_data(services.save_settings(request.user, data, today())))


class SourcesAPI(BlogAPI):
    parser_classes = [JSONParser, FormParser, MultiPartParser]

    def get(self, request):
        return Response([source_data(row) for row in Source.objects.filter(owner=request.user).order_by("-created_at")])

    def post(self, request):
        data = services.validate(SourceInput, request.data)
        return Response(source_data(services.add_source(request.user, data, today())), status=201)


class AssetAPI(BlogAPI):
    def get(self, request, source_id):
        item = get_object_or_404(Source, pk=source_id, owner=request.user, kind="asset")
        if not item.file:
            raise Http404
        try:
            stream = item.file.open("rb")
        except FileNotFoundError:
            raise Http404 from None
        response = FileResponse(stream, as_attachment=True, filename=item.filename, content_type="application/octet-stream")
        response["X-Content-Type-Options"] = "nosniff"
        return response


class ShareAPI(BlogAPI):
    def post(self, request, article_id=None, source_id=None):
        data = services.validate(ShareInput, request.data)
        if not data["confirmed"]:
            raise serializers.ValidationError("Confirm that the material may be shared for LinkedIn review.")
        share = services.share_with_linkedin(request.user, today(), article_id=article_id, source_id=source_id)
        return Response({"material": share.material_id}, status=201)


class ShareInput(serializers.Serializer):
    confirmed = serializers.BooleanField()
