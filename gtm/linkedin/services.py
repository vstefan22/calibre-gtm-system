from datetime import datetime, time, timedelta
from pathlib import Path
from uuid import UUID
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404

from .models import (
    Batch, Brief, Claim, EditorialSettings, Feedback, Material, Post, Review, Revision, ScheduleConfirmation,
    Slot, Voice, VoiceVersion,
)
from .providers import Evidence, Finding, ReviewerInput, Verdict, dated, provider_for

AMSTERDAM = ZoneInfo("Europe/Amsterdam")
DEFAULT_CUTOFF = time(9)
DEFAULT_PREFERENCES = (
    "Write for one busy practitioner. Make one point in plain language. Vary paragraph length and use white "
    "space to separate ideas. Choose the approach below that best fits the brief.",
    "For positioning, open with a buyer's dilemma. Name what they would actually do instead, even if that "
    "means keeping a spreadsheet. Show the specific circumstance that makes the choice different.",
    "For an evidence-led opinion, question a familiar assumption. Show one telling observation from cleared "
    "material, explain your reasoning and say what the evidence leaves open.",
    "For a how-to, lead with a concrete snag. Give a compact sequence of actions and one example the reader "
    "can adapt. Finish with a useful test they can run today. Skip requests for likes or comments.",
)
FORMATS = ("text", "image", "document")


class StaleEdit(ValidationError):
    pass


def next_monday(at):
    day = at.astimezone(AMSTERDAM).date()
    return day + timedelta(days=7 - day.weekday())


def cutoff_for(owner, monday):
    cutoff = EditorialSettings.objects.filter(owner=owner).values_list("cutoff", flat=True).first()
    return datetime.combine(monday - timedelta(days=2), cutoff or DEFAULT_CUTOFF, AMSTERDAM), cutoff is None


@transaction.atomic
def open_week(owner, monday):
    if monday.weekday() != 0:
        raise ValidationError("Choose a Monday for the week.")
    batch, created = Batch.objects.get_or_create(owner=owner, monday=monday)
    if created:
        Slot.objects.bulk_create([Slot(batch=batch, day=monday + timedelta(days=index)) for index in range(7)])
    return batch


@transaction.atomic
def default_voice(owner):
    get_user_model().objects.select_for_update().get(pk=owner.pk)
    voice = Voice.objects.filter(owner=owner, default=True).first()
    if voice is None:
        voice = Voice.objects.create(owner=owner, label="Stefan", default=True)
        VoiceVersion.objects.create(voice=voice, number=1, preferences=list(DEFAULT_PREFERENCES))
    return voice


def latest_voice(voice):
    return voice.versions.order_by("-number").first()


@transaction.atomic
def save_voice(owner, label, reference_url, samples, preferences, *, pk=None, expected=None):
    if pk:
        voice = get_object_or_404(Voice.objects.select_for_update(), pk=pk, owner=owner)
        current = latest_voice(voice)
        if str(current.pk) != str(expected):
            raise StaleEdit("This voice changed. Reload it before saving.")
        if label != voice.label:
            if Voice.objects.filter(owner=owner, label=label).exclude(pk=voice.pk).exists():
                raise ValidationError("A voice with this name already exists.")
            voice.label = label
            voice.save(update_fields=["label"])
    else:
        default_voice(owner)
        if Voice.objects.filter(owner=owner, label=label).exists():
            raise ValidationError("A voice with this name already exists.")
        voice = Voice.objects.create(owner=owner, label=label)
        current = None
    return VoiceVersion.objects.create(
        voice=voice, number=current.number + 1 if current else 1, reference_url=reference_url,
        samples=samples, preferences=preferences,
    )


def material_rows(owner, ids):
    unique = tuple(dict.fromkeys(str(value) for value in ids))
    try:
        keys = [UUID(value) for value in unique]
    except (ValueError, TypeError) as exc:
        raise ValidationError("Choose materials belonging to this author.") from exc
    rows = {str(item.pk): item for item in Material.objects.filter(owner=owner, pk__in=keys)}
    if len(rows) != len(unique):
        raise ValidationError("Choose materials belonging to this author.")
    return [rows[key] for key in unique]


def evidence_for(item):
    available = item.access == "available"
    if item.kind == Material.Kind.ASSET:
        available = available and bool(item.file and item.file.storage.exists(item.file.name))
    return Evidence(str(item.pk), item.kind, item.title, item.excerpt, item.permitted, item.author_confirmed,
                    available, item.retrieved_on, item.url)


def has_required_asset(format, assets):
    if format == "text":
        return True
    extensions = {".png", ".jpg", ".jpeg"} if format == "image" else {".pdf"}
    return any(Path(asset.file.name).suffix.lower() in extensions for asset in assets)


def append_revision(post, voice, copy, format, sources, assets, actor=None, target=None, claims=(), date_sensitive=False, quote_hook=""):
    previous = post.revisions.order_by("-number").first()
    return Revision.objects.create(
        post=post, previous=previous, number=previous.number + 1 if previous else 1, voice=voice, creator=actor,
        copy=copy, quote_hook=quote_hook, format=format, source_ids=list(sources), asset_ids=list(assets),
        claim_candidates=list(claims), date_sensitive=date_sensitive or dated(copy), target_date=target,
    )


def reviewer_input(revision):
    owner = revision.post.brief.batch.owner
    return ReviewerInput(
        revision.copy, revision.format, revision.target_date, revision.date_sensitive,
        tuple(map(evidence_for, material_rows(owner, revision.source_ids))),
        tuple(map(evidence_for, material_rows(owner, revision.asset_ids))),
        tuple(revision.claim_candidates),
    )


def decide(revision, provider_name, verdict=None):
    if prior := Review.objects.filter(revision=revision).first():
        return prior
    owner = revision.post.brief.batch.owner
    context = reviewer_input(revision)
    sources, assets = context.sources, context.assets
    asset_rows = material_rows(owner, revision.asset_ids)
    if verdict is None:
        verdict = provider_for(provider_name, owner).review(context)
    if not isinstance(verdict, Verdict) or verdict.decision not in {"ready", "blocked", "changes_requested"} or not verdict.rationale:
        raise ValidationError("The reviewer returned an invalid decision.")
    findings = verdict.checks
    evidence = {item.id: item for item in sources}
    for item in findings:
        if not isinstance(item, Finding):
            raise ValidationError("The reviewer returned an invalid claim check.")
        if not (0 <= item.start < item.end <= len(revision.copy)) or revision.copy[item.start:item.end] != item.text:
            raise ValidationError("The reviewer returned an invalid claim locator.")
        if item.kind not in {"fact", "estimate", "opinion", "first_person"} or item.finding not in {"supported", "unsupported"}:
            raise ValidationError("The reviewer returned an invalid claim classification.")
        if item.source and item.source not in evidence:
            raise ValidationError("The reviewer cited evidence outside this revision.")
        if item.finding == "supported":
            source = evidence.get(item.source)
            if not source or not source.permitted or not source.available or (item.kind == "first_person" and not source.author_confirmed):
                raise ValidationError("The reviewer could not substantiate a claim with cleared evidence.")
    decision, rationale = verdict.decision, verdict.rationale
    if any(not item.available or not item.permitted for item in (*sources, *assets)):
        decision, rationale = "blocked", "A source or asset is unavailable or lacks publication clearance."
    elif not has_required_asset(revision.format, asset_rows):
        decision, rationale = "blocked", "Attach a cleared image or PDF that matches this format."
    elif any(item.finding == "unsupported" for item in findings) and decision == "ready":
        decision, rationale = "changes_requested", "Resolve the unsupported claims before release."
    review = Review.objects.create(revision=revision, decision=decision, rationale=rationale, provider=provider_name)
    Claim.objects.bulk_create([
        Claim(review=review, text=item.text, start=item.start, end=item.end, kind=item.kind, source_id=item.source,
              finding=item.finding, rationale=item.rationale)
        for item in findings
    ])
    review.provider_usage = verdict.usage
    return review


def eligible(revision, day):
    if not revision or not Review.objects.filter(revision=revision, decision="ready").exists():
        return False
    if revision.date_sensitive and revision.target_date != day:
        return False
    owner = revision.post.brief.batch.owner
    assets = material_rows(owner, revision.asset_ids)
    sources = material_rows(owner, revision.source_ids)
    return has_required_asset(revision.format, assets) and all(
        item.available and item.permitted for item in map(evidence_for, [*assets, *sources])
    )


def state_for(revision, day):
    if revision is None:
        return "empty", "Add a draft or choose a cleared backup."
    review = Review.objects.filter(revision=revision).first()
    if not review:
        return "in_review", "Run editorial review for this revision."
    if review.decision == "ready" and not eligible(revision, day):
        return "blocked", "Recheck the publication date and required assets."
    return review.decision, review.rationale


def touch_slot(slot):
    slot.version += 1
    slot.save(update_fields=["revision", "approved", "version", "state", "reason"])


def select_revision(slot, revision):
    slot.revision = revision
    slot.approved = None
    slot.state, slot.reason = state_for(revision, slot.day)
    touch_slot(slot)


def log_feedback(owner, kind, slot=None, batch=None, revision=None, voice=None, text="", decision="recorded"):
    return Feedback.objects.create(
        actor=owner, kind=kind, slot=slot, batch=slot.batch if slot else batch,
        revision=revision or (slot.revision if slot else None), voice=voice, text=text, decision=decision,
    )


def locked_slot(owner, pk, expected):
    reference = get_object_or_404(Slot, pk=pk, batch__owner=owner)
    Batch.objects.select_for_update().get(pk=reference.batch_id)
    slot = Slot.objects.select_for_update().get(pk=pk)
    if slot.version != expected:
        raise StaleEdit("This slot changed. Reload it before editing.")
    return slot


@transaction.atomic
def save_draft(owner, pk, expected, *, copy, format, source_ids, asset_ids, angle="", voice_id=None):
    baseline = default_voice(owner)
    slot = locked_slot(owner, pk, expected)
    prior = slot.revision
    if format not in FORMATS:
        raise ValidationError("Choose an available post format.")
    if any(item.kind == Material.Kind.ASSET for item in material_rows(owner, source_ids)):
        raise ValidationError("Choose written materials as evidence.")
    if Material.objects.filter(owner=owner, pk__in=asset_ids, quotecard__isnull=False).exists():
        raise ValidationError("Apply generated images through the quote card preview.")
    if any(item.kind != Material.Kind.ASSET for item in material_rows(owner, asset_ids)):
        raise ValidationError("Choose uploaded files as assets.")
    voice = latest_voice(get_object_or_404(Voice, pk=voice_id, owner=owner)) if voice_id else (
        prior.voice if prior else latest_voice(baseline)
    )
    if prior:
        post = prior.post
    else:
        angle = angle.strip() or f"Operator draft for {slot.day:%d %B}"
        if Brief.objects.filter(batch=slot.batch, angle__iexact=angle).exists():
            raise ValidationError("A brief already uses that angle in this week.")
        brief = Brief.objects.create(batch=slot.batch, angle=angle, reader="LinkedIn readers", takeaway="",
                                     proposed_format=format, source_ids=source_ids, date_sensitive=dated(copy),
                                     position=(slot.day - slot.batch.monday).days, status="selected")
        post = Post.objects.create(brief=brief)
    revision = append_revision(post, voice, copy, format, source_ids, asset_ids, owner, slot.day,
                               quote_hook=prior.quote_hook if prior and prior.copy == copy else "")
    select_revision(slot, revision)
    if not prior or prior.copy != copy:
        from .quote_cards.services import enqueue
        enqueue(revision)
    if prior and prior.copy != copy:
        suggestion = ""
        if len(copy.split()) < .8 * len(prior.copy.split()):
            suggestion = "Prefer shorter posts with fewer words."
        elif copy.count("\n\n") > prior.copy.count("\n\n"):
            suggestion = "Separate ideas with shorter paragraphs."
        elif prior.copy.rstrip().endswith("?") and not copy.rstrip().endswith("?"):
            suggestion = "End with a statement when the point has landed."
        if suggestion:
            log_feedback(owner, "voice_suggestion", slot=slot, voice=voice.voice, text=suggestion, decision="suggested")
    return slot


def retarget(revision, day, owner):
    if revision and revision.date_sensitive and revision.target_date != day:
        return append_revision(revision.post, revision.voice, revision.copy, revision.format, revision.source_ids,
                               revision.asset_ids, owner, day, claims=revision.claim_candidates,
                               date_sensitive=True, quote_hook=revision.quote_hook)
    return revision


def slot_action(owner, pk, expected, action, **kwargs):
    if action != "review":
        return apply_slot_action(owner, pk, expected, action, **kwargs)
    from .chatgpt import PROVIDER, selected_provider
    slot = get_object_or_404(Slot.objects.select_related("revision__post__brief__batch"), pk=pk, batch__owner=owner)
    if slot.version != expected:
        raise StaleEdit("This slot changed. Reload the week before updating it.")
    if not slot.revision:
        raise ValidationError("Save a draft first.")
    prior = Review.objects.filter(revision=slot.revision).first()
    if prior and slot.state == "changes_requested":
        raise ValidationError("Save a new revision before reviewing a requested change.")
    run = getattr(slot.batch, "run", None)
    provider_name = run.provider if run and run.provider == PROVIDER else selected_provider(owner)
    verdict = None if prior else provider_for(provider_name, owner).review(reviewer_input(slot.revision))
    return apply_slot_action(owner, pk, expected, action, provider_name=provider_name, verdict=verdict, **kwargs)


@transaction.atomic
def apply_slot_action(owner, pk, expected, action, *, text="", revision_id=None, other_id=None, other_version=None,
                      provider_name=None, verdict=None):
    slot = locked_slot(owner, pk, expected)
    revision = slot.revision
    if action == "replace":
        backup = get_object_or_404(Revision.objects.select_for_update(of=("self",)), pk=revision_id,
                                  post__brief__batch__owner=owner)
        if (backup.selected_slots.exists() or ScheduleConfirmation.objects.filter(revision=backup).exists()
                or not backup.post.brief.evergreen or not eligible(backup, slot.day)):
            raise ValidationError("This backup is no longer eligible for the date.")
        if any(other.revision.post.brief.angle.casefold() == backup.post.brief.angle.casefold()
               or set(other.revision.post.brief.tags) & set(backup.post.brief.tags)
               for other in slot.batch.slots.exclude(pk=slot.pk).filter(revision__isnull=False)
               .select_related("revision__post__brief")):
            raise ValidationError("Another slot already uses that angle or topic.")
        log_feedback(owner, "replacement", slot=slot)
        select_revision(slot, backup)
        backup.post.brief.status = "selected"
        backup.post.brief.save(update_fields=["status"])
        return slot
    if action == "swap":
        other = get_object_or_404(Slot.objects.select_for_update(), pk=other_id, batch=slot.batch)
        if other.pk == slot.pk:
            raise ValidationError("Choose a different date.")
        if other.version != other_version:
            raise StaleEdit("The destination changed. Reload the week before moving.")
        left, right = revision, other.revision
        log_feedback(owner, "move", slot=slot)
        log_feedback(owner, "move", slot=other)
        Slot.objects.filter(pk__in=[slot.pk, other.pk]).update(revision=None)
        select_revision(slot, retarget(right, slot.day, owner))
        select_revision(other, retarget(left, other.day, owner))
        return slot
    if not revision:
        raise ValidationError("Save a draft first.")
    if action == "review":
        if slot.state == "changes_requested" and Review.objects.filter(revision=revision).exists():
            raise ValidationError("Save a new revision before reviewing a requested change.")
        review = decide(revision, provider_name, verdict)
        slot.state, slot.reason = state_for(revision, slot.day)
        if review.decision != "ready":
            slot.approved = None
        touch_slot(slot)
    elif action == "request_changes":
        if not text:
            raise ValidationError("Describe the change you want.")
        log_feedback(owner, "request_changes", slot=slot, text=text)
        slot.state, slot.reason, slot.approved = "changes_requested", text, None
        touch_slot(slot)
    elif action == "approve":
        if slot.state != "ready" or not eligible(revision, slot.day):
            raise ValidationError("Only a cleared revision can be approved.")
        if slot.approved_id != revision.pk:
            slot.approved = revision
            log_feedback(owner, "approve", slot=slot, decision="approved")
            touch_slot(slot)
    elif action == "schedule":
        if revision.pk != revision_id:
            raise StaleEdit("Confirm the exact approved revision shown in the schedule.")
        if slot.approved_id != revision.pk or slot.state != "ready" or not eligible(revision, slot.day):
            raise ValidationError("Approve the current revision before confirming it in LinkedIn.")
        last = slot.confirmations.order_by("-created_at").first()
        if not last or last.revision_id != revision.pk or last.day != slot.day:
            ScheduleConfirmation.objects.create(slot=slot, revision=revision, day=slot.day, actor=owner)
            touch_slot(slot)
    elif action == "feedback":
        if not text:
            raise ValidationError("Enter feedback for this revision.")
        log_feedback(owner, "post", slot=slot, text=text)
        touch_slot(slot)
    else:
        raise ValidationError("Choose a supported editorial action.")
    return slot


@transaction.atomic
def add_direction(owner, batch, text):
    return log_feedback(owner, "topic", batch=batch, text=text, decision="confirmed")


@transaction.atomic
def confirm_preference(owner, voice, expected, text, suggestion=None):
    voice = get_object_or_404(Voice.objects.select_for_update(), owner=owner, pk=voice.pk)
    current = latest_voice(voice)
    if str(current.pk) != str(expected):
        raise StaleEdit("This voice changed. Reload it before saving.")
    if suggestion:
        suggestion = get_object_or_404(Feedback.objects.select_for_update(), pk=suggestion, actor=owner,
                                      voice=voice, kind="voice_suggestion", decision="suggested")
        suggestion.decision = "confirmed"
        suggestion.save(update_fields=["decision"])
    version = VoiceVersion.objects.create(voice=voice, number=current.number + 1, reference_url=current.reference_url,
                                          samples=current.samples, preferences=[*current.preferences, text])
    log_feedback(owner, "voice", voice=voice, text=text, decision="confirmed")
    return version
