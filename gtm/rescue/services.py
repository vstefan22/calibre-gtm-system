from urllib.parse import urlsplit

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from gtm.crm.intake import register_company_lead
from gtm.intake import digest, serialize_intake
from gtm.models import Company, CompanyAlias

from .models import Candidate, CandidateAlias, Decision, Report
from .qualification import evaluate


def is_fixture_url(url):
    return (urlsplit(url).hostname or "").endswith(".example")


def browser_url(url):
    try:
        value = urlsplit(url)
        if (value.scheme == "https" and value.hostname and not value.username and not value.password
                and len(url) <= 500 and not any(char.isspace() for char in url)):
            return url
    except ValueError:
        pass
    return ""


def candidate_for(keys, name, url):
    """Call inside a serialized intake transaction."""
    aliases = list(CandidateAlias.objects.filter(key__in=keys).values_list("candidate_id", flat=True).distinct()[:2])
    if len(aliases) > 1:
        return None
    if aliases:
        candidate = Candidate.objects.get(pk=aliases[0])
    else:
        candidate, _ = Candidate.objects.get_or_create(key=keys[0], defaults={"name": name[:200], "url": url, "fixture": not settings.RESCUE_LIVE})
    if candidate.fixture == settings.RESCUE_LIVE:
        return None
    for key in keys:
        CandidateAlias.objects.get_or_create(key=key, defaults={"candidate": candidate})
    return candidate


def publisher_company(publisher):
    domain = publisher["domain"]
    alias = CompanyAlias.objects.filter(key=domain).first()
    if alias:
        return Company.objects.select_for_update().get(pk=alias.company_id)
    matches = list(Company.objects.select_for_update().filter(domain__iexact=domain)[:2])
    if len(matches) > 1:
        return None
    if matches:
        company = matches[0]
    else:
        company, _ = Company.objects.get_or_create(identity_key=f"rescue:{digest(domain)}", defaults={
            "name": publisher["name"], "domain": domain, "country": publisher["country"], "hq_verified": True,
        })
    CompanyAlias.objects.get_or_create(key=domain, defaults={"company": company})
    return company


def decide(candidate, at):
    """Record the decision and project a qualified company into CRM atomically."""
    reports = list(candidate.reports.order_by("published", "source", "external_id"))
    today = timezone.localdate(at)
    status, details = evaluate(candidate.facts, reports, today)
    if status in ("recurring", "historical"):
        publisher = candidate.facts["publisher"]
        company = publisher_company(publisher)
        if (company and (not candidate.company_id or company.pk == candidate.company_id)
                and (not company.hq_verified or company.country == publisher["country"])):
            candidate.company = company
            register_company_lead(company, at)
        else:
            status = "needs_evidence"
            details["reasons"] = ["Resolve conflicting publisher identity or headquarters evidence."]
    snapshot = {
        **details, "facts": candidate.facts, "reports": [str(row.pk) for row in reports],
        "report_data": [{
            "source": row.source, "external_id": row.external_id, "url": row.url, "author": row.author,
            "kind": row.kind, "published": row.published.isoformat(), "failure": row.failure,
            "consequence": row.consequence, "technical": row.technical, "excerpt": row.excerpt,
            "rating": row.rating, "vendor_response": row.vendor_response,
        } for row in reports],
    }
    fingerprint = digest([status, snapshot])
    latest = candidate.decisions.order_by("-created_at", "-pk").first()
    if not latest or latest.details.get("input_fingerprint") != fingerprint:
        Decision.objects.create(
            candidate=candidate, fingerprint=digest([fingerprint, str(latest.pk) if latest else ""]),
            checked_on=today, status=status, details={**snapshot, "input_fingerprint": fingerprint},
        )
    if candidate.company_id:
        from gtm.contacts.intake import rescue
        rescue(candidate.company, candidate.decisions.order_by("-created_at","-pk").first(), at)
    candidate.status, candidate.checked_on = status, today
    candidate.save(update_fields=["company", "status", "checked_on"])
    return status


@transaction.atomic
def update_evidence(candidate_id, facts, reports, at, *, product_url=""):
    from .providers import url_identity

    urls = [item["url"] for item in reports]
    for field in ("publisher", "buyer", "active", "commercial", "engineering"):
        if item := facts.get(field):
            urls.append(item["source"])
    urls.extend(item["source"] for item in facts.get("fixes", []))
    if product_url:
        urls.append(product_url)
    if not settings.RESCUE_LIVE and (any(not is_fixture_url(url) for url in urls)
            or (facts.get("publisher") and not facts["publisher"]["domain"].endswith(".example"))):
        raise ValidationError("Preview evidence requires reserved .example identities and sources.")
    serialize_intake()
    candidate = Candidate.objects.select_for_update().get(pk=candidate_id, fixture=not settings.RESCUE_LIVE)
    if product_url:
        key, canonical = url_identity(product_url)
        if not key or len(key) > 255:
            raise ValidationError("Use a stable product URL or an exact mobile store listing.")
        alias, _ = CandidateAlias.objects.get_or_create(key=key, defaults={"candidate": candidate})
        if alias.candidate_id != candidate.pk:
            raise ValidationError("That product URL already belongs to another candidate.")
        candidate.url = canonical
        candidate.save(update_fields=["url"])
    if facts:
        candidate.facts = {**candidate.facts, **facts}
        candidate.save(update_fields=["facts"])
    for report in reports:
        Report.objects.update_or_create(
            candidate=candidate, source=report["source"], external_id=report["external_id"], defaults=report,
        )
    decide(candidate, at)
    return candidate


@transaction.atomic
def refresh(candidate_id, at):
    serialize_intake()
    decide(Candidate.objects.select_for_update().get(pk=candidate_id, fixture=not settings.RESCUE_LIVE), at)
