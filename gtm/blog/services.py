import json
import re
from hashlib import sha256
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.text import slugify
from rest_framework.exceptions import ValidationError

from gtm.clock import now
from gtm.linkedin.models import Brief as LinkedInBrief, Material

from .contracts import BriefInput, CopyInput, link_url
from .editorial import OFFER_FACTS, OFFER_STAGES, current_source, source_snapshot
from .models import (
    Access, Article, BlogSettings, Brief, Feedback, LinkedInShare, Revision, Run, Source, Suitability, VoiceVersion,
)


class StaleEdit(ValidationError):
    pass


def configuration(owner, *, lock=False):
    row, _ = BlogSettings.objects.get_or_create(owner=owner)
    return BlogSettings.objects.select_for_update().get(pk=row.pk) if lock else row


def voice_for(config):
    voice = config.voices.order_by("-number").first()
    if voice:
        return voice
    return VoiceVersion.objects.get_or_create(
        settings=config, number=1, defaults={"guidance": ""},
    )[0]


def validate(form, data):
    serializer = form(data=data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def string_ids(values):
    return [str(value) for value in dict.fromkeys(values)]


def sources_for(owner, ids):
    ids = string_ids(ids)
    rows = Source.objects.filter(owner=owner, pk__in=ids).in_bulk()
    source_map = {str(key): row for key, row in rows.items()}
    if len(rows) != len(ids):
        raise ValidationError("Select sources from your Blog library.")
    return [source_map[key] for key in ids]


def exclude_old_briefs(owner, question, title, *, exclude=None):
    def words(value):
        return set(re.findall(r"\w+", value.casefold())) - {"how", "to", "a", "the", "what", "you", "should"}

    for row in Brief.objects.filter(owner=owner, offer__in=["", *OFFER_STAGES]).exclude(pk=exclude).select_related("article").order_by("created_at"):
        for new, old in [(question, row.question), (title, row.title)]:
            left, right = words(new), words(old)
            if slugify(new) == slugify(old) or (left and right and len(left & right) / len(left | right) >= .7):
                return row.article
    return None


@transaction.atomic
def add_brief(owner, data, *, key="", linkedin=None, fixture=False):
    configuration(owner, lock=True)
    values = dict(validate(BriefInput, data))
    source_ids = values.pop("source_ids")
    sources = sources_for(owner, source_ids)
    digest = sha256(f"{values['title']}\n{values['question']}".casefold().encode()).hexdigest()
    key = key or f"manual-{digest}"
    previous = Brief.objects.filter(owner=owner, key=key).select_related("article").first()
    if previous:
        if previous.offer and previous.offer not in OFFER_STAGES:
            raise ValidationError("This brief belongs to a retired offer.")
        return previous.article
    overlap = exclude_old_briefs(owner, values["question"], values["title"])
    brief = Brief.objects.create(owner=owner, key=key, overlap=overlap, linkedin=linkedin, fixture=fixture,
                                 offer_stage=OFFER_STAGES.get(values.get("offer"), ""), **values)
    brief.sources.set(sources)
    return Article.objects.create(brief=brief)


@transaction.atomic
def update_brief(article, owner, data, version):
    if article.current_id or article.runs.filter(status__in=["queued", "running"]).exists():
        raise ValidationError("Use revision edits once drafting has started.")
    values = dict(validate(BriefInput, data))
    rows = sources_for(owner, values.pop("source_ids"))
    brief = article.brief
    if brief.version != version:
        raise StaleEdit("The brief changed. Reload it before saving.")
    Feedback.objects.create(article=article, actor=owner, kind="brief", text=json.dumps({
        **snapshot_brief(brief), "sources": string_ids(brief.sources.values_list("pk", flat=True)),
    }))
    overlap = exclude_old_briefs(owner, values["question"], values["title"], exclude=brief.pk)
    brief.version += 1
    brief.overlap = overlap
    for field, value in values.items():
        setattr(brief, field, value)
    brief.offer_stage = OFFER_STAGES.get(brief.offer, "")
    brief.save()
    brief.sources.set(rows)
    set_state(article, Article.State.BRIEF)


def import_linkedin(owner, brief_id, suitability):
    if suitability != Suitability.PROFESSIONAL:
        raise ValidationError("Only confirmed professional LinkedIn topics can enter the Blog queue.")
    original = get_object_or_404(LinkedInBrief, pk=brief_id, batch__owner=owner)
    return add_brief(owner, {
        "title": original.angle, "reader": original.reader, "question": original.angle,
        "takeaway": original.takeaway, "category": "engineering", "suitability": suitability,
        "artifact": "A checklist or worked example for the reader’s decision.",
        "founder_inputs": ["Select evidence with explicit Blog permission. Review the expanded article angle."],
    }, key=f"linkedin-{original.pk}", linkedin=original)


@transaction.atomic
def save_settings(owner, data, today):
    config = configuration(owner, lock=True)
    values = dict(data)
    if values.pop("version") != config.version:
        raise StaleEdit("Blog settings changed. Reload them before saving.")
    voice = voice_for(config)
    samples = values.pop("samples", voice.samples)
    guidance = values.pop("guidance", voice.guidance)
    if values.get("site_host", config.site_host) != config.site_host and "destinations" not in values:
        values["destinations"] = {}
    if "destinations" in values:
        values["destinations"] = {
            key: {
                "url": item["url"], "checked": item["checked"],
                "checked_on": (today.isoformat() if item.get("rechecked") or
                               item["url"] != config.destinations.get(key, {}).get("url") or
                               not config.destinations.get(key, {}).get("checked")
                               else config.destinations[key].get("checked_on", ""))
                if item["checked"] else "",
            }
            for key, item in values["destinations"].items()
        }
    if "source_ids" in values:
        values["source_ids"] = string_ids(row.pk for row in sources_for(owner, values["source_ids"]))
    for field, value in values.items():
        setattr(config, field, value)
    if config.site_ready and not config.site_host:
        raise ValidationError("Set the approved website host before marking the site ready.")
    if samples != voice.samples or guidance != voice.guidance:
        config.voices.create(number=voice.number + 1, samples=samples, guidance=guidance)
    config.version += 1
    config.save()
    return config


@transaction.atomic
def add_source(owner, data, today):
    configuration(owner, lock=True)
    values = dict(data)
    previous = values.pop("previous", None)
    if previous:
        values["previous"] = get_object_or_404(Source, pk=previous, owner=owner)
        if Source.objects.filter(previous_id=previous).exists():
            raise StaleEdit("This source already has a newer version.")
    if values.get("url"):
        values["url"] = link_url(values["url"])
    checked = values.get("checked_on")
    expires = values.get("expires_on")
    if (checked and checked > today) or (checked and expires and expires <= checked):
        raise ValidationError("Enter a completed check and an expiry after that check.")
    access = values.get("access", Access.PRIVATE)
    if access != Access.PRIVATE and (
        not values.get("permission") or not checked or values.get("suitability") != Suitability.PROFESSIONAL
    ):
        raise ValidationError("Public use requires professional suitability, a completed check and Blog permission.")
    if access == Access.PUBLIC and not values.get("url"):
        raise ValidationError("A public source requires its canonical URL.")
    if upload := values.get("file"):
        if values["kind"] != "asset" or upload.size > 10 * 1024 * 1024:
            raise ValidationError("Upload an asset of up to 10 MB.")
        filename = Path(upload.name).name
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._ -]{0,199}", filename):
            raise ValidationError("Use a plain asset filename.")
        values["filename"] = filename
    return Source.objects.create(owner=owner, **values)


def locked_article(owner, article_id):
    return get_object_or_404(Article.objects.select_for_update(of=("self",)).select_related(
        "brief", "current", "live", "live__export",
    ), pk=article_id, brief__owner=owner)


def guard(article, expected):
    if article.current_id != expected:
        raise StaleEdit("The current revision changed. Reload the article before continuing.")


def set_state(article, state, reason="", *, run=None):
    article.state = state
    article.reason = reason
    article.active_run = run
    article.save(update_fields=["state", "reason", "active_run"])



def snapshot_brief(brief):
    return {key: getattr(brief, key) for key in ("title", "reader", "question", "takeaway", "artifact", "category",
                                               "offer", "offer_stage", "research_leads", "founder_inputs",
                                               "suitability", "fixture")}


def model_for(article=None):
    if article and article.brief.fixture:
        return "fixture", "fixture-v1"
    if settings.BLOG_PROVIDER == "openai_chatgpt":
        return "openai_chatgpt", ""
    if settings.BLOG_PROVIDER == "openai":
        return "openai", settings.BLOG_MODEL
    return "fixture", "fixture-v1"


def editorial_now():
    return timezone.now() if model_for()[0] == "openai_chatgpt" else now()


def writing_inputs(article, today, direction="", *, purpose="draft", selected=None):
    config = configuration(article.brief.owner)
    voice = voice_for(config)
    brief = article.brief
    provider, model = model_for(article)
    ids = (selected if selected is not None else
           list(brief.sources.values_list("pk", flat=True)) + config.source_ids)
    rows = sources_for(brief.owner, ids)
    eligible = [row for row in rows if current_source(row, today, fixture=provider == "fixture")]
    instructions = list(article.feedback.filter(kind="topic").order_by("-created_at").values_list("text", flat=True)[:5])
    return provider, model, {
        "brief": snapshot_brief(brief), "offer_facts": OFFER_FACTS.get(brief.offer, ""),
        "voice": {"id": str(voice.pk), "guidance": voice.guidance, "samples": voice.samples},
        "sources": source_snapshot(eligible), "selected_sources": string_ids(ids),
        "excluded_sources": string_ids(row.pk for row in rows if row not in eligible),
        "assets": [{"id": str(row.pk), "filename": row.filename, "alt": row.alt}
                   for row in eligible if row.kind == "asset" and row.file and row.alt],
        "direction": direction, "topic_guidance": instructions, "purpose": purpose,
        "previous": article.current.copy if article.current else None, "prompt_version": 1,
    }


def save_revision(article, actor, copy, inputs, *, fixture=False, allow_unavailable=False):
    copy = dict(validate(CopyInput, copy))
    ids = string_ids(copy["assets"])
    allowed = {item["id"] for item in inputs["assets"]}
    if not allow_unavailable and set(ids) - allowed:
        raise ValidationError("Select current Blog assets with publication permission and alt text.")
    copy["assets"] = ids
    if article.brief.offer and copy["cta_key"] not in {article.brief.offer, "contact", "resources"}:
        raise ValidationError("Use a next step that matches the article’s offer or a general resource.")
    revision = Revision.objects.create(
        article=article, actor=actor, previous=article.current, voice_id=inputs["voice"]["id"],
        number=article.current.number + 1 if article.current else 1, copy=copy,
        inputs={key: value for key, value in inputs.items() if key != "previous"}, fixture=fixture,
    )
    article.current = revision
    article.save(update_fields=["current"])
    return revision


def queue_check(article, revision, owner, today, *, recheck=False, direction=""):
    provider, model = ("fixture", "fixture-v1") if revision.fixture else model_for(article)
    if not revision.fixture and provider == "fixture":
        provider, model = "openai", settings.BLOG_MODEL
    inputs = revision.inputs
    if recheck:
        _, _, inputs = writing_inputs(
            article, today, purpose="check", selected=revision.inputs["selected_sources"],
        )
    else:
        inputs = {**inputs, "sources": source_snapshot([
            row for row in sources_for(owner, [item["id"] for item in inputs["sources"]])
            if current_source(row, today, fixture=revision.fixture)
        ])}
    inputs.update(voice=revision.inputs["voice"], style=revision.inputs.get("style", {}))
    key = f"check-{revision.pk}" + (f"-{today.isoformat()}" if recheck else "")
    run, _ = Run.objects.get_or_create(owner=owner, key=key, defaults={
        "article": article, "revision": revision, "provider": provider, "model": model, "stage": "check",
        "inputs": {**inputs, "copy": revision.copy, "direction": direction or inputs["direction"]},
    })
    if run.status in {"queued", "running"}:
        set_state(article, Article.State.CHECKING, run=run)
    return run


@transaction.atomic
def edit_article(article, owner, data, today):
    guard(article, data["revision"])
    if article.brief.suitability != Suitability.PROFESSIONAL:
        raise ValidationError("Confirm that the brief is suitable for the Blog before editing copy.")
    explicit = data.get("source_ids")
    selected = explicit if explicit is not None else article.current.inputs["selected_sources"] if article.current else None
    _, _, inputs = writing_inputs(article, today, data["instruction"], selected=selected)
    if article.current:
        inputs["voice"] = article.current.inputs["voice"]
        inputs["style"] = article.current.inputs.get("style", {})
    revision = save_revision(article, owner, data["copy"], inputs,
                             fixture=article.current.fixture if article.current else article.brief.fixture)
    Feedback.objects.create(article=article, revision=revision, actor=owner, kind="edit", text=data["instruction"])
    queue_check(article, revision, owner, today)
    return revision


@transaction.atomic
def feedback(article, owner, data, today):
    from .jobs import queue_draft

    guard(article, data["revision"])
    kind, text = data["kind"], data["text"]
    if kind == "hold":
        set_state(article, Article.State.NEEDS_INPUT, text)
    elif kind == "revision":
        queue_draft(article, owner, today, direction=text)
    elif kind == "recheck":
        if not article.current:
            raise ValidationError("Create a draft before rechecking.")
        queue_check(article, article.current, owner, today, recheck=True, direction=text)
    elif kind == "voice":
        config = configuration(owner, lock=True)
        voice = voice_for(config)
        save_settings(owner, {"version": config.version, "guidance": f"{voice.guidance}\n{text}".strip()}, today)
    return Feedback.objects.create(article=article, revision=article.current, actor=owner, kind=kind, text=text)


@transaction.atomic
def share_with_linkedin(owner, today, *, article_id=None, source_id=None):
    # LinkedIn receives reference material only. Its existing decisions and approvals stay independent.
    configuration(owner, lock=True)
    if article_id:
        article = get_object_or_404(Article.objects.select_related("brief"), pk=article_id, brief__owner=owner)
        brief = article.brief
        if brief.suitability != Suitability.PROFESSIONAL or brief.fixture or brief.founder_inputs:
            raise ValidationError("Resolve the brief’s professional suitability and founder inputs before sharing.")
        key = f"brief-{brief.pk}-{brief.version}"
        values = {
            "kind": Material.Kind.NOTE, "title": brief.title[:200],
            "excerpt": f"{brief.question}\nReader: {brief.reader}\nTakeaway: {brief.takeaway}",
            "provenance": f"Blog brief {brief.pk} v{brief.version}",
        }
    else:
        source = get_object_or_404(Source, pk=source_id, owner=owner)
        if not current_source(source, today) or source.kind in {"asset", "lead"}:
            raise ValidationError("Choose current professional Blog evidence with explicit public-use permission.")
        key = f"source-{source.pk}"
        values = {
            "kind": Material.Kind.PUBLIC if source.access == Access.PUBLIC else Material.Kind.NOTE,
            "title": source.title, "excerpt": source.excerpt, "url": source.url,
            "provenance": f"Blog source {source.pk}", "retrieved_on": source.checked_on,
        }
    existing = LinkedInShare.objects.filter(owner=owner, key=key).first()
    if existing:
        return existing
    material = Material.objects.create(owner=owner, **values)
    return LinkedInShare.objects.create(owner=owner, key=key, material=material)
