"""PostgreSQL set updates for UUID-keyed screening rows, without per-cell CASE expressions."""

import json
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection


def update_rows(rows, fields):
    rows = list(rows)
    if not rows:
        return
    meta = rows[0]._meta
    quote = connection.ops.quote_name
    table = quote(meta.db_table)
    columns = [meta.get_field(name) for name in fields]
    values = [{f.column: getattr(row, f.attname) for f in [meta.pk, *columns]} for row in rows]
    assignment = ", ".join(f"{quote(f.column)}=src.{quote(f.column)}" for f in columns)
    with connection.cursor() as cursor:
        cursor.execute(
            f"UPDATE {table} dst SET {assignment} FROM jsonb_populate_recordset(NULL::{table},%s) src "
            "WHERE dst.id=src.id",
            [json.dumps(values, cls=DjangoJSONEncoder)],
        )
        if cursor.rowcount != len(rows):
            raise RuntimeError("Unexpected number of screening records updated.")
