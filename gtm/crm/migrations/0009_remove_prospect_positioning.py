import hashlib
import json

from django.db import migrations


def retired(name):
    return str(name).strip().lower() == "positioning"


def redact_positioning(apps, schema_editor):
    database = schema_editor.connection.alias
    ImportRow = apps.get_model("crm", "ImportRow")
    ApolloImportStage = apps.get_model("crm", "ApolloImportStage")
    ActionReceipt = apps.get_model("crm", "ActionReceipt")

    for row in ImportRow.objects.using(database).filter(gid="0").iterator():
        cells = row.raw.get("cells", {})
        values = row.raw.get("values")
        if any(retired(name) for name in cells):
            # The old positional copy has no stored header order. Keep the named evidence.
            row.raw = {"cells": {name: value for name, value in cells.items() if not retired(name)}}
        elif isinstance(values, dict) and any(retired(name) for name in values):
            row.raw["values"] = {name: value for name, value in values.items() if not retired(name)}
        else:
            continue
        row.save(using=database, update_fields=["raw"])

    for stage in ApolloImportStage.objects.using(database).iterator():
        tab = stage.payload["tabs"]["0"]
        indexes = {index for index, name in enumerate(tab["headers"]) if retired(name)}
        if indexes:
            tab["headers"] = [name for index, name in enumerate(tab["headers"]) if index not in indexes]
            tab["rows"] = [
                [value for index, value in enumerate(row) if index not in indexes] if isinstance(row, list) else row
                for row in tab["rows"]
            ]
            stage.digest = hashlib.sha256(json.dumps(stage.payload, sort_keys=True).encode()).hexdigest()
            stage.save(using=database, update_fields=["payload", "digest"])

    for receipt in ActionReceipt.objects.using(database).filter(result__fields__contains=["positioning"]).iterator():
        receipt.result["fields"] = [name for name in receipt.result["fields"] if not retired(name)]
        receipt.save(using=database, update_fields=["result"])


class Migration(migrations.Migration):
    dependencies = [("crm", "0008_remove_legacy_campaign_fields")]

    operations = [
        migrations.RunPython(redact_positioning),
        migrations.RemoveField("prospect", "positioning"),
    ]
