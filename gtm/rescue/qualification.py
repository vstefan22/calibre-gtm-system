from datetime import date, timedelta

from django.conf import settings

from gtm.calendar import shift_months
from gtm.intake import MARKETS
from gtm.models import Screening

VERSION = "rescue-1"


def eligibility(facts):
    failures, missing = [], []
    publisher = facts.get("publisher") or {}
    size = publisher.get("employees")
    if publisher.get("country") and publisher["country"] not in MARKETS:
        failures.append("Publisher headquarters is outside the sourcing markets.")
    elif not publisher.get("country"):
        missing.append("Verify the publisher's headquarters.")
    if publisher.get("independent") is False:
        failures.append("The product is controlled by a corporate parent.")
    elif publisher.get("independent") is not True:
        missing.append("Verify independent ownership.")
    if size is not None and size > 50:
        failures.append("The company has more than 50 employees.")
    elif size is None and not publisher.get("small_founder_led"):
        missing.append("Document headcount or credible evidence of a small founder-led company.")
    if facts.get("shopify") is True:
        failures.append("The product is in the Shopify app ecosystem.")
    elif facts.get("shopify") is None:
        missing.append("Verify the product is outside the Shopify app ecosystem.")
    for field, message in (
        ("active", "Verify the product is live and has real users."),
        ("commercial", "Document paying customers, paid transactions, or a paid contract."),
        ("buyer", "Verify a current founder, CTO, or product lead."),
    ):
        if not facts.get(field):
            missing.append(message)
    return failures, missing


def distinct(rows):
    ids, texts, result = set(), set(), []
    for row in rows:
        key = (row.source, row.external_id)
        body = " ".join(row.excerpt.casefold().split())
        if key in ids or (body and body in texts):
            continue
        ids.add(key)
        texts.add(body)
        result.append(row)
    return result


def recurring(reports, fixes, coverage, today):
    groups = {}
    best_reason = "Find two independent reports of the same failure within 90 days, one in the last 30 days."
    for row in reports:
        if (row.technical is True and row.author and row.failure and row.consequence
                and today - timedelta(days=90) <= row.published <= today):
            groups.setdefault(row.failure.casefold(), []).append(row)
    for failure, rows in sorted(groups.items()):
        if len({row.author.casefold() for row in rows}) < 2:
            continue
        recent = [row for row in rows if row.published >= today - timedelta(days=30)]
        if not recent:
            continue
        claims = [fix for fix in fixes if fix["failure"].casefold() == failure]
        if claims:
            if any(not fix.get("released") for fix in claims):
                best_reason = "Verify the release date of the claimed fix."
                continue
            released = max(date.fromisoformat(fix["released"]) for fix in claims)
            if not any(row.published > released for row in recent):
                best_reason = "Find a recent report after the claimed fix was released."
                continue
        cutoff = today - timedelta(days=90)
        return {
            "status": Screening.Result.PASS, "failure": rows[0].failure,
            "consequence": rows[0].consequence, "reports": [str(row.pk) for row in rows],
            "comparison": comparison(reports, failure, coverage, cutoff, today), "reason": "Recurring failure verified.",
        }
    return {"status": Screening.Result.UNKNOWN, "reason": best_reason}


def comparison(reports, failure, coverage, cutoff, today):
    source = coverage.get("source")
    earlier = cutoff - timedelta(days=91)
    if (source not in settings.RESCUE_HISTORY_SOURCES or coverage.get("complete") is not True
            or coverage.get("automated") is not True or not coverage.get("start")
            or coverage["start"] > earlier.isoformat() or coverage.get("end", "") < today.isoformat()):
        return {"status": "unavailable"}
    reviews = [row for row in reports if row.source == source and row.kind == "review" and row.excerpt]
    windows = ([row for row in reviews if cutoff <= row.published <= today],
               [row for row in reviews if earlier <= row.published < cutoff])
    if any(not rows or any(row.technical is None for row in rows) for rows in windows):
        return {"status": "unavailable"}
    current, previous = [
        round(100 * sum(row.failure.casefold() == failure for row in rows) / len(rows), 1) for rows in windows
    ]
    return {"status": "available", "recent": current, "previous": previous}


def historical(reports, coverage, today):
    source = coverage.get("source")
    if source not in settings.RESCUE_HISTORY_SOURCES:
        return {"status": "disabled", "reason": "Awaiting a reliable automated six-month review source."}
    start = shift_months(today, -6)
    if not (coverage.get("complete") is True and coverage.get("automated") is True
            and coverage.get("start", "") <= start.isoformat() and coverage.get("start")
            and coverage.get("end", "") >= today.isoformat()):
        return {"status": Screening.Result.UNKNOWN, "reason": "Complete six-month review coverage is required."}
    rows = [row for row in reports if row.source == source and row.kind == "review" and row.excerpt
            and row.rating in (1, 2, 3) and start <= row.published <= today]
    technical = sum(row.technical is True for row in rows)
    if len(rows) < 10 or any(row.technical is None for row in rows):
        status, reason = Screening.Result.UNKNOWN, "At least 10 classified negative written reviews are required."
    elif technical * 2 >= len(rows):
        status, reason = Screening.Result.PASS, "At least half of negative written reviews report technical failures."
    else:
        status, reason = Screening.Result.FAIL, "Technical complaints are below 50%."
    return {"status": status, "reason": reason, "technical": technical, "negative": len(rows),
            "reports": [str(row.pk) for row in rows], "current_instability": "unverified"}


def evaluate(facts, reports, today):
    failures, missing = eligibility(facts)
    coverage = facts.get("coverage", {})
    a = recurring(distinct(reports), facts.get("fixes", []), coverage, today)
    b = historical(distinct(row for row in reports if row.source == coverage.get("source")), coverage, today)
    if failures:
        status, reasons = "rejected", failures
    elif missing:
        status, reasons = "needs_evidence", missing
    elif a["status"] == Screening.Result.PASS:
        status, reasons = "recurring", [a["reason"]]
    elif b["status"] == Screening.Result.PASS:
        status, reasons = "historical", [b["reason"]]
    else:
        status, reasons = "needs_evidence", [a["reason"], b["reason"]]
    return status, {"version": VERSION, "reasons": reasons, "recurring": a, "historical": b}
