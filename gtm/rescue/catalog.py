import csv
import json
from pathlib import Path

from django.conf import settings
from django.db import transaction

from gtm.intake import digest, serialize_intake

from .models import CatalogCheckpoint, SearchHit, SearchRun
from .providers import SourceUnavailable, request_json, url_identity
from .services import browser_url, candidate_for, is_fixture_url


def add_rows(rows):
    count = 0
    for name, url in rows:
        if not name or not url or (not settings.RESCUE_LIVE and not is_fixture_url(url)):
            continue
        key, canonical = url_identity(url)
        if key and len(key) <= 255 and candidate_for([key], name, canonical):
            count += 1
    return count


@transaction.atomic
def import_snapshot(path, platform):
    """Import a deduplicated shortlist from the supplied, extracted Apple/Play files."""
    serialize_intake()
    file = Path(path)
    info = file.stat()
    key = f"{platform}:{digest([str(file.resolve()), info.st_size, info.st_mtime_ns])}"
    checkpoint, _ = CatalogCheckpoint.objects.get_or_create(key=key)
    if checkpoint.complete:
        return 0
    with file.open(encoding="utf-8-sig", newline="") as opened:
        if platform == "ios":
            rows = ((row.get("App_Name"), row.get("AppStore_Url")) for row in json.load(opened))
        else:
            rows = ((row.get("App Name"), f"https://play.google.com/store/apps/details?id={row['App Id']}")
                    for row in csv.DictReader(opened) if row.get("App Id"))
        count = add_rows(rows)
    checkpoint.complete = True
    checkpoint.save(update_fields=["complete"])
    return count


def poll_catalog(day):
    if not settings.RESCUE_LIVE:
        return
    key = "submitmysaas"
    daily = f"{key}:{day.isoformat()}"
    if CatalogCheckpoint.objects.filter(pk=daily, complete=True).exists():
        return
    checkpoint, _ = CatalogCheckpoint.objects.get_or_create(key=key, defaults={"cursor": 1})
    page = checkpoint.cursor or 1
    data = request_json(f"https://submitmysaas.com/api/public/products?page={page}")
    rows = data.get("products", data.get("results", [])) if isinstance(data, dict) else []
    if not isinstance(rows, list):
        raise SourceUnavailable("Invalid SubmitMySaaS catalog page.")
    with transaction.atomic():
        serialize_intake()
        marker, _ = CatalogCheckpoint.objects.get_or_create(key=daily)
        if marker.complete:
            return
        run, _ = SearchRun.objects.get_or_create(
            key=daily, defaults={"day": day, "mode": "catalog", "status": "complete"},
        )
        for row in rows:
            if not isinstance(row, dict) or not all(isinstance(row.get(field), str) for field in ("name", "slug", "url")):
                continue
            key = f"submitmysaas:{row['slug']}"
            if len(key) > 255 or not browser_url(row["url"]):
                continue
            candidate = candidate_for([key], row["name"], "")
            if candidate:
                SearchHit.objects.get_or_create(run=run, candidate=candidate, provider="submitmysaas", url=row["url"])
        if not checkpoint.complete:
            checkpoint.cursor = page + 1 if data.get("next") else 1
            checkpoint.complete = not data.get("next")
            checkpoint.save(update_fields=["cursor", "complete"])
        marker.complete = True
        marker.save(update_fields=["complete"])
