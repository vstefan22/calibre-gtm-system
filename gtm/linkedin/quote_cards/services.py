import hashlib
import json
import logging
from datetime import timedelta
from uuid import uuid4

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone

from ..models import Material, QuoteCard, QuoteCardProfile, Voice
from ..providers import dated
from ..services import StaleEdit, append_revision, locked_slot, select_revision
from .hooks import suggestions
from .layout import InputError, clean, header
from .renderer import TEMPLATE, VERSION, avatar_png, render

log = logging.getLogger(__name__)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(profile):
    return dict(name=profile.display_name, handle=profile.handle, avatar=profile.avatar_digest)


def store(path, data):
    return default_storage.save(path, ContentFile(data))


def save_profile(owner, pk, display_name, handle, version, auto_generate=False, avatar=None, remove=False):
    name = clean(display_name)
    handle = "@" + handle.lstrip("@")
    header(name, True)
    header(handle, False)
    if avatar and remove:
        raise InputError("Choose either a new picture or initials.")
    image = avatar_png(avatar) if avatar else None
    with transaction.atomic():
        voice = get_object_or_404(Voice.objects.select_for_update(), owner=owner, pk=pk)
        profile, _ = QuoteCardProfile.objects.get_or_create(voice=voice)
        if profile.version != version:
            raise StaleEdit("Reload the profile before saving.")
        profile.display_name, profile.handle = name, handle
        profile.auto_generate = auto_generate
        if image or remove:
            old = profile.avatar.name
            profile.avatar = store(f"linkedin/avatars/{profile.pk}/{uuid4()}.png", image) if image else ""
            profile.avatar_digest = digest(image) if image else ""
            if old:
                transaction.on_commit(lambda: default_storage.delete(old), robust=True)
        profile.version += 1
        profile.save()
        return profile


def prepare(revision, profile, quote, quote_source):
    identity = snapshot(profile)
    key = digest(json.dumps([TEMPLATE, VERSION, str(profile.pk), identity, quote], sort_keys=True).encode())
    return QuoteCard.objects.get_or_create(
        source_revision=revision,
        render_key=key,
        defaults=dict(
            profile=profile,
            profile_snapshot=identity,
            quote=quote,
            quote_source=quote_source,
            template_key=TEMPLATE,
            template_version=VERSION,
            status="pending" if quote else "needs_input",
        ),
    )[0]


def enqueue(revision):
    if revision.format != "text":
        return
    profile = QuoteCardProfile.objects.filter(voice=revision.voice.voice, auto_generate=True).first()
    if profile:
        # Keep optional preview failures out of weekly release and manual saves.
        try:
            with transaction.atomic():
                picks = suggestions(revision)
                prepare(revision, profile, **(picks[0] if picks else dict(quote="", quote_source="local")))
        except Exception:
            log.exception("Unable to enqueue preview for revision %s", revision.pk)


def verify_profile(card):
    if snapshot(card.profile) != card.profile_snapshot:
        raise StaleEdit("The author profile changed. Generate a new preview.")


def generate(owner, pk, version, revision_id, profile_id, quote, quote_source, template=TEMPLATE):
    with transaction.atomic():
        slot = locked_slot(owner, pk, version)
        if slot.revision_id != revision_id:
            raise StaleEdit("Reload the selected draft.")
        profile = get_object_or_404(QuoteCardProfile, pk=profile_id, voice__owner=owner)
        quote = clean(quote)
        if quote_source == "full":
            quote = clean(slot.revision.copy)
        elif quote_source != "custom" and {"quote": quote, "quote_source": quote_source} not in suggestions(
            slot.revision
        ):
            raise StaleEdit("Select an available suggestion or use a custom quote.")
        card = prepare(slot.revision, profile, quote, quote_source)
    return process(card.pk, manual=True)


def process(pk, manual=False):
    # Claim a short lease. Rendering and file writes happen outside row locks.
    with transaction.atomic():
        card = (
            QuoteCard.objects.select_for_update(of=("self",))
            .select_related("profile", "source_revision")
            .get(pk=pk)
        )
        if card.status == "ready" and card.file and card.file.storage.exists(card.file.name):
            return card
        now = timezone.now()
        if card.status == "pending" and card.next_attempt and card.next_attempt > now:
            return card
        if not manual and (card.status != "pending" or card.attempts >= 3):
            if card.status == "pending":
                card.status, card.error_code = "failed", "timeout"
                card.save()
            return card
        card.attempts += 1
        card.next_attempt = now + timedelta(minutes=2)
        card.status, card.error_code = "pending", ""
        card.save()
    try:
        verify_profile(card)
        identity = card.profile_snapshot
        avatar = None
        if identity["avatar"]:
            try:
                with card.profile.avatar.open("rb") as stream:
                    avatar = stream.read()
            except FileNotFoundError:
                raise InputError("Picture missing. Upload it again or remove it to use initials.") from None
            if digest(avatar) != identity["avatar"]:
                raise InputError("Upload the profile picture again.")
        data = render(identity["name"], identity["handle"], card.quote, avatar)
        if card.digest and digest(data) != card.digest:
            raise InputError("This exact image cannot be recovered. Create a new preview.")
        path = store(f"linkedin/quote-cards/{card.source_revision.post_id.hex}/{card.pk.hex}.png", data)
    except Exception as exc:
        invalid = isinstance(exc, (InputError, StaleEdit))
        if not invalid:
            log.exception("Rendering failed for card %s", pk)
        retry = not manual and not invalid and card.attempts < 3
        QuoteCard.objects.filter(pk=pk, attempts=card.attempts).update(
            status="pending" if retry else "failed",
            error_code="input" if invalid else "render",
            next_attempt=timezone.now() + timedelta(seconds=30) if retry else None,
        )
        if manual:
            if invalid:
                raise
            raise OSError("Render failed") from exc
        return
    with transaction.atomic():
        current = QuoteCard.objects.select_for_update().get(pk=pk)
        if current.attempts == card.attempts:
            current.file, current.digest = path, digest(data)
            current.status, current.next_attempt = "ready", None
            current.save()
            if current.material_id:
                Material.objects.filter(pk=current.material_id).update(file=path)
        return current


def process_pending():
    ids = (
        QuoteCard.objects.filter(status="pending")
        .filter(Q(next_attempt=None) | Q(next_attempt__lte=timezone.now()))
        .order_by("created_at")
        .values_list("pk", flat=True)
    )
    for pk in list(ids[:10]):
        try:
            process(pk)
        except Exception:
            log.exception("Unable to process card %s", pk)


@transaction.atomic
def apply_card(owner, pk, card_id, version, revision_id, confirmed, replace=False):
    slot = locked_slot(owner, pk, version)
    if revision_id != slot.revision_id:
        raise StaleEdit("Reload the selected draft.")
    prior = slot.revision
    card = get_object_or_404(
        QuoteCard.objects.select_for_update().select_related("profile"),
        pk=card_id,
        source_revision=prior,
        profile__voice__owner=owner,
    )
    verify_profile(card)
    if not confirmed or ((prior.asset_ids or prior.format != "text") and not replace):
        raise InputError("Confirm the wording, rights and any attachment replacement.")
    if card.status != "ready" or not card.file or not card.file.storage.exists(card.file.name):
        raise InputError("Generate a preview before applying it.")
    with card.file.open("rb") as stream:
        if digest(stream.read()) != card.digest:
            raise InputError("Preview damaged. Generate a new card.")
    if not card.material_id:
        card.material = Material.objects.create(
            owner=owner,
            kind=Material.Kind.ASSET,
            title=f"Quote card · {card.profile_snapshot['name']}",
            file=card.file.name,
            provenance=f"Confirmed quote card {card.pk}",
            permitted=True,
        )
    card.confirmed_by, card.confirmed_at = owner, timezone.now()
    card.save()
    revision = append_revision(
        prior.post,
        prior.voice,
        prior.copy,
        "image",
        prior.source_ids,
        [str(card.material_id)],
        owner,
        slot.day,
        prior.claim_candidates,
        prior.date_sensitive or dated(card.quote),
        prior.quote_hook,
    )
    select_revision(slot, revision)
    return slot
