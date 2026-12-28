import re

from django.db import transaction
from django.utils.text import slugify

from .editorial import OFFER_FACTS, OFFER_STAGES
from .models import Access, Article, Brief, Source, Suitability

SLATE = (
    ("fit", "decision", "What part of your SaaS bill can you actually remove?", "Finance and operations leads",
     "Find the spend that disappears when a workflow moves.", "A cost worksheet with retained tools and renewal dates.",
     ["List subscriptions, usage fees, and renewal dates.", "Mark which contracts or seats will actually be removed.",
      "Compare replacement build, transition, and recurring support costs over the same period."]),
    ("prebuilt", "decision", "How to evaluate customer-owned work management software", "Operations leads",
     "Test a shortlisted option with real workflows and roles.", "A workflow acceptance matrix.",
     ["Select one routine workflow and one unusual exception.", "Test access as each actual role.",
      "Export a representative dataset and record what the export preserves."]),
    ("drupal", "engineering", "What to inventory before a Drupal 7 migration", "CMS owners",
     "Build a migration inventory that makes cutover decisions easier.", "A content and URL inventory.",
     ["List content types, owners, and protected paths.", "Record a redirect or retirement decision for sample URLs.",
      "Rehearse the export and compare counts and permissions by content type."]),
    ("adobe", "decision", "What an Adobe Commerce migration needs to preserve", "Ecommerce leads",
     "Turn checkout and operational dependencies into acceptance criteria.", "An order lifecycle test matrix.",
     ["Record the edition and deployment scope used today.", "Walk a representative order from checkout to refund.",
      "Include store-specific promotions, taxes, and integrations in the rehearsal."]),
    ("rescue", "decision", "Stabilize or rebuild an application that keeps failing?", "Founders and engineering leads",
     "Identify which failures justify a targeted repair or replacement.", "A failure and ownership register.",
     ["Record a symptom, its impact, and the dependency involved.", "Find a way to reproduce one failure and observe a fix.",
      "Estimate one containment option and one replacement option using the same incident scope."]),
    ("", "engineering", "What should a software handover include?", "Technical leads taking over an application",
     "Prove the receiving team can operate and restore the app.", "A handover rehearsal checklist.",
     ["Ask the receiving team to deploy a harmless change.", "Rehearse a restore in an isolated environment.",
      "Record access owners and assign each unresolved operational risk."]),
    ("", "industry", "How to test a migration while orders keep coming in", "Commerce operations teams",
     "Reconcile changes across the cutover boundary.", "A cutover reconciliation worksheet.",
     ["Define a cutoff time and choose a reference order ledger.", "Replay late changes and check for duplicate order IDs.",
      "Assign an owner and a threshold for pausing the cutover."]),
)

EXAMPLE = "In this hypothetical worksheet, €120 plus €80 equals €200 per month."
CTA = {
    "fit": "Ask Calibre for a Free Fit Check on one workflow.",
    "prebuilt": "Register interest in the Prebuilt SaaS Shortlist.",
    "drupal": "Ask Calibre to review a proposed Drupal 7 migration scope.",
    "adobe": "Ask Calibre to review the workflows an Adobe Commerce migration must preserve.",
    "rescue": "Discuss a specific reliability problem with Calibre.",
    "": "Browse practical software delivery guides.",
}


@transaction.atomic
def seed(owner, today):
    from .services import configuration

    from gtm.styles import install
    install(owner, "blog")
    configuration(owner, lock=True)
    articles = []
    for index, (offer, category, title, reader, takeaway, artifact, steps) in enumerate(SLATE, 1):
        brief, created = Brief.objects.get_or_create(owner=owner, key=f"launch-{index}", defaults={
            "offer": offer, "offer_stage": OFFER_STAGES.get(offer, ""), "category": category,
            "title": title, "question": title, "reader": reader, "takeaway": takeaway, "artifact": artifact,
            "suitability": Suitability.PROFESSIONAL, "fixture": True,
            "research_leads": steps,
        })
        if created and offer:
            brief.sources.add(Source.objects.create(
                owner=owner, kind="offer", title=f"Preview offer facts for {offer}", provenance="Synthetic launch fixture",
                excerpt=OFFER_FACTS[offer], locator="Approved preview offer scope", access=Access.CLEARED,
                suitability=Suitability.PROFESSIONAL, permission="Synthetic material cleared for blog preview",
                checked_on=today, fixture=True,
            ))
        articles.append(Article.objects.get_or_create(brief=brief)[0])
    return articles


def draft(brief):
    offer = brief["offer"]
    item = next((entry for entry in SLATE if entry[2] == brief["title"]), None)
    if item is None:
        steps = ["Record the current workflow and assign an owner.",
                 "Test the decision against a representative case.", "Document exceptions before acting."]
    else:
        steps = item[-1]
    opening = brief["takeaway"]
    example = (f"{EXAMPLE} Record the period, currency, and whether each cost will actually disappear. "
               "A retained invoice belongs on both sides of the comparison.") if offer == "fit" else (
        "Use an invented record for the first rehearsal. Record what you expected, what happened, "
        "and what evidence would let the owner sign off.")
    boundaries = ("If a contract can only change at renewal, record the date and model the overlap explicitly. "
                  "Keep one-time implementation effort separate from recurring support.") if offer == "fit" else (
        "If the team cannot reproduce an important exception, keep that row open and agree on a fallback. "
        "Before changing production, repeat the exercise with representative data and a named decision owner.")
    offer_copy = "\n\nThe Prebuilt SaaS Shortlist is at the interest-validation stage." if offer == "prebuilt" else ""
    copy = {
        "title": brief["title"], "summary": opening, "description": opening[:300], "slug": slugify(brief["title"])[:120].strip("-") or "guide",
        "body": (f"{opening}\n\n## Build the worksheet\n\n{brief['artifact']}\n\n"
                 + "\n".join(f"{i}. {step}" for i, step in enumerate(steps, 1))
                 + f"\n\n## Rehearse a decision\n\n{example}\n\n## When to pause\n\n{boundaries}{offer_copy}"),
        "byline": "", "reviewer": "", "cta": CTA[offer], "cta_key": offer or "resources",
        "links": [], "assets": [], "claim_candidates": [EXAMPLE] if offer == "fit" else [],
    }
    return copy


def claim(wording, *, kind="judgment", locator="body", source_id="", evidence_excerpt="", calculation=None,
          finding="supported", rationale="The wording matches the illustrated exercise."):
    return {"wording": wording, "locator": locator, "kind": kind, "finding": finding, "rationale": rationale,
            "source_id": source_id, "evidence_excerpt": evidence_excerpt, "calculation": calculation,
            "context": "Synthetic editorial review", "recheck_on": ""}


def review(inputs):
    copy = inputs["copy"]
    expected = draft(inputs["brief"])
    claims = []
    reasons = []
    if not inputs["brief"]["fixture"]:
        reasons.append("This synthetic draft needs live evidence and a production writing pass.")
    for field in ("title", "summary", "description", "cta", "body"):
        if copy[field] != expected[field]:
            evidence = next((source for source in inputs["sources"] if copy[field] == source["excerpt"]), None)
            claims.append(claim(copy[field], kind="fact", locator=field,
                                source_id=evidence["id"] if evidence else "",
                                evidence_excerpt=copy[field] if evidence else "",
                                finding="supported" if evidence else "unsupported",
                                rationale="The changed wording needs its own evidence."))
    for line in copy["body"].splitlines():
        if "hypothetical worksheet" in line:
            wording = line.partition(" per month.")[0] + " per month."
            numbers = re.findall(r"€(\d+)", wording)
            if len(numbers) == 3:
                claims.append(claim(wording, kind="calculation", calculation={
                    "operation": "sum", "inputs": numbers[:2], "total": numbers[2],
                    "assumptions": "Hypothetical monthly amounts in EUR",
                }))
    if inputs["brief"]["offer"] == "prebuilt":
        wording = "The Prebuilt SaaS Shortlist is at the interest-validation stage."
        source = next((source for source in inputs["sources"] if wording in source["excerpt"]), None)
        claims.append(claim(wording, kind="offer", source_id=source["id"] if source else "",
                            evidence_excerpt=wording, rationale="Check approved interest-validation wording."))
    if not claims:
        claims.append(claim(copy["body"].splitlines()[0]))
    return {"claims": claims, "reasons": reasons}


def mine(inputs):
    note = inputs["note"].strip()
    if not note:
        note = "Which dependencies should a team verify before it accepts a software handover?"
    question = note.splitlines()[0][:215]
    return {"title": question, "reader": "Software decision owners", "question": question,
            "takeaway": "Identify the checks that make the decision defensible.",
            "artifact": "A checklist with an owner and acceptance criterion for each check.",
            "offer": "", "category": "engineering", "suitability": "unknown",
            "founder_inputs": ["Confirm the audience, channel suitability, and supporting evidence."],
            "research_leads": inputs["urls"], "source_ids": []}
