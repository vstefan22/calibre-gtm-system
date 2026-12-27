import re
from datetime import timedelta
from decimal import Decimal, DecimalException

from django.utils.dateparse import parse_date

from .models import Access, Claim, Review, Source, Suitability

OFFER_STAGES = {"prebuilt": "interest_only", "fit": "service", "drupal": "service",
                "adobe": "service", "rescue": "service"}
OFFER_FACTS = {
    "fit": "The Free Fit Check assesses whether a named workflow is worth investigating for a client-owned replacement. Savings depend on removable spend and retained dependencies.",
    "prebuilt": "The Prebuilt SaaS Shortlist is at the interest-validation stage. Invite readers to express interest. Do not promise availability, features, delivery dates or pricing.",
    "drupal": "Calibre offers Drupal 7 migration. Treat version, scope and cutover assumptions as inputs to verify.",
    "adobe": "Calibre offers Adobe Commerce migration. Verify the edition and operating dependencies before recommending a path.",
    "rescue": "Calibre offers Software Rescue. Diagnosis comes before a decision to stabilize, rebuild or replace.",
}
DEFAULT_GUIDANCE = (
    "Write to one person making a difficult software decision. Give your answer early, in ordinary language. "
    "Choose the approach that fits the question.\n"
    "For a decision story, start with what changed. Revisit one telling detail, give the tempting alternative "
    "a fair hearing and show the hidden cost that tips the decision. A dry aside is welcome when it helps.\n"
    "For an explainer, ask the question a curious newcomer would ask. Walk through a familiar analogy, then "
    "return to the actual system and show where the analogy stops working.\n"
    "For a business case, state the bet plainly. Follow one person's problem through the proposed fix. "
    "Separate the evidence from your judgment and name what would change your mind.\n"
    "Give the reader decision criteria and a worked example or checklist they can use. Show when the advice "
    "breaks down. Label illustrative inputs, ground firsthand claims in approved evidence, credit people "
    "accurately and close with one relevant next step."
)

FINDINGS = {"supported", "needs_qualification", "unsupported", "needs_author_confirmation"}
VOLATILE = {"price", "version", "support_date", "vendor_feature", "offer"}


def current_source(source, today, *, fixture=False):
    return (
        source.suitability == Suitability.PROFESSIONAL
        and source.access in {Access.PUBLIC, Access.CLEARED}
        and bool(source.permission and source.checked_on)
        and source.checked_on <= today
        and (source.expires_on is None or today < source.expires_on)
        and (fixture or not source.fixture)
        and not Source.objects.filter(previous=source).exists()
    )


def source_snapshot(rows):
    return [{"id": str(row.pk), "kind": row.kind, "title": row.title, "url": row.url,
             "excerpt": row.excerpt, "locator": row.locator, "checked_on": row.checked_on.isoformat(),
             "expires_on": row.expires_on.isoformat() if row.expires_on else ""}
            for row in rows if row.kind != "asset"]


def arithmetic_valid(calculation, wording):
    if not isinstance(calculation, dict) or not calculation.get("assumptions", "").strip():
        return False
    try:
        values = [Decimal(str(value)) for value in calculation["inputs"]]
        total = Decimal(str(calculation["total"]))
        if not values or len(values) > 30 or any(not v.is_finite() or abs(v) > 10**12 for v in [*values, total]):
            return False
        numbers = {Decimal(value.replace(",", "")) for value in re.findall(
            r"(?<![\w.])[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", wording,
        )}
        if total not in numbers or not set(values).issubset(numbers):
            return False
        operation = calculation["operation"]
        match operation:
            case "sum":
                return sum(values) == total
            case "difference":
                return len(values) == 2 and values[0] - values[1] == total
            case "multiply":
                return len(values) == 2 and values[0] * values[1] == total
            case "divide":
                return len(values) == 2 and values[0] / values[1] == total
    except (TypeError, KeyError, ValueError, DecimalException):
        return False
    return False


def record_review(run, output, today):
    revision = run.revision
    copy = revision.copy
    reasons = list(dict.fromkeys(output["reasons"]))
    sources = {str(row.pk): row for row in Source.objects.filter(owner=run.owner, pk__in=[
        item["id"] for item in run.inputs["sources"]
    ])}
    review = Review.objects.create(revision=revision, run=run, checked_on=today)
    claims = []
    for item in output["claims"]:
        finding = item["finding"]
        rationale = item["rationale"]
        source = sources.get(item["source_id"])
        wording = item["wording"]
        kind = item["kind"]
        locator = item["locator"]
        context = item["context"]
        try:
            deadline = parse_date(item["recheck_on"]) if item["recheck_on"] else None
        except ValueError:
            deadline = today

        if locator not in {"body", "title", "summary", "description", "cta"} or wording not in copy[locator]:
            finding, rationale = "unsupported", "The reviewer did not identify exact wording in this revision."
        elif kind == "calculation" and not arithmetic_valid(item["calculation"], wording):
            finding, rationale = "unsupported", "Reproduce the calculation and confirm the units and assumptions."
        elif kind not in {"example", "judgment", "calculation"} and (
            not source or not current_source(source, today, fixture=revision.fixture)
            or not item["evidence_excerpt"] or item["evidence_excerpt"] not in source.excerpt
            or source.kind in {"asset", "lead"} or not context
        ):
            finding = "unsupported"
            rationale = "Add current, blog-approved primary evidence that supports this wording."
        if kind in VOLATILE:
            due = today + timedelta(days=14 if kind in {"price", "offer"} else 30)
            deadline = min(deadline, due) if deadline else due
        if source and source.expires_on:
            deadline = min(deadline, source.expires_on) if deadline else source.expires_on
        if deadline and deadline <= today:
            finding, rationale = "unsupported", "Recheck the source or revise the time-sensitive wording."
        claims.append(Claim(review=review, wording=wording, locator=locator, kind=kind, source=source,
                            finding=finding, rationale=rationale, context=context, evidence_excerpt=item["evidence_excerpt"],
                            calculation=item["calculation"], recheck_on=deadline))
    if not claims:
        reasons.append("Identify the draft’s claims and check the article against its editorial brief.")
    for candidate in copy["claim_candidates"]:
        if candidate not in copy["body"] or not any(claim.wording == candidate for claim in claims):
            reasons.append("Check writer claim candidates against the exact copy.")
            break
    if revision.inputs.get("excluded_sources"):
        reasons.append("Resolve excluded source permissions before using this draft.")
    Claim.objects.bulk_create(claims)
    review.reasons = reasons
    review.cleared = not reasons and all(claim.finding == "supported" for claim in claims)
    review.save(update_fields=["reasons", "cleared"])
    return review


def review_issues(revision, review, today):
    if not review:
        return ["Complete fact-checking for this revision."]
    issues = list(review.reasons)
    for source in Source.objects.filter(owner=revision.actor, pk__in=revision.inputs["selected_sources"]):
        if not current_source(source, today, fixture=revision.fixture):
            issues.append(f"Refresh or replace the source: {source.title}")
    for claim in review.claims.select_related("source"):
        if claim.finding != "supported":
            issues.append(claim.rationale)
        elif (claim.recheck_on and claim.recheck_on <= today) or (
            claim.source and not current_source(claim.source, today, fixture=revision.fixture)
        ):
            issues.append(f"Recheck claim: {claim.wording}")
    return list(dict.fromkeys(issues))
