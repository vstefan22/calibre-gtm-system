"""Registry leads never authorize rejection without independent corroboration."""

import base64
import json
import re
from urllib.parse import quote, urlencode
from django.conf import settings
from ..decisions import norm
from .website import Page, inspect


def get(reader, source, host, path, auth=None):
    url = "https://" + host + path
    response = reader.get(source, url, {host}, auth=auth)
    if not response:
        return {}, url
    body = json.loads(response[1])
    if not isinstance(body, dict):
        raise ValueError("Unexpected registry response")
    return body, response[0]


def legal(name):
    return re.sub(r" (incorporated|inc|plc|llc|corp|corporation|limited|ltd)$", "", norm(name))


def match(rows, name, extract):
    exact = [r for r in rows if legal(extract(r)) == legal(name)]
    return exact[0] if len(exact) == 1 else None


def gleif(reader, c, emit):
    host = "api.gleif.org"
    source = "gleif"
    query = urlencode({"filter[entity.legalName]": c["name"], "page[size]": 5})
    data, url = get(reader, source, host, "/api/v1/lei-records?" + query)

    def name(r):
        return r["attributes"]["entity"]["legalName"]["name"]

    entity = match(data.get("data", []), c["name"], name)
    if not entity:
        return
    lei = entity["id"]
    emit(source, url, "entity_lead", f"{name(entity)} · LEI {lei}")
    for link in ("direct-parent", "ultimate-parent"):
        data, url = get(reader, source, host, f"/api/v1/lei-records/{quote(lei, safe='')}/{link}")
        parent = data.get("data")
        if not parent:
            continue
        p = name(parent)
        emit(
            source,
            url,
            "registry_parent" if legal(p) == legal(c["parent"]) else "conflict",
            f"{link} of {name(entity)}: {p} (accounting consolidation)",
        )


def sec(reader, c, emit):
    if not settings.SAAS_OWNERSHIP_CONTACT:
        reader.record("sec", "", error="Skipped · no SEC contact configured")
        return
    issuers, url = get(reader, "sec", "www.sec.gov", "/files/company_tickers.json")
    issuer = match(issuers.values(), c["parent"], lambda r: r["title"])
    if not issuer:
        return
    cik = int(issuer["cik_str"])
    filings, url = get(reader, "sec", "data.sec.gov", f"/submissions/CIK{cik:010d}.json")
    if not filings:
        return
    recent = filings["filings"]["recent"]
    seen = set()
    for form, acc, doc, date in zip(*(recent[k] for k in ("form", "accessionNumber", "primaryDocument", "filingDate"))):
        if form not in {"10-K", "20-F", "8-K"} or form in seen:
            continue
        seen.add(form)
        path = f"/Archives/edgar/data/{cik}/{acc.replace('-', '')}/"
        if form != "8-K":
            index, _ = get(reader, "sec", "www.sec.gov", path + "index.json")
            doc = next(
                (
                    r["name"]
                    for r in index.get("directory", {}).get("item", [])
                    if re.search(r"(exhibit|ex)[-_]?21.*htm", r["name"], re.I)
                ),
                None,
            )
        if not doc:
            continue
        result = reader.get("sec", "https://www.sec.gov" + path + quote(doc, safe=""), {"www.sec.gov"})
        if not result:
            continue
        page = Page()
        page.feed(result[1])
        if form == "8-K":
            inspect(page, c, "sec", result[0], emit)
        else:
            for line in "".join(page.text).splitlines():
                if legal(line) == legal(c["name"]):
                    emit("sec", result[0], "registry_parent", f"{issuer['title']} subsidiary exhibit: {line}", date)


def companies_house(reader, c, emit):
    key = settings.SAAS_COMPANIES_HOUSE_KEY
    if not key:
        reader.record("companies_house", "", error="Skipped · optional credential absent")
        return
    auth = "Basic " + base64.b64encode((key + ":").encode()).decode()

    def fetch(path):
        return get(reader, "companies_house", "api.company-information.service.gov.uk", path, auth)

    data, url = fetch("/search/companies?" + urlencode({"q": c["name"], "items_per_page": 5}))
    company = match(
        [r for r in data.get("items", []) if r.get("company_status") == "active"], c["name"], lambda r: r["title"]
    )
    if not company:
        return
    number = quote(company["company_number"], safe="")
    result, url = fetch(f"/company/{number}/persons-with-significant-control")
    for entry in result.get("items", []):
        if entry.get("ceased_on") or "corporate" not in entry.get("kind", ""):
            continue
        controls = entry.get("natures_of_control", [])
        kind = "entity_lead"
        if legal(entry["name"]) == legal(c["parent"]):
            if any("50-to-75" in v or "75-to-100" in v for v in controls):
                kind = "registry_parent"
            elif any("25-to-50" in v for v in controls):
                kind = "noncontrolling"
        else:
            kind = "conflict"
        emit("companies_house", url, kind, entry["name"] + " · " + ", ".join(controls), entry.get("notified_on", ""))


def wikidata(reader, c, emit):
    host = "www.wikidata.org"
    data, url = get(
        reader,
        "wikidata",
        host,
        "/w/api.php?"
        + urlencode(dict(action="wbsearchentities", search=c["name"], language="en", limit=4, format="json")),
    )
    row = match(data.get("search", []), c["name"], lambda r: r["label"])
    if not row:
        return
    qid = row["id"]
    data, url = get(reader, "wikidata", host, f"/wiki/Special:EntityData/{quote(qid, safe='')}.json")
    claims = data.get("entities", {}).get(qid, {}).get("claims", {})
    for entry in claims.get("P749", []) + claims.get("P127", []):
        value = entry["mainsnak"].get("datavalue", {}).get("value", {})
        if not value.get("id"):
            continue
        dates = entry.get("qualifiers", {})
        times = [
            d.get("datavalue", {}).get("value", {}).get("time", "") for k in ("P580", "P582") for d in dates.get(k, [])
        ]
        emit(
            "wikidata",
            url,
            "historical_or_conditional" if "P582" in dates else "entity_lead",
            f"{qid} · {entry['mainsnak']['property']} · {value['id']} · {len(entry.get('references', []))} references",
            " ".join(times)[:64],
        )
