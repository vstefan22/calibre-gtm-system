"""Run the editorial stages within the existing database worker."""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .chatgpt import PROVIDER, selected_provider
from .models import Batch, Brief, Feedback, Material, Post, Run, RunStep, Voice
from .providers import Draft, Idea, MinerInput, Mining, ProviderBlocked, ProviderUnavailable, WriterInput, provider_for
from .quote_cards.hooks import hook
from .quote_cards.services import enqueue, process_pending
from .services import (
    AMSTERDAM, FORMATS, append_revision, decide, default_voice, eligible, evidence_for, latest_voice,
    material_rows, next_monday, open_week, reviewer_input, select_revision, touch_slot,
)

MAX_BRIEFS = 9
MAX_ATTEMPTS = 3
ACTIVE_STATUSES = ("queued", "waiting", "retry", "running")
STAGES = ("mine", "write", "review", "assemble")
RETRY_DELAY = timedelta(minutes=5)
LIVE_LEASE = timedelta(minutes=5)


@transaction.atomic
def stop_week(owner, monday):
    batch = get_object_or_404(Batch.objects.select_for_update(), owner=owner, monday=monday)
    run = get_object_or_404(Run, batch=batch)
    if batch.released_at or run.status not in ACTIVE_STATUSES:
        return
    # Keep attempt numbers monotonic so a late result cannot finish a resumed step.
    run.steps.filter(status__in=["running", "failed"]).update(status="pending", error="")
    run.status, run.error = "stopped", ""
    run.save(update_fields=["status", "error", "updated_at"])


def writing_setup(owner, voice, style):
    from gtm.styles import catalog
    styles = catalog(owner, "linkedin", style, voice.pk)
    if not styles:
        raise ValidationError("Enable a verified writing style in Voices before generating a week.")
    version = latest_voice(voice)
    if sum(map(len, version.samples)) > 24000:
        raise ValidationError("Keep approved voice samples within 24,000 characters.")
    return version, styles


@transaction.atomic
def queue_week(owner, monday, *, voice_id=None, manual=False, style=""):
    provider = selected_provider(owner)
    if provider == "disabled":
        raise ValidationError("Open ChatGPT subscription and enable subscription usage for LinkedIn Content.")
    default = default_voice(owner)
    voice = get_object_or_404(Voice, owner=owner, pk=voice_id) if voice_id else default
    batch = open_week(owner, monday)
    batch = Batch.objects.select_for_update().get(pk=batch.pk)
    run = Run.objects.filter(batch=batch).first()
    if run:
        if manual and run.provider == "fixture" and provider == PROVIDER:
            if run.steps.filter(status="done").exists():
                raise ValidationError("This week contains sample work. Choose an unused week for ChatGPT.")
            run.provider = provider
        if manual and run.status in {"queued", "waiting", "retry", "failed", "stopped"}:
            if not run.inputs.get("styles") and not run.steps.filter(stage="write", status="done").exists():
                run.voice, run.inputs["styles"] = writing_setup(owner, run.voice.voice, style)
            run.manual = True
            if run.status in {"retry", "failed", "stopped"}:
                step = run.steps.filter(status="failed").order_by("-attempted_at").first()
                if step:
                    step.status = "pending"
                    step.save(update_fields=["status"])
                run.status, run.error = "queued", ""
                if not run.steps.filter(status="done").exists():
                    run.provider = provider
            run.save(update_fields=["manual", "status", "error", "provider", "updated_at", "voice", "inputs"])
        return run
    if batch.released_at:
        raise ValidationError("This week has already been released.")
    version, styles = writing_setup(owner, voice, style)
    directions = list(Feedback.objects.filter(
        actor=owner, kind="topic", decision="confirmed", batch__owner=owner, batch__monday__lte=monday,
    ).order_by("-created_at").values("id", "text")[:20])
    examples = list(Feedback.objects.filter(
        actor=owner, kind="approve", revision__voice__voice=voice,
    ).order_by("-created_at").values_list("revision__copy", flat=True)[:12])
    materials = list(Material.objects.filter(owner=owner, quotecard__isnull=True).order_by("-created_at").values_list("pk", flat=True)[:60])
    prior = list(Brief.objects.filter(
        batch__owner=owner, batch__monday__lt=monday, batch__monday__gte=monday-timedelta(weeks=4),
        status__in=["selected", "rejected"],
    ).values_list("angle", flat=True))
    return Run.objects.create(
        batch=batch, voice=version, provider=provider, manual=manual,
        inputs={"styles": styles, "materials": list(map(str, materials)), "prior_angles": prior,
                "directions": [{"id": str(row["id"]), "text": row["text"]} for row in directions],
                "examples": examples, "slots": {str(slot.pk): slot.version for slot in batch.slots.all()}},
    )


def miner_input(run):
    batch = run.batch
    materials = tuple(map(evidence_for, material_rows(batch.owner, run.inputs["materials"])))
    return MinerInput(
        batch.monday, materials, tuple(run.inputs["prior_angles"]),
        tuple(item["text"] for item in run.inputs["directions"]),
    )


def mine(run, step, result=None):
    batch = run.batch
    if result is None:
        result = provider_for(run.provider, batch.owner).mine(miner_input(run))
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
    if result.research:
        step.output["research"] = list(result.research)
    if result.usage:
        step.output["usage"] = result.usage


def writer_input(run, brief, item=""):
    from gtm.styles import choose
    if not run.inputs.get("styles"):
        raise ValidationError("This legacy run has no saved style. Start a new week.")
    style = choose(run.inputs["styles"], " ".join([brief.angle, brief.takeaway, *brief.tags]))
    correction = None
    if ":" in item:
        prior = brief.post.revisions.get(number=int(item.split(":")[1]))
        correction = {"copy": prior.copy, "feedback": prior.review.rationale}
    materials = tuple(map(evidence_for, material_rows(run.batch.owner, brief.source_ids)))
    idea = Idea(brief.angle, brief.reader, brief.takeaway, tuple(brief.tags), brief.proposed_format,
                tuple(brief.source_ids), tuple(brief.gaps), brief.date_sensitive, brief.evergreen)
    return WriterInput(
        idea, run.batch.owner.get_username(), tuple(run.voice.samples), tuple(run.voice.preferences),
        tuple(run.inputs["examples"]), materials, style, correction,
    )


def alternate_needs_samples(run):
    return not run.voice.voice.default and not run.voice.samples


def write(run, step, draft=None):
    brief = Brief.objects.get(batch=run.batch, pk=step.item.split(":")[0])
    if alternate_needs_samples(run):
        brief.gaps = [*brief.gaps, "Add approved samples for the alternate voice."]
        brief.status = "rejected"
        brief.save(update_fields=["gaps", "status"])
        step.output = {"blocked": brief.gaps}
        return
    context = writer_input(run, brief, step.item)
    if draft is None:
        draft = provider_for(run.provider, run.batch.owner).draft(context)
    if not isinstance(draft, Draft) or not draft.copy.strip() or len(draft.copy) > 3000 or draft.format not in FORMATS:
        raise ValidationError("The writer returned invalid copy or an unsupported format.")
    if not set(draft.asset_ids).issubset({source.id for source in context.materials if source.kind == "asset"}):
        raise ValidationError("The writer selected an asset outside the brief.")
    post, _ = Post.objects.get_or_create(brief=brief)
    target = run.batch.monday + timedelta(days=brief.position) if brief.position is not None else None
    revision = append_revision(post, run.voice, draft.copy, draft.format, brief.source_ids, draft.asset_ids,
                               target=target, claims=draft.claim_candidates, date_sensitive=brief.date_sensitive,
                               quote_hook=hook(draft.quote_hook), style=context.style)
    if ":" in step.item:
        RunStep.objects.get_or_create(run=run, stage="review", item=step.item)
    step.output = {"revision": str(revision.pk)}
    if draft.usage:
        step.output["usage"] = draft.usage


def review_revision(run, item):
    brief = Brief.objects.get(batch=run.batch, pk=item.split(":")[0])
    return brief.post.revisions.get(number=int(item.split(":")[1])+1 if ":" in item else 1)


def review(run, step, result=None):
    verdict = decide(review_revision(run, step.item), run.provider, result)
    if (getattr(result, "style_feedback", "") and verdict.decision == "changes_requested"
            and verdict.revision.number <= 2 and not verdict.claims.filter(finding="unsupported").exists()):
        RunStep.objects.create(run=run, stage="write", item=f"{step.item.split(':')[0]}:{verdict.revision.number}")
        run.stage = "write"
    step.output = {"review": str(verdict.pk), "decision": verdict.decision}
    if usage := getattr(verdict, "provider_usage", None):
        step.output["usage"] = usage


def mined_briefs(run):
    step = run.steps.get(stage="mine", item="week", status="done")
    return run.batch.briefs.filter(pk__in=step.output["briefs"])


def assemble(run, step, at):
    batch = run.batch
    briefs = list(mined_briefs(run).filter(post__isnull=False).order_by("created_at", "pk").prefetch_related("post__revisions"))
    options = [(brief, max((r for r in brief.post.revisions.all() if r.creator_id is None), key=lambda revision: revision.number)) for brief in briefs]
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
            enqueue(revision)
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
    if run.stage == "mine" and run.provider == PROVIDER:
        return ["public-research", "week"]
    if run.stage in {"mine", "assemble"}:
        return ["week"]
    ids = mined_briefs(run).order_by("created_at", "pk")
    if run.stage == "review":
        ids = ids.filter(post__isnull=False)
    extra = run.steps.filter(stage=run.stage, item__contains=":").values_list("item", flat=True)
    return [str(pk) for pk in ids.values_list("pk", flat=True)] + list(extra)


def advance(batch_id, at):
    claim = claim_step(batch_id, at)
    if isinstance(claim, bool):
        return claim
    run, step = claim
    outcome = None
    error = None
    try:
        if run.provider == PROVIDER and step.stage != "assemble":
            outcome = live_result(run, step)
    except (ProviderUnavailable, TimeoutError, ValidationError) as exc:
        error = exc
    return finish_step(run.batch_id, step, at, outcome, error)


@transaction.atomic
def claim_step(batch_id, at):
    batch = Batch.objects.select_for_update(skip_locked=True).filter(pk=batch_id).first()
    if not batch or batch.released_at:
        return False
    run = Run.objects.select_for_update(of=("self",)).select_related("voice__voice", "batch__owner").get(batch=batch)
    if run.provider == "fixture" and settings.LINKEDIN_EDITORIAL_PROVIDER != "fixture":
        return False
    if run.status not in ACTIVE_STATUSES:
        return False
    local = (timezone.now() if run.provider == PROVIDER else at).astimezone(AMSTERDAM).date()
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
    timestamp = timezone.now() if run.provider == PROVIDER else at
    if step.status == "failed" and step.attempted_at + RETRY_DELAY > timestamp:
        return False
    if step.status == "running" and run.updated_at + LIVE_LEASE > timezone.now():
        return False
    if step.status == "running" and step.attempts >= MAX_ATTEMPTS:
        step.status, step.error = "failed", "The editorial worker stopped during this stage. Retry the run."
        run.status, run.error = "failed", step.error
        step.save(update_fields=["status", "error"])
        run.save(update_fields=["status", "error", "updated_at"])
        return False
    step.attempts += 1
    step.attempted_at = timestamp
    step.status = "running"
    step.save(update_fields=["attempts", "attempted_at", "status"])
    run.status, run.error = "running", ""
    run.save(update_fields=["status", "error", "updated_at"])
    return run, step


def live_result(run, step):
    provider = provider_for(run.provider, run.batch.owner)
    if step.stage == "mine":
        if step.item == "public-research":
            return provider.discover(run.batch.monday)
        research = run.steps.get(stage="mine", item="public-research", status="done").output
        return provider.mine(miner_input(run), research=research)
    if step.stage == "write":
        if alternate_needs_samples(run):
            return None
        return provider.draft(writer_input(run, Brief.objects.get(batch=run.batch, pk=step.item.split(":")[0]), step.item))
    return provider.review(reviewer_input(review_revision(run, step.item)))


@transaction.atomic
def finish_step(batch_id, claimed, at, outcome, error):
    batch = Batch.objects.select_for_update().get(pk=batch_id)
    run = Run.objects.select_for_update(of=("self",)).select_related("voice__voice", "batch__owner").get(batch=batch)
    step = run.steps.get(pk=claimed.pk)
    if batch.released_at or run.stage != claimed.stage or step.status != "running" or step.attempts != claimed.attempts:
        return False
    try:
        with transaction.atomic():
            if error is not None:
                raise error
            if run.stage == "assemble":
                assemble(run, step, timezone.now() if run.provider == PROVIDER else at)
            elif step.item == "public-research":
                step.output = outcome
            else:
                {"mine": mine, "write": write, "review": review}[run.stage](run, step, outcome)
    except (ProviderUnavailable, TimeoutError, ValidationError) as exc:
        step.status, step.error = "failed", "; ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
        step.output = {}
        run.status = "failed" if isinstance(exc, ProviderBlocked) or step.attempts >= MAX_ATTEMPTS else "retry"
        run.error = step.error or "The editorial stage timed out. Retry the run."
    else:
        step.status, step.error, step.finished_at = "done", "", timezone.now() if run.provider == PROVIDER else at
        if run.status == "running":
            run.status = "queued"
    step.save(update_fields=["status", "output", "error", "finished_at"])
    run.save(update_fields=["stage", "status", "error", "updated_at"])
    return run.status not in {"retry", "failed", "complete", "partial"}


def drain(at, max_steps=30, *, live=False):
    if not live and settings.LINKEDIN_EDITORIAL_PROVIDER != "fixture":
        process_pending()
        return
    preview_monday = next_monday(at)
    real_monday = next_monday(timezone.now())
    owners = Voice.objects.filter(default=True, owner__is_active=True).select_related("owner").order_by("pk")
    queued = 0
    for voice in owners.iterator():
        if (selected_provider(voice.owner) == PROVIDER) != live:
            continue
        monday = real_monday if live else preview_monday
        if not Run.objects.filter(batch__owner=voice.owner, batch__monday=monday).exists():
            try:
                queue_week(voice.owner, monday)
            except ValidationError:
                continue
            queued += 1
            if queued >= 10:
                break
    active = Run.objects.filter(status__in=ACTIVE_STATUSES)
    active = active.filter(provider=PROVIDER) if live else active.exclude(provider=PROVIDER)
    batches = active.order_by("updated_at").values_list("batch_id", flat=True)[:10]
    remaining = max_steps
    for batch_id in list(batches):
        while remaining:
            remaining -= 1
            if not advance(batch_id, at):
                break
    process_pending()
