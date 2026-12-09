import hashlib
import json
import re

from django.db import migrations, models


RETIRED_EXPERIMENT_HEADING = re.compile(
    r"campaign\s*/\s*eligible accounts|eligibility[ _]+text|checkpoint(?:\s*/\s*decision rules)?", re.IGNORECASE,
)
RETIRED_EXPERIMENT_ISSUE = re.compile(r"\b(?:eligibility_text|checkpoint)\b", re.IGNORECASE)


def redact_issues(report):
    changed = False
    for issue in report.get("issues", []):
        if issue.get("gid") == "954511021":
            message = RETIRED_EXPERIMENT_ISSUE.sub("retired experiment column", issue["message"])
            if message != issue["message"]:
                issue["message"] = message
                changed = True
    return changed


def migrate_crm_fields(apps, schema_editor):
    database = schema_editor.connection.alias
    Prospect = apps.get_model("crm", "Prospect")
    Experiment = apps.get_model("crm", "Experiment")
    ImportRow = apps.get_model("crm", "ImportRow")
    ImportBatch = apps.get_model("crm", "ImportBatch")
    ApolloImportStage = apps.get_model("crm", "ApolloImportStage")
    ActionReceipt = apps.get_model("crm", "ActionReceipt")
    Prospect.objects.using(database).filter(company__isnull=False).update(unresolved_company_name="")
    experiments = Experiment.objects.using(database)
    experiments.filter(status__iregex=r"^(active|running)$").update(status="Active")
    experiments.filter(status__iexact="paused").update(status="Paused")
    experiments.filter(status__iregex=r"^(completed|finished)$").update(status="Completed")
    experiments.exclude(status__in=("Active", "Paused", "Completed")).update(status="In preparation")
    for row in ImportRow.objects.using(database).filter(gid="954511021").iterator():
        cells = row.raw.get("cells", {})
        values = row.raw.get("values")
        cleaned = {key: value for key, value in cells.items() if not RETIRED_EXPERIMENT_HEADING.fullmatch(key.strip())}
        if cleaned != cells:
            row.raw = {"cells": cleaned}
        elif isinstance(values, dict):
            row.raw["values"] = {
                key: value for key, value in values.items() if not RETIRED_EXPERIMENT_HEADING.fullmatch(key.strip())
            }
        issue = RETIRED_EXPERIMENT_ISSUE.sub("retired experiment column", row.issue)
        if cleaned != cells or row.raw.get("values") != values or issue != row.issue:
            row.issue = issue
            row.save(using=database, update_fields=["raw", "issue"])
    for batch in ImportBatch.objects.using(database).iterator():
        if redact_issues(batch.report):
            batch.save(using=database, update_fields=["report"])
    for stage in ApolloImportStage.objects.using(database).iterator():
        tab = stage.payload["tabs"]["954511021"]
        headers = tab["headers"]
        retired = {index for index, key in enumerate(headers) if RETIRED_EXPERIMENT_HEADING.fullmatch(key.strip())}
        if not retired:
            continue
        tab["headers"] = [key for index, key in enumerate(headers) if index not in retired]
        tab["rows"] = [
            [value for index, value in enumerate(row) if index not in retired] if isinstance(row, list) else row
            for row in tab["rows"]
        ]
        stage.digest = hashlib.sha256(json.dumps(stage.payload, sort_keys=True).encode()).hexdigest()
        redact_issues(stage.report)
        stage.save(using=database, update_fields=["payload", "digest", "report"])
    for receipt in ActionReceipt.objects.using(database).filter(result__fields__contains=["company_label"]).iterator():
        receipt.result["fields"] = [field for field in receipt.result["fields"] if field != "company_label"]
        receipt.save(using=database, update_fields=["result"])


class Migration(migrations.Migration):
    dependencies = [("crm", "0011_remove_prospect_icp_fit")]

    operations = [
        migrations.RenameField("prospect", "company_label", "unresolved_company_name"),
        migrations.AlterField("prospect", "unresolved_company_name", models.CharField(max_length=240, blank=True)),
        migrations.RunPython(migrate_crm_fields),
        migrations.RemoveField("experiment", "eligibility_text"),
        migrations.RemoveField("experiment", "checkpoint"),
        migrations.AlterField(
            "experiment", "status", models.CharField(
                max_length=48, default="In preparation",
                choices=[("In preparation", "In preparation"), ("Active", "Active"),
                         ("Paused", "Paused"), ("Completed", "Completed")],
            ),
        ),
    ]
