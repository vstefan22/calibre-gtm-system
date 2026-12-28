from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from django.core.exceptions import ValidationError
from django.http import FileResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from rest_framework import serializers
from rest_framework.response import Response

from gtm.api import WorkspaceAPI
from gtm.clock import now

from . import chatgpt
from .jobs import LIVE_LEASE, RETRY_DELAY, queue_week, stop_week
from .models import Batch, EditorialSettings, Feedback, Material, QuoteCard, Review, Revision, ScheduleConfirmation, Slot, Voice
from .providers import ProviderUnavailable
from .services import (
    FORMATS, StaleEdit, add_direction, confirm_preference, cutoff_for, eligible, latest_voice,
    material_rows, next_monday, open_week, save_draft, save_voice, slot_action,
)


def validated(form, data):
    parsed = form(data=data)
    parsed.is_valid(raise_exception=True)
    return dict(parsed.validated_data)


class EditorialAPI(WorkspaceAPI):
    def handle_exception(self, exc):
        if isinstance(exc, ProviderUnavailable):
            return Response({"detail": str(exc)}, status=503)
        if isinstance(exc, ValidationError):
            return Response({"detail": "; ".join(exc.messages)}, status=409 if isinstance(exc, StaleEdit) else 400)
        return super().handle_exception(exc)


class WeekInput(serializers.Serializer):
    style = serializers.SlugField(required=False, allow_blank=True)
    monday = serializers.DateField(required=False)
    voice_id = serializers.UUIDField(required=False)
    action = serializers.ChoiceField(choices=["open", "run", "stop"], required=False, default="run")


class SlotInput(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    action = serializers.ChoiceField(choices=["review", "request_changes", "approve", "schedule", "swap", "replace", "feedback"])
    text = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    revision_id = serializers.UUIDField(required=False)
    other_id = serializers.UUIDField(required=False)
    other_version = serializers.IntegerField(min_value=1, required=False)


class DraftInput(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    copy = serializers.CharField(max_length=3000)
    format = serializers.ChoiceField(choices=FORMATS)
    source_ids = serializers.ListField(child=serializers.UUIDField(), max_length=20, default=list)
    asset_ids = serializers.ListField(child=serializers.UUIDField(), max_length=12, default=list)
    angle = serializers.CharField(max_length=220, allow_blank=True, required=False)
    voice_id = serializers.UUIDField(required=False)


class VoiceInput(serializers.Serializer):
    label = serializers.CharField(max_length=100)
    reference_url = serializers.URLField(max_length=500, allow_blank=True, default="")
    samples = serializers.ListField(child=serializers.CharField(max_length=6000), max_length=12, default=list)
    preferences = serializers.ListField(child=serializers.CharField(max_length=500), max_length=30, default=list)
    expected = serializers.UUIDField(required=False)

    def validate_reference_url(self, value):
        if value:
            parts = urlsplit(value)
            if parts.scheme != "https" or parts.hostname not in {"www.linkedin.com", "linkedin.com"} or not parts.path.startswith("/in/"):
                raise serializers.ValidationError("Provide a LinkedIn profile URL.")
        return value


class PreferenceInput(serializers.Serializer):
    expected = serializers.UUIDField()
    text = serializers.CharField(max_length=500)
    suggestion = serializers.UUIDField(required=False)


class DirectionInput(serializers.Serializer):
    text = serializers.CharField(max_length=2000)


class CutoffInput(serializers.Serializer):
    cutoff = serializers.TimeField(allow_null=True, input_formats=["%H:%M"])


class MaterialInput(serializers.ModelSerializer):
    class Meta:
        model = Material
        fields = ("kind", "title", "excerpt", "url", "provenance", "retrieved_on", "permitted", "author_confirmed", "file")
        extra_kwargs = {"excerpt": {"max_length": 30000}}

    def validate(self, data):
        upload = data.get("file")
        kind = data["kind"]
        if kind == Material.Kind.ASSET:
            if not upload or upload.size > 10 * 1024 * 1024:
                raise serializers.ValidationError("Upload an image or PDF of up to 10 MB.")
            prefix = upload.read(8)
            upload.seek(0)
            formats = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".pdf": b"%PDF-"}
            signature = formats.get(Path(upload.name).suffix.lower())
            if not signature or not prefix.startswith(signature):
                raise serializers.ValidationError("Choose a PNG, JPEG or PDF file.")
        elif upload or not (data.get("excerpt") or data.get("url")):
            raise serializers.ValidationError("Provide pasted material or a source URL.")
        if data.get("author_confirmed") and kind not in {Material.Kind.NOTE, Material.Kind.TRANSCRIPT, Material.Kind.CASE}:
            raise serializers.ValidationError("Use the author's own input to confirm a first-person detail.")
        return data


def material_brief(material):
    file = material.file
    return {"generated": hasattr(material, "quotecard"), "id": str(material.pk), "kind": material.kind, "title": material.title, "excerpt": material.excerpt,
            "url": material.url, "provenance": material.provenance, "retrieved_on": material.retrieved_on,
            "access": material.access, "permitted": material.permitted, "author_confirmed": material.author_confirmed,
            "download": f"/api/linkedin/materials/{material.pk}/file/" if file and file.storage.exists(file.name) else None}


def voice_data(voice):
    version = latest_voice(voice)
    suggestions = list(Feedback.objects.filter(
        voice=voice, actor=voice.owner, kind="voice_suggestion", decision="suggested",
    ).order_by("-created_at").values("id", "text", "revision_id")[:20])
    return {"id": str(voice.pk), "label": voice.label, "default": voice.default, "version": str(version.pk),
            "number": version.number, "reference_url": version.reference_url, "samples": version.samples,
            "preferences": version.preferences, "reference_status": "unverified" if version.reference_url else "not provided",
            "suggestions": suggestions}


def revision_data(revision):
    return {"id": str(revision.pk), "copy": revision.copy, "number": revision.number,
            "voice": revision.voice.voice.label, "voice_id": str(revision.voice.voice_id), "voice_version": revision.voice.number, "style": revision.style, "instructions": revision.voice.preferences,
            "angle": revision.post.brief.angle, "format": revision.format, "created_at": revision.created_at,
            "date_sensitive": revision.date_sensitive, "target_date": revision.target_date}


def slot_summary(slot):
    revision = slot.revision
    last = slot.confirmations.order_by("-created_at").first()
    same = bool(last and last.revision_id == slot.revision_id and last.day == slot.day)
    ready = slot.state == "ready" and eligible(revision, slot.day)
    state = "blocked" if slot.state == "ready" and not ready else slot.state
    approved = bool(revision and slot.approved_id == revision.pk)
    reason = "The publication date or required assets need review." if state != slot.state else slot.reason
    card_status = None
    if revision:
        if revision.asset_ids and QuoteCard.objects.filter(material_id__in=revision.asset_ids).exists():
            card_status = "attached"
        else:
            card_status = revision.cards.order_by("-created_at").values_list("status", flat=True).first()
    return {"card_status": card_status, "id": str(slot.pk), "day": slot.day, "version": slot.version, "state": state, "reason": reason,
            "approved": approved, "scheduling": "scheduled" if same else "update_needed" if last else "unconfirmed",
            "can_copy": approved and ready, "revision": revision_data(revision) if revision else None}


def worker_delayed(run):
    limits = {"queued": timedelta(seconds=30), "running": LIVE_LEASE,
              "retry": RETRY_DELAY + timedelta(seconds=30)}
    return run.status in limits and timezone.now() - run.updated_at >= limits[run.status]


def run_data(run):
    if not run:
        return None
    return {"worker_delayed": worker_delayed(run), "provider": run.provider, "stage": run.stage, "status": run.status, "error": run.error,
            "updated_at": run.updated_at, "voice_version": run.voice.number, "has_styles": bool(run.inputs.get("styles")),
            "feedback_used": run.inputs["directions"],
            "steps": list(run.steps.order_by("created_at").values(
                "stage", "item", "attempts", "status", "finished_at", "attempted_at", "error", "output",
            ))}


class WeekAPI(EditorialAPI):
    def get(self, request):
        provider = chatgpt.selected_provider(request.user)
        at = now() if provider == "fixture" else timezone.now()
        options = validated(WeekInput, request.query_params)
        monday = options.get("monday", next_monday(at))
        if monday.weekday() != 0:
            raise ValidationError("Choose a Monday for the week.")
        batch = Batch.objects.filter(owner=request.user, monday=monday).first()
        cutoff, provisional = cutoff_for(request.user, monday)
        if batch:
            slots = [slot_summary(slot) for slot in batch.slots.select_related(
                "revision__post__brief", "revision__voice__voice",
            ).order_by("day")]
        else:
            slots = [{"id": None, "day": monday + timedelta(days=index), "state": "empty", "approved": False,
                      "reason": "Open the week to add a draft.", "scheduling": "unconfirmed", "revision": None}
                     for index in range(7)]
        held = []
        if batch:
            for brief in batch.briefs.filter(status="rejected").order_by("created_at")[:9]:
                revision = brief.post.revisions.order_by("-number").first() if hasattr(brief, "post") else None
                review = getattr(revision, "review", None)
                held.append({"id": str(brief.pk), "angle": brief.angle, "gaps": brief.gaps,
                             "revision": revision_data(revision) if revision else None,
                             "reason": review.rationale if review else "The brief still needs author input."})
        run = getattr(batch, "run", None)
        return Response({
            "monday": monday, "current": next_monday(at) - timedelta(days=7), "upcoming": next_monday(at), "cutoff": cutoff.isoformat(), "provisional": provisional,
            "cutoff_setting": None if provisional else cutoff.strftime("%H:%M"),
            "released_at": batch.released_at if batch else None, "slots": slots,
            "ready": sum(slot["state"] == "ready" for slot in slots),
            "run": run_data(run), "provider": provider,
            "held": held,
            "weeks": list(Batch.objects.filter(owner=request.user).order_by("-monday").values_list("monday", flat=True)),
        })

    def post(self, request):
        options = validated(WeekInput, request.data)
        provider = chatgpt.selected_provider(request.user)
        at = now() if provider == "fixture" else timezone.now()
        monday = options.get("monday", next_monday(at))
        if options["action"] == "stop":
            stop_week(request.user, monday)
        elif options["action"] == "open":
            open_week(request.user, monday)
        else:
            queue_week(request.user, monday, voice_id=options.get("voice_id"), style=options.get("style", ""), manual=True)
        return Response({"monday": monday, "action": options["action"]}, status=202)


class SlotAPI(EditorialAPI):
    def get(self, request, pk):
        slot = get_object_or_404(Slot, pk=pk, batch__owner=request.user)
        summary = slot_summary(slot)
        revision = slot.revision
        review = Review.objects.filter(revision=revision).first() if revision else None
        backups = Revision.objects.filter(
            post__brief__batch__owner=request.user, post__brief__evergreen=True, review__decision="ready",
            selected_slots__isnull=True,
        ).exclude(pk__in=ScheduleConfirmation.objects.filter(slot__batch__owner=request.user).values("revision_id"))
        backups = backups.select_related("post__brief", "voice__voice").order_by("-created_at")[:30]
        slot_history = Feedback.objects.filter(slot=slot).exclude(revision=None).values("revision_id")
        history = Revision.objects.filter(pk__in=slot_history)
        if revision:
            history = history | revision.post.revisions.all()
        return Response({
            **summary,
            "brief": {"reader": revision.post.brief.reader, "takeaway": revision.post.brief.takeaway,
                      "tags": revision.post.brief.tags, "gaps": revision.post.brief.gaps} if revision else None,
            "sources": [material_brief(item) for item in material_rows(request.user, revision.source_ids)] if revision else [],
            "assets": [material_brief(item) for item in material_rows(request.user, revision.asset_ids)] if revision else [],
            "review": {"decision": review.decision, "rationale": review.rationale, "checked_at": review.created_at,
                       "claims": list(review.claims.values("text", "start", "end", "kind", "source_id", "finding", "rationale"))}
            if review else None,
            "history": [revision_data(item) for item in history.select_related("post__brief", "voice__voice").order_by("-created_at")[:30]],
            "confirmations": [{"day": item.day, "confirmed_at": item.created_at, "revision": revision_data(item.revision)}
                              for item in slot.confirmations.select_related("revision__post__brief", "revision__voice__voice").order_by("-created_at")],
            "feedback": list(Feedback.objects.filter(slot=slot, actor=request.user).order_by("-created_at").values(
                "text", "kind", "decision", "revision_id", "created_at",
            )[:30]),
            "backups": [revision_data(item) for item in backups if eligible(item, slot.day)],
        })

    def post(self, request, pk):
        data = validated(SlotInput, request.data)
        result = slot_action(request.user, pk, data.pop("version"), data.pop("action"), **data)
        return Response(slot_summary(result))


class DraftAPI(EditorialAPI):
    def post(self, request, pk):
        data = validated(DraftInput, request.data)
        data["source_ids"] = list(map(str, data["source_ids"]))
        data["asset_ids"] = list(map(str, data["asset_ids"]))
        slot = save_draft(request.user, pk, data.pop("version"), **data)
        return Response(slot_summary(slot), status=201)


class VoiceAPI(EditorialAPI):
    def get(self, request):
        return Response([voice_data(voice) for voice in Voice.objects.filter(owner=request.user).order_by("-default", "label")])

    def post(self, request, pk=None):
        version = save_voice(request.user, pk=pk, **validated(VoiceInput, request.data))
        return Response(voice_data(version.voice), status=200 if pk else 201)


class PreferenceAPI(EditorialAPI):
    def post(self, request, pk):
        voice = get_object_or_404(Voice, owner=request.user, pk=pk)
        result = confirm_preference(request.user, voice, **validated(PreferenceInput, request.data))
        return Response(voice_data(result.voice))


class MaterialsAPI(EditorialAPI):
    def get(self, request):
        queryset = Material.objects.select_related("quotecard").filter(owner=request.user, quotecard__isnull=True).order_by("-created_at")[:100]
        return Response([material_brief(item) for item in queryset])

    def post(self, request):
        form = MaterialInput(data=request.data)
        form.is_valid(raise_exception=True)
        available = bool(form.validated_data.get("excerpt") or form.validated_data.get("file"))
        material = form.save(owner=request.user, access="available" if available else "unverified")
        return Response(material_brief(material), status=201)


class AssetAPI(EditorialAPI):
    def get(self, request, pk):
        item = get_object_or_404(Material, owner=request.user, pk=pk, kind=Material.Kind.ASSET)
        if not item.file or not item.file.storage.exists(item.file.name):
            from django.http import Http404
            raise Http404
        response = FileResponse(item.file.open("rb"), as_attachment=True, filename=Path(item.file.name).name)
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "private, no-store"
        return response


class DirectionAPI(EditorialAPI):
    def post(self, request, monday):
        batch = get_object_or_404(Batch, owner=request.user, monday=serializers.DateField().run_validation(monday))
        feedback = add_direction(request.user, batch, **validated(DirectionInput, request.data))
        return Response({"id": feedback.pk}, status=201)


class CutoffAPI(EditorialAPI):
    def post(self, request):
        data = validated(CutoffInput, request.data)
        EditorialSettings.objects.update_or_create(owner=request.user, defaults=data)
        return Response(data)


class ChatGPTInput(serializers.Serializer):
    action = serializers.ChoiceField(("connect", "enable", "disable", "disconnect"))
    subscription_only = serializers.BooleanField(required=False, default=False)
    surface = serializers.ChoiceField(("linkedin", "blog"), required=False, default="linkedin")


class ChatGPTAPI(EditorialAPI):
    def get(self, request):
        surface = serializers.ChoiceField(("linkedin", "blog")).run_validation(request.query_params.get("surface", "linkedin"))
        response = Response(chatgpt.connection(request.user, surface=surface))
        response["Cache-Control"] = "no-store"
        return response

    def post(self, request):
        options = validated(ChatGPTInput, request.data)
        if options["action"] == "connect":
            response = Response({"authorization_url": chatgpt.begin(request, surface=options["surface"])})
            response["Cache-Control"] = "no-store"
            return response
        if options["action"] == "enable" and not options["subscription_only"]:
            raise ValidationError("Confirm that credits are disabled before enabling ChatGPT.")
        chatgpt.configure(request.user, options["action"], surface=options["surface"])
        return Response(status=204)


@never_cache
@require_GET
def chatgpt_callback(request):
    surface = chatgpt.return_surface(request)
    try:
        chatgpt.complete(request)
    except ProviderUnavailable:
        result = "error"
    else:
        result = "connected"
    response = HttpResponseRedirect(f"/{surface}/?chatgpt={result}")
    response["Referrer-Policy"] = "no-referrer"
    return response
