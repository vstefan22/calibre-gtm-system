"""Offer selection and evidence requirements. No database or provider operations."""

from gtm.models import Offer

from .providers import RANGES, TECH


RESULT_REASONS = {
    "no_match": "No matching company confirmed under the combined TheirStack technology filter",
    "matched": "Apollo and TheirStack matched",
    "missing_company": "Company not found in TheirStack",
    "missing_technology": "Technology not found in TheirStack",
    "uncertain": "TheirStack request outcome is uncertain",
}


def ownership_rejection(row):
    """Use explicit corporate ownership only, never CRM account ownership."""
    def text(value):
        return value.strip() if isinstance(value, str) else ""

    for data in (row.payload, row.payload.get("organization")):
        if not isinstance(data, dict):
            continue
        parent = data.get("owned_by_organization")
        parent = parent if isinstance(parent, dict) else {}
        name = text(parent.get("name"))
        chain = data.get("owned_by_chain")
        ids = [data.get("owned_by_organization_id"), parent.get("id")]
        if isinstance(chain, list):
            ids.extend(chain)
        owner = next((text(i) for i in ids if text(i) and text(i) != row.organization_id), "")
        if owner or (name and name.casefold() != row.name.strip().casefold() and not any(map(text, ids))):
            label = name if name and name.casefold() != row.name.strip().casefold() else f"organization {owner}"
            return f"Disqualified — owned by another company ({label})"[:320]
    return ""


def destination_offer(source, result):
    signals = result.get("signals", {})
    other = Offer.PREBUILT if source == Offer.FIT else Offer.FIT
    source_state = signals.get(TECH[source][1], {}).get("status")
    if source_state == "detected":
        return source
    if source_state == "not_detected" and signals.get(TECH[other][1], {}).get("status") == "detected":
        return other
    return None


def sales_team_size(row):
    organization = row.payload.get("organization") or {}
    departments = row.payload.get("departmental_head_count") or organization.get("departmental_head_count")
    if isinstance(departments, dict):
        sales = departments.get("master_sales", departments.get("sales"))
        if type(sales) is int:
            return sales
    return None


def crossover_facts(row, source, destination):
    if source == destination:
        return [], ""
    low, high = RANGES[destination]
    missing = []
    if type(row.employees) is not int:
        missing.append(f"Verify total company headcount is {low}–{high}.")
    elif not low <= row.employees <= high:
        return [], "Company headcount is outside the destination offer range"
    if destination == Offer.FIT:
        sales = sales_team_size(row)
        if sales is None:
            missing.append("Verify the entire Sales department has at least 50 people.")
        elif sales < 50:
            return [], "Sales department headcount is below 50"
    return missing, ""


def review_reason(result):
    status = result["status"]
    if status in {"uncertain", "missing_company", "no_match"}:
        return result.get("reason") or RESULT_REASONS[status]
    if any(signal["status"] == "unknown" for signal in result.get("signals", {}).values()):
        return "Technology evidence is incomplete for offer routing"
    return RESULT_REASONS["missing_technology"]
