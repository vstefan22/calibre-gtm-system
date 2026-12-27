"""Ownership policy. An unsupported claim always requires an operator."""

import re
from ..providers import safe_domain
from ..qualification import ownership_rejection

RULE = "ownership-2"
ACTIVE = ("queued", "researching", "retry_pending")
REVIEW = ("needs_review", "ready_for_release")
FINISHED = ("confirmed_owned", "disqualified")


def claim_for(row):
    if not ownership_rejection(row):
        return None
    parent = {}
    ids = []
    for data in (row.payload, row.payload.get("organization")):
        if not isinstance(data, dict):
            continue
        obj = data.get("owned_by_organization")
        if isinstance(obj, dict):
            parent.update(obj)
        chain = data.get("owned_by_chain")
        ids.extend([data.get("owned_by_organization_id"), parent.get("id")])
        if isinstance(chain, list):
            ids.extend(chain)
    return dict(
        name=row.name,
        domain=row.domain,
        organization_id=row.organization_id,
        parent=str(parent.get("name") or "")[:240],
        parent_domain=safe_domain(parent.get("website_url")),
        chain=sorted({i for i in ids if isinstance(i, str) and i and i != row.organization_id}),
    )


def norm(name):
    return re.sub(r"[\W_]+", " ", name.casefold()).strip()


def classify(text, claim, source):
    """Match the direction of an explicit assertion in a single sentence."""
    child, parent = norm(claim["name"]), norm(claim["parent"])
    t = norm(text)
    if not parent or not child or child == parent or not re.search(r"\b" + re.escape(parent) + r"\b", t):
        return ""
    if re.search(
        r"\b(private equity|investment (firm|fund|manager)|venture capital|asset management|buyout fund|portfolio companies|financial sponsor)\b",
        t,
    ):
        return "financial_sponsor"
    if not re.search(r"\b" + re.escape(child) + r"\b", t):
        return ""
    a, b = (r"\b" + re.escape(s) + r"\b" for s in (child, parent))
    if re.search(r"\b(joint venture|jointly owned|joint control|50 50)\b", t):
        return "joint_venture"
    if re.search(
        r"\b(acqui\w*|owned|owns|control|subsidiary|division|parent|part of|joint venture|merger|sold|separation|spin off|spun off|divest\w*)\b",
        t,
    ) and re.search(
        r"\b(formerly|previously|proposed|proposes|announces plans|pending|intends|intention|subject to|expects|would|will|may|could|if|was|agreement to|no longer|not|divestiture|divested|sold|terminated|spin off|spun off|separation)\b",
        t,
    ):
        return "historical_or_conditional"
    if re.search(
        a
        + r" (?:is |remains )?(?:now )?(?:(?:a|an|the) )?(?:(?:wholly owned|majority owned|controlled|direct|indirect) )?(?:subsidiary|division) of "
        + b,
        t,
    ) or re.search(a + r" is (?:wholly|majority) owned by " + b, t):
        return "control"
    if re.search(b + r" (?:has )?(?:completed (?:its |the )?acquisition of|acquired) " + a, t):
        return "acquisition"
    if source == "company" and re.fullmatch(r"(?:about )?" + a + r" (?:is )?a " + b + r" company", t):
        return "company_declaration"
    if re.search(a + r" (?:is )?(?:part of " + b + r"|a " + b + r" company)", t):
        return "affiliation"
    if re.search(a + r" (?:has |is )?(?:acquired|owns|the parent company of) " + b, t):
        return "reversed"
    if re.search(
        r"\b(minority (stake|interest|investment)|commercial partnership|merchandising partner)\b",
        t,
    ):
        return "noncontrolling"
    return ""


def evaluate(claim, evidence):
    kinds = {e["kind"] for e in evidence}
    signals = {e["kind"] for e in evidence if e["source"] in {"company", "parent", "sec"}}

    def review(rel, reason):
        return "needs_review", rel, reason

    if "financial_sponsor" in kinds:
        return review(
            "financial_sponsor",
            "Possible financial sponsor. Check operational independence.",
        )
    if "joint_venture" in kinds:
        return review("joint_venture", "Shared ownership requires operator review.")
    if kinds & {"historical_or_conditional", "conflict", "ambiguous"}:
        return review(
            "conflict",
            "Historical, conditional or conflicting evidence. Check current control.",
        )

    def corroborated(left, right):
        return any(
            a.get("url") and b.get("url") and a["url"] != b["url"] and a.get("excerpt") != b.get("excerpt")
            for a in evidence
            if a["kind"] == left
            for b in evidence
            if b["kind"] in right
        )

    strong = (
        "control" in signals
        or corroborated("acquisition", {"registry_parent", "affiliation"})
        or corroborated("company_declaration", {"group_statement", "registry_parent"})
    )
    if signals & {"reversed", "noncontrolling"}:
        if kinds & {"control", "affiliation", "acquisition", "registry_parent"}:
            return review("conflict", "Contradictory relationship evidence.")
        return (
            "ready_for_release",
            "disputed",
            "Evidence challenges the claimed ownership. Verify before release.",
        )
    if strong and "operating_parent" in kinds and "company_identity" in kinds and "parent_identity" in kinds:
        return (
            "confirmed_owned",
            "operating_control",
            f"Disqualified — controlling operating company: {claim['parent']}"[:320],
        )
    if strong or kinds & {
        "subsidiary_statement",
        "group_statement",
        "ownership_statement",
        "company_declaration",
        "registry_parent",
        "affiliation",
        "acquisition",
    }:
        return review(
            "control_unresolved",
            "Relationship indicated. Confirm identity, control and parent type before deciding.",
        )
    return review("unverified", "Insufficient independent evidence of current control.")
