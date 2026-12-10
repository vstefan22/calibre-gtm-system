import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlsplit

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework.exceptions import ValidationError

from .contracts import link_url
from .editorial import current_source, review_issues
from .models import Approval, Article, Export, Measurement, Publication, Source
from .services import StaleEdit, configuration, guard, set_state


def latest_review(revision):
    return revision.reviews.filter(run__status="complete").order_by("-created_at").first()


def asset_rows(revision, today):
    ids = revision.copy["assets"]
    rows = Source.objects.filter(owner=revision.actor, pk__in=ids, kind="asset")
    allowed = [row for row in rows if row.file and row.filename and row.alt and row.file.storage.exists(row.file.name)
               and current_source(row, today, fixture=revision.fixture)]
    return allowed, len(allowed) == len(ids) and len({row.filename.casefold() for row in allowed}) == len(ids)


def approval_issues(article, revision, today):
    if not revision:
        return ["Create and fact-check a draft."]
    issues = review_issues(revision, latest_review(revision), today)
    if not asset_rows(revision, today)[1]:
        issues.append("Resolve asset permission, missing files, duplicate filenames or missing alternative text.")
    if article.reason and article.state == Article.State.NEEDS_INPUT:
        issues.append(article.reason)
    return list(dict.fromkeys(issues))


@transaction.atomic
def approve(article, owner, expected, today):
    guard(article, expected)
    configuration(owner, lock=True)
    revision = article.current
    issues = approval_issues(article, revision, today)
    if issues or article.state not in {Article.State.REVIEW, Article.State.APPROVED}:
        raise ValidationError(issues or ["Finish fact-checking and clear the editorial hold first."])
    approval, _ = Approval.objects.get_or_create(
        revision=revision, defaults={"actor": owner, "review": latest_review(revision)},
    )
    set_state(article, Article.State.APPROVED)
    return approval


def readiness(article, config, today):
    revision = article.current
    review = approval_issues(article, revision, today)
    if article.state != Article.State.APPROVED or not revision or not hasattr(revision, "approval"):
        review.append("Approve the current revision.")
    production = list(review)
    if not config.site_ready or not config.site_host:
        production.append("Mark the site ready and set its approved hostname.")
    destinations = {}
    if revision:
        if revision.fixture and not config.site_host.endswith(".test"):
            production.append("Synthetic articles require a reserved .test site for a mocked handoff.")
        for key in dict.fromkeys([revision.copy["cta_key"], *revision.copy["links"]]):
            item = config.destinations.get(key, {})
            checked = parse_date(item.get("checked_on") or "")
            url = item.get("url", "")
            if (not url or urlsplit(url).hostname != config.site_host or not item.get("checked")
                    or not checked or not today - timedelta(days=30) < checked <= today):
                production.append(f"Confirm and check the {key} destination on the approved host.")
                destinations[key] = {"url": url, "checked": False}
            else:
                destinations[key] = {**item, "checked": True}
    return review, production, destinations


def plain(value):
    return (value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace("[", "\\[").replace("]", "\\]").replace("\n", " "))


def render_markdown(revision, mode, destinations, today):
    copy = revision.copy
    lines = ["# " + plain(copy["title"]), ""]
    if revision.fixture:
        lines.extend(["> Fixture-generated preview article. Synthetic editorial checks and example data.", ""])
    if mode == "review":
        lines.extend(["> Prelaunch review package. Check destination mappings before publication.", ""])
    lines.extend([f"Revision: {revision.pk}", f"Suggested slug: {copy['slug']}",
                  "Page description: " + plain(copy["description"]), "Summary: " + plain(copy["summary"])])
    for key in ("byline", "reviewer"):
        if copy[key]:
            lines.append(f"{key.title()}: {plain(copy[key])}")
    lines.extend(["", copy["body"], "", "## Next step", ""])
    key = copy["cta_key"]
    item = destinations[key]
    cta = plain(copy["cta"])
    lines.append(f"[{cta}](<{item['url']}>)" if item["checked"] else
                 f"{cta} (pending {key} destination{', suggested ' + plain(item['url']) if item['url'] else ''})")
    for key in dict.fromkeys(copy["links"]):
        item = destinations[key]
        lines.append(f"- [{key.replace('_', ' ').title()}](<{item['url']}>)" if item["checked"] else
                     f"- Pending {key} destination" + (f" (suggested {plain(item['url'])})" if item["url"] else ""))
    review = latest_review(revision)
    public_sources = {claim.source_id: claim.source for claim in review.claims.select_related("source")
                      if claim.source and claim.source.access == "public" and claim.source.url}
    if public_sources:
        lines.extend(["", "## Sources", ""])
        for source in public_sources.values():
            lines.append(f"- [{plain(source.title)}](<{source.url}>)")
    assets, _ = asset_rows(revision, today)
    if assets:
        lines.extend(["", "## Asset manifest", ""])
        for asset in assets:
            lines.append(f"- {plain(Path(asset.filename).name)} — {plain(asset.alt)}")
    return "\n".join(lines) + "\n"


@transaction.atomic
def build_export(article, owner, expected, mode, today):
    guard(article, expected)
    config = configuration(owner, lock=True)
    review, production, destinations = readiness(article, config, today)
    issues = review if mode == "review" else production
    if issues:
        raise ValidationError(issues)
    revision = article.current
    contents = render_markdown(revision, mode, destinations, today)
    fingerprint = sha256(json.dumps([mode, config.site_host, destinations, contents], sort_keys=True).encode()).hexdigest()
    result, _ = Export.objects.get_or_create(
        revision=revision, fingerprint=fingerprint,
        defaults={"mode": mode, "contents": contents, "destinations": destinations},
    )
    return result


@transaction.atomic
def confirm_publication(article, owner, data, at):
    expected = data["revision"]
    url = link_url(data["url"])
    current = article.live
    checklist = {key: data[key] for key in ("accessible", "links_work", "crawlability", "canonical", "sitemap")}
    same_package = current and current.export_id == data["export"] and current.export.revision_id == expected
    if (same_package and current.url == url and current.published_at == data["published_at"]
            and current.checklist == checklist):
        return current
    if not same_package:
        guard(article, expected)
    if article.live_id != data["previous"]:
        raise StaleEdit("The recorded publication changed. Reload the publication history.")
    if not data["accessible"] or not data["links_work"]:
        raise ValidationError("Confirm that the live page and its links are accessible.")
    if data["published_at"] > at:
        raise ValidationError("Enter the actual publication date and time.")
    config = configuration(owner, lock=True)
    if not config.site_ready or not config.site_host or urlsplit(url).hostname != config.site_host:
        raise ValidationError("The live URL must use the approved website host after the site is ready.")
    if same_package:
        export = current.export
        if export.revision.fixture and not config.site_host.endswith(".test"):
            raise ValidationError("Synthetic articles require a reserved .test site for a mocked handoff.")
    else:
        export = build_export(article, owner, expected, "production", timezone.localdate(at))
        if export.pk != data["export"]:
            raise StaleEdit("The production package changed. Export the current package before confirming publication.")
    publication = Publication.objects.create(
        export=export, article=article, previous=current, url=url, published_at=data["published_at"], actor=owner,
        checklist=checklist,
    )
    article.live = publication
    article.save(update_fields=["live"])
    return publication


def record_measurement(publication, owner, values, today):
    data = dict(values)
    attribution = data.pop("attribution")
    evidence = data.pop("evidence")
    notes = data.pop("notes")
    observed_on = data.pop("observed_on")
    if observed_on > today:
        raise ValidationError("Enter the date you observed the numbers.")
    if attribution != "unknown" and (not evidence or not data.get("qualified_inquiries")):
        raise ValidationError("Record a qualified inquiry and the evidence for its attribution.")
    return Measurement.objects.create(
        publication=publication, actor=owner, observed_on=observed_on, metrics=data,
        attribution=attribution, evidence=evidence, notes=notes,
    )
