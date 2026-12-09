"""Run the editorial stages within the existing database worker."""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404

from .models import Batch, Brief, Feedback, Material, Post, Run, RunStep, Slot, Voice
from .providers import Draft, Idea, MinerInput, Mining, ProviderUnavailable, WriterInput, provider_for
from .services import (
    AMSTERDAM, FORMATS, append_revision, decide, default_voice, eligible, evidence_for, latest_voice,
    material_rows, next_monday, open_week, select_revision, touch_slot,
)

MAX_BRIEFS = 9
MAX_ATTEMPTS = 3
STAGES = ("mine", "write", "review", "assemble")
RETRY_DELAY = timedelta(minutes=5)


@transaction.atomic
def queue_week(owner, monday, *, voice_id=None, manual=False):
    default = default_voice(owner)
    voice = get_object_or_404(Voice, owner=owner, pk=voice_id) if voice_id else default
    batch = open_week(owner, monday)
    batch = Batch.objects.select_for_update().get(pk=batch.pk)
    run = Run.objects.filter(batch=batch).first()
    if run:
        if manual and run.status in {"queued", "waiting", "retry", "failed"}:
            run.manual = True
            if run.status in {"retry", "failed"}:
                step = run.steps.filter(status="failed").order_by("-attempted_at").first()
                if step:
                    step.status = "pending"
                    step.save(update_fields=["status"])
                run.status, run.error = "queued", ""
                if not run.steps.filter(status="done").exists():
                    run.provider = settings.LINKEDIN_EDITORIAL_PROVIDER
            run.save(update_fields=["manual", "status", "error", "provider", "updated_at"])
        return run
    if batch.released_at:
        raise ValidationError("This week has already been released.")
    directions = list(Feedback.objects.filter(
        actor=owner, kind="topic", decision="confirmed", batch__owner=owner, batch__monday__lte=monday,
    ).order_by("-created_at").values("id", "text")[:20])
    examples = list(Feedback.objects.filter(
        actor=owner, kind="approve", revision__voice__voice=voice,
    ).order_by("-created_at").values_list("revision__copy", flat=True)[:12])
    materials = list(Material.objects.filter(owner=owner).order_by("-created_at").values_list("pk", flat=True)[:60])
    prior = list(Brief.objects.filter(
        batch__owner=owner, batch__monday__lt=monday, batch__monday__gte=monday-timedelta(weeks=4),
        status__in=["selected", "rejected"],
    ).values_list("angle", flat=True))
    return Run.objects.create(
        batch=batch, voice=latest_voice(voice), provider=settings.LINKEDIN_EDITORIAL_PROVIDER, manual=manual,
        inputs={"materials": list(map(str, materials)), "prior_angles": prior,
                "directions": [{"id": str(row["id"]), "text": row["text"]} for row in directions],
                "examples": examples, "slots": {str(slot.pk): slot.version for slot in batch.slots.all()}},
    )


def mine(run, step):
    batch = run.batch
    materials = tuple(map(evidence_for, material_rows(batch.owner, run.inputs["materials"])))
    result = provider_for(run.provider).mine(MinerInput(
        batch.monday, materials, tuple(run.inputs["prior_angles"]),
        tuple(item["text"] for item in run.inputs["directions"]),
    ))
    if not isinstance(result, Mining) or len(result.ideas) > MAX_BRIEFS:
        raise ValidationError("The topic provider exceeded the brief budget.")
    seen = {angle.casefold() for angle in run.inputs["prior_angles"]}
    accepted = []
    rejected = []
    for idea in result.ideas:
        if not isinstance(idea, Idea) or not idea.angle or len(idea.angle) > 220 or len(idea.reader) > 160 or idea.format not in FORMATS:
            raise ValidationError("The topic provider returned an invalid brief.")
        if not set(idea.source_ids).issubset(run.inputs["materials"]):
            raise ValidationError("A brief references material outside the generation run.")
        if idea.angle.casefold() in seen:
            rejected.append({"angle": idea.angle, "reason": "Repeated angle"})
            continue
        seen.add(idea.angle.casefold())
        position = len(accepted)
        brief = Brief.objects.create(
            batch=batch, angle=idea.angle, reader=idea.reader, takeaway=idea.takeaway, tags=list(idea.tags),
            proposed_format=idea.format, source_ids=list(idea.source_ids), gaps=list(idea.gaps),
            date_sensitive=idea.date_sensitive, evergreen=idea.evergreen, position=position if position < 7 else None,
            status="draft" if position < 7 else "reserve",
        )
        accepted.append(str(brief.pk))
    step.output = {"briefs": accepted, "rejected": rejected}
    if result.usage:
        step.output["usage"] = result.usage


def write(run, step):
    brief = Brief.objects.get(batch=run.batch, pk=step.item)
    if not run.voice.voice.default and not run.voice.samples:
        brief.gaps = [*brief.gaps, "Add approved samples for the alternate voice."]
        brief.status = "rejected"
        brief.save(update_fields=["gaps", "status"])
        step.output = {"blocked": brief.gaps}
        return
    materials = tuple(map(evidence_for, material_rows(run.batch.owner, brief.source_ids)))
    idea = Idea(brief.angle, brief.reader, brief.takeaway, tuple(brief.tags), brief.proposed_format,
                tuple(brief.source_ids), tuple(brief.gaps), brief.date_sensitive, brief.evergreen)
    draft = provider_for(run.provider).draft(WriterInput(
        idea, run.batch.owner.get_username(), tuple(run.voice.samples), tuple(run.voice.preferences),
        tuple(run.inputs["examples"]), materials,
    ))
    if not isinstance(draft, Draft) or not draft.copy.strip() or len(draft.copy) > 3000 or draft.format not in FORMATS:
        raise ValidationError("The writer returned invalid copy or an unsupported format.")
    if not set(draft.asset_ids).issubset({source.id for source in materials if source.kind == "asset"}):
        raise ValidationError("The writer selected an asset outside the brief.")
    post, _ = Post.objects.get_or_create(brief=brief)
    target = run.batch.monday + timedelta(days=brief.position) if brief.position is not None else None
    revision = append_revision(post, run.voice, draft.copy, draft.format, brief.source_ids, draft.asset_ids,
                               target=target, claims=draft.claim_candidates, date_sensitive=brief.date_sensitive)
    step.output = {"revision": str(revision.pk)}
    if draft.usage:
        step.output["usage"] = draft.usage


def review(run, step):
    brief = Brief.objects.get(batch=run.batch, pk=step.item)
    revision = brief.post.revisions.order_by("number").first()
    verdict = decide(revision, run.provider)
    step.output = {"review": str(verdict.pk), "decision": verdict.decision}
    if usage := getattr(verdict, "provider_usage", None):
        step.output["usage"] = usage


def mined_briefs(run):
    step = run.steps.get(stage="mine", item="week", status="done")
    return run.batch.briefs.filter(pk__in=step.output["briefs"])


def assemble(run, step, at):
    batch = run.batch
    briefs = list(mined_briefs(run).filter(post__isnull=False).order_by("created_at", "pk").prefetch_related("post__revisions"))
    options = [(brief, min(brief.post.revisions.all(), key=lambda revision: revision.number)) for brief in briefs]
    selected = list(batch.slots.select_for_update(of=("self",)).select_related("revision__post__brief").order_by("day"))
    used_tags = {tag for slot in selected if slot.revision for tag in slot.revision.post.brief.tags}
    used_angles = {slot.revision.post.brief.angle.casefold() for slot in selected if slot.revision}
    used_ids = {slot.revision_id for slot in selected if slot.revision_id}
    for position, slot in enumerate(selected):
        if slot.version != run.inputs["slots"].get(str(slot.pk)) or slot.revision_id:
            continue
        candidate = next((pair for pair in options if pair[0].position == position), None)
        chosen = None
        if candidate and eligible(candidate[1], slot.day) and not set(candidate[0].tags) & used_tags:
            chosen = candidate
        if not chosen:
            if candidate:
                candidate[0].status = "rejected"
                candidate[0].save(update_fields=["status"])
            chosen = next((pair for pair in options if pair[0].position is None and pair[0].evergreen
                           and pair[1].pk not in used_ids and pair[0].angle.casefold() not in used_angles
                           and not set(pair[0].tags) & used_tags and eligible(pair[1], slot.day)), None)
        if chosen:
            brief, revision = chosen
            select_revision(slot, revision)
            brief.status = "selected"
            brief.save(update_fields=["status"])
            used_tags.update(brief.tags)
            used_angles.add(brief.angle.casefold())
            used_ids.add(revision.pk)
        else:
            slot.state = "blocked"
            reason = "Attach approved writing samples or choose another voice." if not run.voice.voice.default and not run.voice.samples else \
                "No cleared draft or compatible backup. Edit the slot or choose a cleared revision."
            slot.reason = reason
            touch_slot(slot)
    ready = sum(slot.state == "ready" and eligible(slot.revision, slot.day) for slot in selected)
    batch.released_at = batch.released_at or at
    batch.save(update_fields=["released_at"])
    run.status = "complete" if ready == 7 else "partial"
    step.output = {"ready": ready, "slots": 7}


def stage_items(run):
    if run.stage in {"mine", "assemble"}:
        return ["week"]
    ids = mined_briefs(run).order_by("created_at", "pk")
    if run.stage == "review":
        ids = ids.filter(post__isnull=False)
    return [str(pk) for pk in ids.values_list("pk", flat=True)]


@transaction.atomic
def advance(batch_id, at):
    batch = Batch.objects.select_for_update(skip_locked=True).filter(pk=batch_id).first()
    if not batch or batch.released_at:
        return False
    run = Run.objects.select_for_update(of=("self",)).select_related("voice__voice", "batch__owner").get(batch=batch)
    if run.status not in {"queued", "waiting", "retry", "running"}:
        return False
    local = at.astimezone(AMSTERDAM).date()
    if not run.manual and run.stage in {"review", "assemble"} and local < batch.monday - timedelta(days=3):
        if run.status != "waiting":
            run.status = "waiting"
            run.save(update_fields=["status", "updated_at"])
        return False
    done = set(run.steps.filter(stage=run.stage, status="done").values_list("item", flat=True))
    item = next((key for key in stage_items(run) if key not in done), None)
    if item is None:
        run.stage = STAGES[STAGES.index(run.stage) + 1]
        run.status = "queued"
        run.save(update_fields=["stage", "status", "updated_at"])
        return True
    step, _ = RunStep.objects.get_or_create(run=run, stage=run.stage, item=item)
    if step.status == "failed" and step.attempted_at + RETRY_DELAY > at:
        return False
    step.attempts += 1
    step.attempted_at = at
    run.status, run.error = "running", ""
    try:
        with transaction.atomic():
            if run.stage == "assemble":
                assemble(run, step, at)
            else:
                {"mine": mine, "write": write, "review": review}[run.stage](run, step)
    except (ProviderUnavailable, TimeoutError, ValidationError) as exc:
        step.status, step.error = "failed", "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
        step.output = {}
        run.status = "failed" if step.attempts >= MAX_ATTEMPTS else "retry"
        run.error = step.error or "The editorial stage timed out. Retry the run."
    else:
        step.status, step.error, step.finished_at = "done", "", at
        if run.status == "running":
            run.status = "queued"
    step.save(update_fields=["attempts", "attempted_at", "status", "output", "error", "finished_at"])
    run.save(update_fields=["status", "error", "updated_at"])
    return run.status not in {"retry", "failed", "complete", "partial"}


def drain(at, max_steps=30):
    monday = next_monday(at)
    existing = Run.objects.filter(batch__owner_id=OuterRef("owner_id"), batch__monday=monday)
    owners = Voice.objects.filter(default=True, owner__is_active=True).filter(~Exists(existing)).select_related("owner").order_by("pk")
    for voice in owners[:10]:
        queue_week(voice.owner, monday)
    batches = Run.objects.filter(status__in=["queued", "running", "waiting", "retry"]).order_by(
        "updated_at",
    ).values_list("batch_id", flat=True)[:10]
    remaining = max_steps
    for batch_id in list(batches):
        while remaining:
            remaining -= 1
            if not advance(batch_id, at):
                break
