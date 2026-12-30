import json
from datetime import date, timedelta
from hashlib import sha256

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from gtm.linkedin.chatgpt import owner_record
from gtm.linkedin.providers import ProviderBlocked, ProviderUnavailable

from .contracts import link_url
from .editorial import current_source, record_review, review_issues
from .models import Article, Attempt, BlogSettings, DailyBudget, Run, Suitability
from .providers import OUTPUTS, ChatGPTBlogProvider, FixtureProvider, ResponsesProvider
from .services import (
    StaleEdit, add_brief, configuration, locked_article, model_for, queue_check, save_revision,
    set_state, source_snapshot, sources_for, validate, voice_for, writing_inputs,
)

MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=5)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


@transaction.atomic
def queue_draft(article, owner, today, direction="", *, key="", style=""):
    brief = article.brief
    if brief.suitability != Suitability.PROFESSIONAL or brief.founder_inputs:
        raise ValidationError("Resolve the brief’s founder questions and confirm professional suitability.")
    if brief.overlap_id and not article.current:
        raise ValidationError("This question overlaps an existing article. Work from the suggested update target.")
    existing = article.runs.filter(stage="write", revision=article.current, status__in=["queued", "running"]).first()
    if existing:
        return existing
    provider, model, inputs = writing_inputs(article, today, direction)
    from gtm.styles import catalog, choose
    options = catalog(owner, "blog", style)
    if not options:
        raise ValidationError("Enable a verified writing style in Voices before drafting.")
    inputs["style"] = choose(options, f"{brief.title} {brief.question} {brief.category} {brief.takeaway}")
    inputs["prompt_version"] = 2
    if inputs["excluded_sources"]:
        raise ValidationError("Replace, clear, or remove private, outdated or unclassified source selections.")
    key = key or f"write-{article.pk}-{digest([article.current_id, direction, inputs])}"
    run, created = Run.objects.get_or_create(owner=owner, key=key, defaults={
        "article": article, "revision": article.current, "provider": provider, "model": model,
        "stage": "write", "inputs": inputs,
    })
    if run.article_id == article.pk and (created or run.status in {"queued", "running"}):
        set_state(article, Article.State.DRAFTING, run=run)
    return run


@transaction.atomic
def queue_mine(owner, today, note="", urls=(), *, key=""):
    config = configuration(owner, lock=True)
    provider, model = model_for()
    history = list(Article.objects.filter(brief__owner=owner).order_by("-created_at").values(
        "brief__title", "brief__question", "brief__category",
    )[:60])
    urls = [link_url(url) for url in urls]
    sources = source_snapshot([
        row for row in sources_for(owner, config.source_ids)
        if current_source(row, today, fixture=provider == "fixture")
    ])
    guidance = voice_for(config)
    return Run.objects.get_or_create(owner=owner, key=key or f"mine-{digest([note, urls, sources])}", defaults={
        "stage": "mine", "provider": provider, "model": model,
        "inputs": {"note": note, "urls": urls, "sources": sources, "history": history,
                   "guidance": guidance.guidance, "prompt_version": 1},
    })[0]


def schedule(at, provider):
    today = timezone.localdate(at)
    for config in BlogSettings.objects.filter(scheduling=True, site_ready=True):
        window = (today - date(1970, 1, 5)).days // config.cadence_days
        key = f"cadence-{config.cadence_days}-{window}"
        if Run.objects.filter(owner=config.owner, key=key).exists():
            continue
        selected = Article.objects.filter(
            brief__owner=config.owner, brief__suitability=Suitability.PROFESSIONAL, state=Article.State.BRIEF,
            brief__overlap__isnull=True, brief__founder_inputs=[],
        ).order_by("created_at")
        if provider != "fixture":
            selected = selected.filter(brief__fixture=False)
        elif model_for()[0] != "fixture":
            selected = selected.filter(brief__fixture=True)
        for candidate in selected[:12]:
            try:
                with transaction.atomic():
                    article = locked_article(config.owner, candidate.pk)
                    if article.state == Article.State.BRIEF:
                        queue_draft(article, config.owner, today, key=key)
                        break
            except ValidationError:
                continue
        else:
            if model_for()[0] == provider:
                queue_mine(config.owner, today, key=key)


def queue_due_rechecks(at, provider):
    today = timezone.localdate(at)
    live = Article.objects.filter(live__isnull=False).select_related(
        "live__export__revision", "brief",
    )
    for item in live.iterator(chunk_size=100):
        revision = item.live.export.revision
        if revision.fixture != (provider == "fixture"):
            continue
        review = revision.reviews.filter(run__status="complete").order_by("-created_at").first()
        if not review or not review_issues(revision, review, today):
            continue
        if revision.runs.filter(stage="check").filter(
            Q(created_at__gte=at - timedelta(days=7)) | Q(status__in=["queued", "running", "blocked", "failed"]),
        ).exclude(pk=review.run_id).exists():
            continue
        with transaction.atomic():
            article = locked_article(item.brief.owner, item.pk)
            if article.live_id != item.live_id or (not revision.fixture and model_for()[0] != provider):
                continue
            if article.current_id == revision.pk:
                queue_check(article, revision, item.brief.owner, today, recheck=True)
            else:
                Run.objects.get_or_create(owner=item.brief.owner, key=f"check-{revision.pk}-{today}", defaults={
                    "article": article, "revision": revision, "stage": "check", "provider": provider,
                    "model": "fixture-v1" if revision.fixture else model_for()[1],
                    "inputs": {**revision.inputs, "copy": revision.copy},
                })


def reserve(today):
    cost = settings.BLOG_ATTEMPT_MICROUSD
    if not settings.NETWORKING_API_KEY or cost <= 0 or settings.BLOG_DAILY_MICROUSD <= 0:
        raise ProviderBlocked("Configure approved API access and the Blog daily and per-attempt budgets, then retry.")
    row, _ = DailyBudget.objects.get_or_create(day=today)
    row = DailyBudget.objects.select_for_update().get(pk=row.pk)
    if row.reserved_microusd + cost > settings.BLOG_DAILY_MICROUSD:
        raise ProviderBlocked("The Blog research budget is exhausted. Retry after the next local day or review the budget.")
    row.reserved_microusd += cost
    row.save(update_fields=["reserved_microusd"])
    return cost


def mark(run, status, message=""):
    run.status = status
    run.error = message
    run.lease = None
    run.save(update_fields=["status", "error", "lease", "output"])


@transaction.atomic
def claim(at, provider):
    providers = [provider, "openai"] if provider == "openai_chatgpt" else [provider]
    run = Run.objects.current().select_for_update(skip_locked=True).filter(provider__in=providers).filter(
        Q(status="queued") | Q(status="running", lease__lte=at),
    ).order_by("created_at").first()
    if not run:
        return None
    if run.status == "running":
        run.history.filter(number=run.attempts, status="running").update(
            status="interrupted", error="Worker lease expired before completing the stage.",
        )
    if run.attempts >= MAX_ATTEMPTS:
        mark(run, "failed", "Retry limit reached. Start a new stage with revised inputs.")
        return run, None
    if run.provider != provider:
        run.provider, run.model = provider, ""
        run.save(update_fields=["provider", "model"])
    try:
        if run.provider == "openai_chatgpt" and not owner_record(run.owner).get("blog_enabled"):
            raise ProviderBlocked("Connect ChatGPT and enable subscription usage in Blog, then retry.")
        reservation = reserve(timezone.localdate(at)) if run.provider == "openai" else 0
    except ProviderBlocked as error:
        mark(run, "blocked", str(error))
        return run, None
    cached = run.history.exclude(evidence={}).order_by("-number").first()
    run.attempts += 1
    run.status, run.lease, run.error = "running", at + LEASE, ""
    run.save(update_fields=["attempts", "status", "lease", "error"])
    return run, Attempt.objects.create(
        run=run, number=run.attempts,
        evidence=cached.evidence if cached else {},
        usage={"provider": run.provider, "estimated_microusd": reservation, "reused_research": bool(cached)},
    )


def allowed_inputs(run, today):
    inputs = dict(run.inputs)
    sources = inputs.get("sources", [])
    eligible = {str(row.pk) for row in sources_for(run.owner, [item["id"] for item in sources])
                if current_source(row, today, fixture=run.provider == "fixture")}
    # Retain the original snapshot for audit, but never resend withdrawn material.
    inputs["sources"] = [item for item in sources if item["id"] in eligible]
    if len(eligible) != len(sources) and run.stage != "mine":
        raise ProviderBlocked("Source permissions or freshness changed. Update the selection and queue a new revision or recheck.")
    return inputs


def process(run, attempt, today, factory=None):
    try:
        if factory is not None:
            provider = factory
        elif run.provider == "openai_chatgpt":
            provider = ChatGPTBlogProvider(run.owner, run.stage, run.model)
            Run.objects.filter(pk=run.pk, status="running", attempts=attempt.number).update(model=provider.model)
            run.model = provider.model
        else:
            provider = ResponsesProvider() if run.provider == "openai" else FixtureProvider()
        inputs = allowed_inputs(run, today)
        if run.provider != "fixture" and not attempt.evidence:
            evidence, usage, complete = provider.research(run.stage, inputs, run.model)
            attempt.usage["research"] = usage
            if complete:
                attempt.evidence = evidence
            attempt.save(update_fields=["evidence", "usage"])
            if not complete:
                raise ProviderUnavailable("The primary-source search did not complete. Retry the stage.")
        output, usage = provider.generate(run.stage, inputs, run.model, attempt.evidence)
        attempt.usage["extraction"] = usage
        attempt.save(update_fields=["usage"])
        if output is None:
            raise ProviderUnavailable("The model did not return a complete usable result. Retry this stage.")
        payload = validate(OUTPUTS[run.stage], output)
        if run.stage == "check" and run.provider != "fixture" and inputs.get("style") and "style_feedback" not in payload:
            raise ProviderUnavailable("The reviewer omitted the writing style assessment.")
        if run.stage == "mine":
            payload["source_ids"] = []
        complete_run(run, attempt, payload, today)
    except ProviderBlocked as error:
        fail(run, attempt, "blocked", str(error))
    except ProviderUnavailable as error:
        fail(run, attempt, "failed", str(error))
    except ValidationError:
        fail(run, attempt, "failed", "The stage output or editorial inputs failed validation. Review the inputs and retry.")


def current_operation(article, run):
    state = Article.State.DRAFTING if run.stage == "write" else Article.State.CHECKING
    return (article and article.current_id == run.revision_id and article.state == state
            and article.active_run_id == run.pk)


@transaction.atomic
def complete_run(claimed, attempt, payload, today):
    article = locked_article(claimed.owner, claimed.article_id) if claimed.article_id else None
    run = Run.objects.select_for_update(of=("self",)).select_related("revision").get(pk=claimed.pk)
    if run.status != "running" or run.attempts != attempt.number:
        return
    run.output = json.loads(json.dumps(payload, default=str))
    status = "complete"
    active = current_operation(article, run)
    if run.stage == "mine":
        proposed = add_brief(run.owner, payload, key=f"proposal-{run.pk}")
        run.output["article"] = str(proposed.pk)
    elif run.stage == "write" and active:
        allowed_inputs(run, today)
        revision = save_revision(article, run.owner, payload, run.inputs, fixture=run.provider == "fixture")
        run.output["revision"] = str(revision.pk)
        queue_check(article, revision, run.owner, today)
    elif run.stage == "check":
        allowed_inputs(run, today)
        review = record_review(run, payload, today)
        # Keep the older review for audit and skip its state transition.
        if active:
            live_revision = article.live and article.live.export.revision_id == run.revision_id
            if run.inputs["purpose"] == "check" and live_revision and not review.cleared:
                save_revision(article, run.owner, run.revision.copy, run.inputs,
                              fixture=run.revision.fixture, allow_unavailable=True)
                set_state(article, Article.State.NEEDS_INPUT,
                          "The live article needs an update. Open the preceding revision for recheck findings.")
            elif (payload.get("style_feedback") and run.inputs.get("purpose") == "draft"
                  and not live_revision and not payload["reasons"] and review.claims.exists()
                  and not review.claims.exclude(finding="supported").exists()
                  and review.reasons == [payload["style_feedback"]] and run.inputs.get("corrections", 0) < 2):
                inputs = dict(run.revision.inputs, previous=run.revision.copy, correction=payload["style_feedback"],
                              corrections=run.inputs.get("corrections", 0)+1)
                correction = Run.objects.create(owner=run.owner, article=article, revision=run.revision,
                                                key=f"correct-{run.pk}", stage="write", inputs=inputs,
                                                provider=run.provider, model=model_for(article)[1])
                set_state(article, Article.State.DRAFTING, run=correction)
            elif review.cleared:
                state = Article.State.APPROVED if hasattr(run.revision, "approval") else Article.State.REVIEW
                set_state(article, state)
            else:
                set_state(article, Article.State.NEEDS_INPUT, "Resolve the editorial findings before approval.")
        elif not (article.live and article.live.export.revision_id == run.revision_id):
            status = "stale"
    else:
        status = "stale"
    mark(run, status)
    Attempt.objects.filter(pk=attempt.pk).update(status=status)


@transaction.atomic
def fail(claimed, attempt, status, message):
    article = locked_article(claimed.owner, claimed.article_id) if claimed.article_id else None
    run = Run.objects.select_for_update().get(pk=claimed.pk)
    if run.status != "running" or run.attempts != attempt.number:
        return
    mark(run, status, message)
    Attempt.objects.filter(pk=attempt.pk).update(status=status, error=message)
    if current_operation(article, run):
        set_state(article, Article.State.NEEDS_INPUT, message)


@transaction.atomic
def retry(owner, run_id):
    run = Run.objects.current().filter(owner=owner, pk=run_id).first()
    if not run:
        raise ValidationError("Choose one of your Blog runs.")
    article = locked_article(owner, run.article_id) if run.article_id else None
    run = Run.objects.select_for_update().get(pk=run_id)
    if run.status in {"running", "queued", "complete"}:
        return run
    if article and run.revision_id != article.current_id:
        if not (run.stage == "check" and article.live and article.live.export.revision_id == run.revision_id):
            raise StaleEdit("This run belongs to a superseded revision.")
    if run.attempts >= MAX_ATTEMPTS:
        raise ValidationError("Retry limit reached. Start a new stage with revised inputs.")
    mark(run, "queued")
    if article and article.current_id == run.revision_id:
        set_state(article, Article.State.DRAFTING if run.stage == "write" else Article.State.CHECKING, run=run)
    return run


def drain(at, *, provider="fixture", limit=8):
    schedule(at, provider)
    queue_due_rechecks(at, provider)
    for _ in range(limit):
        result = claim(at, provider)
        if not result:
            return
        run, attempt = result
        if attempt:
            process(run, attempt, timezone.localdate(at))
        elif run.article_id:
            with transaction.atomic():
                article = locked_article(run.owner, run.article_id)
                if current_operation(article, run):
                    set_state(article, Article.State.NEEDS_INPUT, run.error)
