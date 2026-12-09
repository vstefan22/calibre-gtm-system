import hashlib
import json
import re

from django.db import migrations


FIELD = re.compile(r"\bicp[\s_-]+fit\b", re.IGNORECASE)


def retired(name):
    return bool(FIELD.fullmatch(str(name).strip()))


def apollo_summary(values):
    return {"formula_detected": any(isinstance(value, str) and value.lstrip().startswith("=") for value in values)}


def redact_report(report):
    changed = False
    for issue in report.get("issues", []):
        message = FIELD.sub("retired CRM column", issue["message"])
        if message != issue["message"]:
            issue["message"] = message
            changed = True
    return changed


def redact_icp_fit(apps, schema_editor):
    database = schema_editor.connection.alias
    ImportRow = apps.get_model("crm", "ImportRow")
    ImportBatch = apps.get_model("crm", "ImportBatch")
    ApolloImportStage = apps.get_model("crm", "ApolloImportStage")

    rows = ImportRow.objects.using(database).filter(gid="0").select_related("batch")
    for row in rows.iterator():
        cells = row.raw.get("cells", {})
        values = row.raw.get("values")
        cleaned = {name: value for name, value in cells.items() if not retired(name)}
        if row.batch.workbook == "apollo-stage" and isinstance(cleaned.get("Raw Apollo row"), list):
            # Old raw CSV arrays have no saved headers. Keep named cells and the validation result.
            cleaned["Raw Apollo row"] = apollo_summary(cleaned["Raw Apollo row"])
        if cleaned != cells:
            row.raw = {"cells": cleaned}
        elif isinstance(values, dict):
            row.raw["values"] = {
                name: value for name, value in values.items()
                if not retired(name) and (name != "raw" or row.batch.workbook != "apollo-stage")
            }
        issue = FIELD.sub("retired CRM column", row.issue)
        redacted = cleaned != cells or row.raw.get("values") != values
        if redacted or issue != row.issue:
            row.issue = issue
            row.save(using=database, update_fields=["raw", "issue"])

    for batch in ImportBatch.objects.using(database).filter(report__issues__isnull=False).iterator():
        if redact_report(batch.report):
            batch.save(using=database, update_fields=["report"])

    for stage in ApolloImportStage.objects.using(database).iterator():
        tab = stage.payload["tabs"]["0"]
        headers = tab["headers"]
        retired_indexes = {index for index, name in enumerate(headers) if retired(name)}
        rows = []
        for row in tab["rows"]:
            if isinstance(row, list):
                row = [
                    apollo_summary(value) if index < len(headers) and headers[index] == "Raw Apollo row"
                    and isinstance(value, list) else value
                    for index, value in enumerate(row) if index not in retired_indexes
                ]
            elif isinstance(row, dict):
                row = {name: value for name, value in row.items() if name != "raw" and not retired(name)}
            rows.append(row)
        tab["headers"] = [name for index, name in enumerate(headers) if index not in retired_indexes]
        tab["rows"] = rows
        stage.digest = hashlib.sha256(json.dumps(stage.payload, sort_keys=True).encode()).hexdigest()
        redact_report(stage.report)
        stage.save(using=database, update_fields=["payload", "digest", "report"])


class Migration(migrations.Migration):
    dependencies = [("crm", "0010_company_intake_leads")]

    operations = [
        migrations.RunPython(redact_icp_fit),
        migrations.RemoveField("prospect", "icp_fit"),
    ]
