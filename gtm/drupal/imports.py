import csv
import hashlib
import io
import ipaddress
import re
from itertools import islice
from urllib.parse import quote, urlsplit, urlunsplit

from django.conf import settings
from django.db import transaction
from django.db.models import F

from .models import Batch, Candidate, ImportRow


def normalize(raw):
    raw = raw.strip()
    if not raw or re.search(r"[\s\\\x00-\x1f]", raw):
        raise ValueError("Missing or malformed website")
    u = urlsplit(raw if "://" in raw else "https://" + raw)
    host = (u.hostname or "").rstrip(".").encode("idna").decode().lower()
    if (
        u.scheme not in ("http", "https")
        or u.username is not None
        or u.port not in (None, 443, 80)
        or len(host) > 253
        or "." not in host
        or not all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        )
    ):
        raise ValueError("Invalid public website")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("Use a public hostname")
    if settings.DRUPAL_MODE == "simulation":
        if not host.endswith(".example"):
            raise ValueError("Simulation requires a reserved .example website")
    elif host.endswith(
        (".example", ".local", ".internal", ".localhost", ".invalid", ".test")
    ):
        raise ValueError("Reserved hostname")
    query = "&".join(
        p
        for p in u.query.split("&")
        if p and not p.lower().startswith(("utm_", "fbclid=", "gclid="))
    )
    url = urlunsplit(
        (
            "https",
            host,
            quote(u.path or "/", safe="/%:@!$&'()*+,;=-._~"),
            quote(query, safe="=&%+/:?,;"),
            "",
        )
    )
    if len(url) > 500:
        raise ValueError("URL exceeds 500 characters")
    return url


def reader(data):
    return csv.reader(
        io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline=""),
        strict=True,
    )


def inspect(data, column=None):
    if len(data) > 50 * 1024**2 or b"\0" in data:
        raise ValueError("Use a UTF-8 CSV up to 50 MB without null characters")
    rows = reader(data)
    headers = next(rows, [])
    if not headers or len(headers) > 200:
        raise ValueError("Supply a header row with at most 200 columns")
    if column is None:
        column = next(
            (
                i
                for i, h in enumerate(headers)
                if h.strip().lower().replace("_", " ")
                in {
                    "website",
                    "domain",
                    "url",
                    "company website",
                    "site",
                    "website url",
                    "host",
                }
            ),
            None,
        )
    else:
        column = int(column)
        if not 0 <= column < len(headers):
            raise ValueError("Select a website column")
    samples = []
    total = 0
    for total, row in enumerate(rows, 1):
        if total > 100000:
            raise ValueError("Maximum 100,000 rows")
        if total <= 20:
            samples.append([v[:250] for v in row[: len(headers)]])
    if not total:
        raise ValueError("No websites found")
    return dict(headers=headers, column=column, samples=samples, total=total)


def submit(data, name, info):
    if info["column"] is None:
        raise ValueError("Select the website column")
    mode = settings.DRUPAL_MODE
    key = hashlib.sha256(f"{mode}:{info['column']}:".encode() + data).hexdigest()
    return Batch.objects.get_or_create(
        key=key,
        defaults=dict(
            mode=mode,
            name=name[:255],
            payload=data,
            column=info["column"],
            total=info["total"],
        ),
    )[0]


@transaction.atomic
def stage():
    batch = (
        Batch.objects.select_for_update(skip_locked=True)
        .filter(mode=settings.DRUPAL_MODE, cancelled=False, processed__lt=F("total"))
        .order_by("created_at")
        .first()
    )
    if not batch:
        return 0
    rows = reader(bytes(batch.payload))
    width = len(next(rows))
    pending = []
    urls = {}
    for n, row in enumerate(
        islice(rows, batch.processed, batch.processed + 5000), batch.processed + 1
    ):
        entry = ImportRow(batch=batch, number=n, raw=row)
        try:
            if len(row) != width:
                raise ValueError("Row width differs from header")
            url = normalize(row[batch.column])
            if url in urls:
                entry.issue = "Duplicate"
            urls.setdefault(url, Candidate(url=url, batch=batch))
        except ValueError as exc:
            entry.issue = str(exc)
            url = None
        pending.append((entry, url))
    Candidate.objects.bulk_create(
        [urls[k] for k in sorted(urls)], ignore_conflicts=True, batch_size=500
    )
    found = Candidate.objects.only("id", "url").in_bulk(urls, field_name="url")
    for entry, url in pending:
        if url:
            entry.candidate = found[url]
            if found[url].pk != urls[url].pk:
                entry.issue = "Duplicate"
    ImportRow.objects.bulk_create([e for e, _ in pending], batch_size=500)
    batch.processed += len(pending)
    batch.save(update_fields=["processed"])
    return len(pending)
