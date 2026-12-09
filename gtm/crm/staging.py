import csv
from io import StringIO
from uuid import NAMESPACE_URL, uuid5

from django.db import transaction

from gtm.intake import digest, serialize_intake

from .actions import Conflict, prospect_command
from .countries import normalize_country
from .importer import apollo_raw_summary, heading, import_snapshot, is_retired_heading, redact_anonymous_apollo_rows
from .models import ApolloImportStage, Campaign, ImportRow
from .schema import MAIN, SCHEMAS

ALIASES = {
    "company": "Company", "company name": "Company", "contact name": "Contact Name", "full name": "Contact Name",
    "title": "Buyer Role", "buyer role": "Buyer Role", "email": "Email", "industry": "Industry",
    "website": "Website", "company website": "Website", "country": "Country", "company country": "Country",
}


def snapshot_apollo(csv_text, snapshot, mapping=None, *, has_header=True, campaign=""):
    try:
        lines = list(csv.reader(StringIO(csv_text), strict=True))
    except csv.Error as exc:
        raise ValueError(f"Malformed CSV: {exc}") from exc
    if not lines or len(lines) - int(has_header) > 100:
        raise ValueError("Supply at most 100 Apollo candidates.")
    width = len(lines[0])
    retired = {index for index, name in enumerate(lines[0]) if is_retired_heading(name)} if has_header else set()
    if mapping is not None:
        if not isinstance(mapping, dict) or set(mapping) - set(ALIASES.values()) or any(
            type(index) is not int or index < 1 or index > width or index - 1 in retired for index in mapping.values()
        ) or len(set(mapping.values())) != len(mapping):
            raise ValueError("Positional mapping needs unique 1-based columns and supported CRM field names.")
        positions = {field: index-1 for field, index in mapping.items()}
    elif has_header:
        selected = [(ALIASES[heading(name)], index) for index, name in enumerate(lines[0]) if heading(name) in ALIASES]
        positions = dict(selected)
        if len(positions) != len(selected):
            raise ValueError("Apollo export has duplicate mapped columns.")
    else:
        raise ValueError("Supply an explicit positional map for an Apollo export without headers.")
    if not {"Company", "Contact Name", "Email"} <= positions.keys():
        raise ValueError("Resolve the CSV mapping for Company, Contact Name and Email.")
    headers = list(SCHEMAS[MAIN]) + ["Raw Apollo row"]
    data = []
    for raw in lines[int(has_header):]:
        retained = [value for index, value in enumerate(raw) if index not in retired]
        if len(raw) != width:
            evidence = {"raw": retained} if has_header else {}
            data.append({**evidence, "reason": "Row width does not match the CSV header or first row."})
            continue
        mapped = {field: raw[index] for field, index in positions.items()}
        mapped["Country"] = normalize_country(mapped.get("Country", ""))
        mapped["Campaign"] = campaign
        evidence = retained if has_header else apollo_raw_summary(retained)
        data.append([mapped.get(field, "") for field in SCHEMAS[MAIN]] + [evidence])
    tabs = {gid: {"headers": list(schema), "rows": []} for gid, schema in SCHEMAS.items()}
    tabs[MAIN] = {"headers": headers, "rows": data}
    return {"workbook": "apollo-stage", "snapshot": snapshot, "tabs": tabs}


@transaction.atomic
def apply_stage(payload, at, actor):
    serialize_intake()
    tab = payload["tabs"][MAIN]
    column = tab["headers"].index("Campaign")
    names = {row[column] for row in tab["rows"] if isinstance(row, list) and row[column]}
    active = set(Campaign.objects.select_for_update(no_key=True).filter(
        name__in=names, status=Campaign.Status.ACTIVE,
    ).order_by("pk").values_list("name", flat=True))
    if active != names:
        raise ValueError("The selected campaign must be Active to apply this staged import.")
    result = import_snapshot(payload, apply=True)
    if not result.get("replay"):
        rows = ImportRow.objects.filter(
            batch__workbook=payload["workbook"], batch__snapshot=payload["snapshot"], gid=MAIN,
            record_id__isnull=False, status__in=["imported", "review"],
        ).order_by("row_number")
        for imported in rows:
            if "Possible duplicate prospect" not in imported.issue:
                key = uuid5(NAMESPACE_URL, f"calibre-apollo-initialize:{imported.record_id}")
                prospect_command(imported.record_id, {"action": "initialize"}, key, at, actor)
    return result


@transaction.atomic
def schedule_stage(payload, actor):
    preview = import_snapshot(payload)
    if preview.get("replay"):
        return preview
    checksum = digest(payload)
    staged, _ = ApolloImportStage.objects.get_or_create(
        snapshot=payload["snapshot"], defaults={"digest": checksum, "payload": payload, "actor": actor},
    )
    if staged.digest != checksum:
        if staged.digest != digest({**payload, "tabs": redact_anonymous_apollo_rows(payload["tabs"])}):
            raise Conflict("The staged snapshot ID already identifies different content.")
    return {**preview, "scheduled": staged.state}


def drain_stages(at):
    for pk in ApolloImportStage.objects.filter(state="queued").values_list("pk", flat=True)[:10]:
        with transaction.atomic():
            stage = ApolloImportStage.objects.select_for_update(skip_locked=True).filter(pk=pk, state="queued").first()
            if not stage:
                continue
            try:
                stage.report = apply_stage(stage.payload, at, stage.actor)
            except ValueError as exc:
                stage.state, stage.report = "error", {"error": str(exc)}
            else:
                stage.state = "applied"
            stage.save(update_fields=["state", "report"])
