"""Ordered commercial rules. Contact information is deliberately absent from this interface."""

import re

FINANCE = "CFO|Finance Director|VP Finance|Head of Finance"
OPS = "COO|VP Operations|Director of Operations|Head of Operations|Operations Lead"
EXEC = "CEO|Owner|Founder|Co-Founder|President|Managing Director"
TECH = "CIO|IT Director|Head of Business Systems|CTO|Business Systems Director"
PRODUCT = "CPO|VP Product|Product Director|Head of Product|Product Lead"
ENGINEERING = "CTO|VP Engineering|Head of Engineering|Engineering Director"
DIGITAL = "Digital Director|Head of Digital|Marketing Director|Marketing Lead|Head of Marketing|Communications Director"
SYSTEMS = "Platform Owner|Platform Administrator|Salesforce Administrator|Business Systems Manager|Implementation Manager|Administrator"
DEPT = {
    "sales": "CRO|VP Sales|VP Revenue Operations|Head of Revenue Operations|Head of Sales Operations|Sales Director",
    "marketing": "CMO|VP Marketing|Marketing Director|Head of Marketing",
    "operations": OPS
    + "|PMO Director|Director of Project Management|Head of Delivery|Workflow Lead|Workflow Owner",
    "support": "VP Customer Experience|Head of Customer Support",
    "hr": "Chief People Officer|HR Director|Head of Talent Acquisition",
}
BASE = {
    "fit": [FINANCE, OPS + "|Managing Director", EXEC, TECH, SYSTEMS],
    "prebuilt": [OPS, DEPT["operations"], FINANCE, EXEC, TECH, SYSTEMS],
    "drupal": [DIGITAL, TECH, EXEC + "|COO"],
    "rescue": [EXEC, ENGINEERING, PRODUCT],
}
PROFILES = {
    "prebuilt": {
        "monday": [
            "COO",
            "VP Operations|Director of Operations|Head of Operations",
            "Director of Project Management|PMO Director",
            "CFO",
            "CEO",
            "IT Director|Business Systems Director",
        ]
    },
    "drupal": {
        "owner-operated": ["Owner|Managing Director", "Marketing Lead", "IT Lead"],
        "nonprofit": [
            "Communications Director|Digital Director|Head of Digital",
            "Executive Director|Secretary General",
            "IT Director",
        ],
        "association": [
            "Membership Director|Digital Director|Head of Membership",
            "Executive Director|Secretary General",
            "IT Director",
        ],
        "university": [
            "Director of Web Services|Digital Director",
            "CIO|IT Director",
            "Administrative Director|Provost",
        ],
        "government": [
            "Digital Services Director",
            "IT Director|CIO",
            "Department Director|Program Director",
        ],
        "publisher": [
            "Digital Director|Head of Publishing Technology",
            "CTO",
            "Managing Director",
        ],
    },
    "rescue": {
        "startup": ["Founder|CEO", "CTO", "Head of Product"],
        "established": [PRODUCT, ENGINEERING, "CEO"],
        "outsourced": ["Founder|CEO", "COO", "Product Director"],
        "consumer": ["CEO|Head of Product", "CTO", "Head of Engineering"],
        "non-technology": ["Business Director|COO", "CEO", "IT Director|CTO"],
        "infrastructure": ["CTO|VP Engineering", "Head of Product", "CEO|COO"],
    },
}
CONTEXT = {
    "drupal": {
        "marketing": DIGITAL,
        "ecommerce": "Ecommerce Director|Head of Digital Commerce",
        "membership": "Membership Director|Head of Membership",
        "portal": "Customer Operations Director|Digital Services Director",
        "public services": "Digital Services Director",
        "publishing": "Head of Publishing Technology|Digital Director",
        "internal operations": OPS + "|IT Director",
        "education": "Director of Web Services",
        "fundraising": "Development Director|Fundraising Director",
    },
    "rescue": {
        "checkout": "CEO|COO|Product Director",
        "payment": "CEO|COO|Product Director",
        "crash": "CTO|Head of Engineering",
        "workflow": "Head of Product",
        "sync": "CTO|Engineering Director",
        "account access": "Product Director|CTO",
        "widespread": "CEO|CPO",
        "outsourced": "CEO|COO",
    },
    "prebuilt": {"client delivery": "Head of Delivery|Managing Director", **DEPT},
    "fit": DEPT,
}
ALIASES = {
    "chief executive officer": "ceo",
    "chief financial officer": "cfo",
    "chief operating officer": "coo",
    "chief technology officer": "cto",
    "chief information officer": "cio",
    "chief product officer": "cpo",
    "chief revenue officer": "cro",
    "chief marketing officer": "cmo",
    "operations director": "director of operations",
    "director of finance": "finance director",
    "director of marketing": "marketing director",
    "director of digital": "digital director",
    "director of communications": "communications director",
    "director of it": "it director",
    "director of product": "product director",
}


def normalize(title):
    raw = re.sub(
        r"\s+",
        " ",
        title.lower()
        .replace("vice president", "vp")
        .replace("revops", "revenue operations")
        .replace(",", " ")
        .replace("vp of ", "vp "),
    ).strip()
    return ALIASES.get(raw, raw)


def matches(role, group):
    return role in [normalize(name) for name in group.split("|")]


def defaults(offer):
    return {
        "hierarchy": BASE[offer],
        "profiles": PROFILES.get(offer, {}),
        "context": CONTEXT[offer],
    }


def context(offer, facts, lead):
    ctx = {
        k: facts[k]
        for k in (
            "structure",
            "function",
            "purpose",
            "problem",
            "purchasing",
            "buying_domain",
            "parent",
            "industry",
            "product",
        )
        if isinstance(facts.get(k), str)
    }
    software = (lead.software or facts.get("software") or "") if lead else ""
    ctx.update(software=software, employees=lead.employee_count if lead else None)
    if lead and lead.industry:
        ctx.setdefault("industry", lead.industry)
    if "salesforce" in software.lower():
        ctx.setdefault("function", "sales")
    if "monday" in software.lower():
        ctx.setdefault("function", "operations")
    if offer == "drupal":
        assessment = facts.get("assessment", {})
        text = " ".join(
            str(assessment.get(key, ""))
            for key in ("organization_type", "purpose", "reason")
        ).lower()
        for kind in (
            "nonprofit",
            "association",
            "university",
            "government",
            "publisher",
            "owner-operated",
        ):
            if kind in text:
                ctx.setdefault("structure", kind)
        for purpose in CONTEXT["drupal"]:
            if purpose in text:
                ctx.setdefault("purpose", purpose)
    if offer == "rescue":
        symptoms = " ".join(
            str(x.get("failure", "")) for x in facts.get("report_data", [])
        ).lower()
        for word in (
            "checkout",
            "payment",
            "crash",
            "workflow",
            "sync",
            "account access",
            "widespread",
        ):
            if word in symptoms:
                ctx.setdefault("problem", word)
    if (
        offer == "prebuilt"
        and "agency" in ctx.get("industry", "").lower()
        and "client delivery" in str(facts.get("workflow", "")).lower()
    ):
        ctx["function"] = "client delivery"
    return ctx


def assess(offer, title, ctx, evidence, rules, version):
    role = normalize(title)
    if not role or evidence.get("irrelevant"):
        return None
    profile = ctx.get("structure", "")
    if offer == "prebuilt" and "monday" in ctx.get("software", "").lower():
        profile = "monday"
    hierarchy = rules["profiles"].get(profile, []) + list(rules["hierarchy"])
    topic = ctx.get(
        {"rescue": "problem", "drupal": "purpose"}.get(offer, "function"), ""
    )
    related = rules["context"].get(topic, "")
    if offer == "fit":
        hierarchy.insert(3, related or DEPT["operations"])
    elif related and (offer != "prebuilt" or topic != "operations"):
        hierarchy.insert(0, related)
    if offer == "drupal":
        hierarchy.append(
            "Executive Director|Secretary General|Director of Web Services|Web Director|IT Lead"
        )
    authority = evidence.get("procurement") is True
    owns = evidence.get("owns") is True
    group = next((g for g in hierarchy if matches(role, g)), None)
    if not (authority or owns or group) or (
        matches(role, SYSTEMS) and not (authority or owns)
    ):
        return None
    if not group:
        group = title
        hierarchy.append(group)
    responsibilities = []
    if authority or matches(
        role, FINANCE + "|" + EXEC + "|Executive Director|Secretary General"
    ):
        responsibilities.append("Economic buyer")
    if matches(role, TECH + "|" + ENGINEERING + "|" + SYSTEMS):
        responsibilities.append("Technical decision-maker")
    if (
        owns
        or not responsibilities
        or matches(role, OPS + "|Founder|Owner|CEO|Executive Director")
    ):
        responsibilities.append("Business owner")
    override = ""
    if authority:
        override = "Documented purchasing responsibility"
    elif owns:
        override = "Direct ownership of the affected outcome"
    elif related and matches(role, related) and hierarchy[0] == related:
        override = f"Responsible for {topic}"
    size = ctx.get("employees") or 0
    preferred = (
        EXEC
        if 0 < size <= 20
        else "CEO|COO|" + related
        if 20 < size <= 50
        else OPS + "|CFO|CEO"
        if 50 < size <= 100
        else related + "|CFO|COO"
        if 100 < size <= 250
        else related + "|" + TECH
        if size > 250
        else ""
    )
    rationale = (
        f"{title} matches {offer} {profile if profile in rules['profiles'] else 'default'} hierarchy. "
        + (override or "No documented reason to change the default order.")
    )
    return dict(
        role=title,
        version=version,
        hierarchy=hierarchy,
        matched=group,
        responsibilities=responsibilities,
        override=override,
        rationale=rationale,
        procurement=authority,
        owns=owns,
        function=matches(role, related),
        unit=evidence.get("unit") is True,
        size=matches(role, preferred),
        senior=evidence.get("senior") is True,
    )


def order(rows):
    def key(row):
        d = row.decision
        return (
            not d["procurement"],
            not d["owns"],
            d["hierarchy"].index(d["matched"]),
            not d["function"],
            not d["unit"],
            not d["size"],
            not d["senior"],
            row.person.person,
        )

    pending = sorted(rows, key=key)
    result = []
    covered = set()
    while pending and len(result) < 3:
        choice = next(
            (x for x in pending if set(x.decision["responsibilities"]) - covered),
            pending[0],
        )
        result.append(choice)
        covered.update(choice.decision["responsibilities"])
        pending.remove(choice)
    return result + pending


def imported_role(offer, title):
    """The original reserved import contract includes verified descriptive roles."""
    if offer not in BASE:
        return False
    if normalize(title) in (
        "workflow lead",
        "operations lead",
        "founder and workflow owner",
    ):
        return True
    return bool(assess(offer, title, {}, {}, defaults(offer), 1))
