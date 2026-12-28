from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.response import Response

from ..api import EditorialAPI, slot_summary, validated
from ..models import QuoteCard, QuoteCardProfile, Slot
from .hooks import suggestions
from .layout import InputError
from .renderer import TEMPLATE
from .services import apply_card, generate, save_profile, process, snapshot


class CardAPI(EditorialAPI):
    def handle_exception(self, exc):
        if isinstance(exc, InputError):
            return Response({"detail": str(exc)}, status=400)
        if isinstance(exc, OSError):
            return Response({"detail": "Card storage or rendering unavailable. Retry generation."}, status=503)
        return super().handle_exception(exc)


class ProfileInput(serializers.Serializer):
    version = serializers.IntegerField(min_value=0)
    display_name = serializers.CharField(max_length=100)
    handle = serializers.RegexField(r"^@?[A-Za-z0-9_.-]{1,63}$")
    avatar = serializers.FileField(required=False)
    remove = serializers.BooleanField(default=False)
    auto_generate = serializers.BooleanField(default=False)


class RevisionInput(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    revision_id = serializers.UUIDField()


class CardInput(RevisionInput):
    profile_id = serializers.UUIDField()
    quote = serializers.CharField(max_length=3000)
    quote_source = serializers.ChoiceField(choices=["full", "custom", "local", "writer"])
    template = serializers.ChoiceField(choices=[TEMPLATE], default=TEMPLATE)


class ApplyInput(RevisionInput):
    confirmed = serializers.BooleanField()
    replace = serializers.BooleanField(default=False)


def profile_data(profile):
    return dict(
        id=profile.pk,
        voice_id=profile.voice_id,
        display_name=profile.display_name,
        handle=profile.handle,
        auto_generate=profile.auto_generate,
        version=profile.version,
        avatar=f"/api/linkedin/quote-profiles/{profile.pk}/avatar/?v={profile.version}"
        if profile.avatar
        else None,
    )


def card_data(card):
    url = f"/api/linkedin/quote-cards/{card.pk}/image/"
    ready = card.status == "ready" and card.file and card.file.storage.exists(card.file.name)
    return dict(
        id=card.pk,
        profile_id=card.profile_id,
        quote=card.quote,
        quote_source=card.quote_source,
        name=card.profile_snapshot["name"],
        handle=card.profile_snapshot["handle"],
        template=card.template_key,
        width=1600,
        height=1600,
        applied=bool(card.material_id),
        stale=snapshot(card.profile) != card.profile_snapshot,
        status="failed" if card.status == "ready" and not ready else card.status,
        preview_url=url if ready else None,
        download_url=url + "?download=1" if ready else None,
    )


class Profiles(CardAPI):
    def get(self, request):
        return Response([profile_data(p) for p in QuoteCardProfile.objects.filter(voice__owner=request.user)])


class ProfileEdit(CardAPI):
    def post(self, request, pk):
        return Response(profile_data(save_profile(request.user, pk, **validated(ProfileInput, request.data))))


class Cards(CardAPI):
    def get(self, request, pk):
        slot = get_object_or_404(Slot, pk=pk, batch__owner=request.user)
        revision = slot.revision
        if not revision:
            raise Http404
        history = (
            QuoteCard.objects.select_related("profile")
            .filter(source_revision__post=revision.post)
            .order_by("-created_at")
        )
        attached = history.filter(material_id__in=revision.asset_ids).first()
        previews = history.filter(source_revision=revision)
        return Response(
            dict(
                revision_id=revision.pk,
                suggestions=suggestions(revision),
                attached=card_data(attached) if attached else None,
                previews=[card_data(c) for c in previews[:10]],
                history=[card_data(c) for c in history.exclude(source_revision=revision)[:20]],
            )
        )

    def post(self, request, pk):
        return Response(card_data(generate(request.user, pk, **validated(CardInput, request.data))))


class Apply(CardAPI):
    def post(self, request, pk, card_id):
        return Response(slot_summary(apply_card(request.user, pk, card_id, **validated(ApplyInput, request.data))))


class Repair(CardAPI):
    def post(self, request, pk):
        card = get_object_or_404(QuoteCard, pk=pk, material__owner=request.user, digest__gt="")
        return Response(card_data(process(card.pk, manual=True)))


class PrivateImage(CardAPI):
    avatar = False

    def get(self, request, pk):
        if self.avatar:
            file = get_object_or_404(QuoteCardProfile, pk=pk, voice__owner=request.user).avatar
        else:
            file = get_object_or_404(
                QuoteCard, pk=pk, source_revision__post__brief__batch__owner=request.user, status="ready"
            ).file
        if not file:
            raise Http404
        try:
            stream = file.open("rb")
        except FileNotFoundError:
            raise Http404 from None
        return FileResponse(
            stream,
            content_type="image/png",
            filename=f"quote-{pk}.png",
            as_attachment=request.GET.get("download") == "1",
            headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
        )
