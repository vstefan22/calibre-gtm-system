import json
from hashlib import sha256
import re
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

from gtm.crm.importer import domain_of
from gtm.models import Offer

from .bulk import update_rows
from .models import Candidate, SimulatedCompany

HQ = {"US": "United States", "GB": "United Kingdom",
      "CA": "Canada", "AU": "Australia"}
RANGES = {Offer.FIT: (51, 500), Offer.PREBUILT: (300, 1000)}
TECH = {Offer.FIT: ("Salesforce Sales Cloud", "salesforce"),
        Offer.PREBUILT: ("Monday.com", "monday")}
TECH_SLUGS = tuple(technology for _, technology in TECH.values())
DUAL_CHECK = "+".join(TECH_SLUGS)
APOLLO_TECH = {Offer.FIT: "salesforce_sales_cloud",
               Offer.PREBUILT: "monday_com"}
SALES_DEPARTMENT_FILTER = "organization_department_or_subdepartment_counts[master_sales]"
LISTS = {
    Candidate.Status.QUALIFIED: "Calibre · Qualified",
    Candidate.Status.REJECTED: "Calibre · Rejected",
    Candidate.Status.REVIEW: "Calibre · Needs more info",
}
PAGE_SIZE = 100
APOLLO = "https://api.apollo.io/api/v1"
THEIRSTACK = "https://api.theirstack.com/v1"


class ProviderError(Exception):
    def __init__(self, message, status=None, retry=None):
        super().__init__(message)
        self.status = status
        self.retry = retry


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


RESPONSE_LIMIT = 16_777_216


def request(method, url, headers, *, query=None, body=None, receipt=None, capture=None):
    location = urlsplit(url)
    provider = {"api.apollo.io": "Apollo", "api.theirstack.com": "TheirStack"}.get(
        location.hostname, "Provider")
    operation = f"{provider} {method} {location.path}"
    if query:
        url += "?" + urlencode(query, doseq=True)
    content = json.dumps(body).encode() if body is not None else None
    req = Request(
        url,
        data=content,
        method=method,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            **headers,
        },
    )

    def read_body(response, status):
        raw = response.read(RESPONSE_LIMIT + 1)
        if capture is not None:
            # Never persist transport headers or an echoed bearer token.
            token = headers["Authorization"].removeprefix("Bearer ").encode()
            saved = raw[:RESPONSE_LIMIT]
            redacted = bool(token and token in saved)
            if redacted:
                saved = saved.replace(token, b"[REDACTED]")
            capture(filters=body, status=status, body=saved, truncated=len(raw) > RESPONSE_LIMIT, redacted=redacted)
        return raw

    try:
        with build_opener(NoRedirects()).open(req, timeout=20) as response:
            reported = response.headers.get("X-Credits-Charged", "")
            if receipt is not None and isinstance(reported, str) and reported.isdecimal():
                receipt(int(reported))
            raw = read_body(response, response.status)
            if len(raw) > RESPONSE_LIMIT:
                raise ProviderError(
                    f"{operation} exceeded the response size limit.")
            return json.loads(raw)
    except HTTPError as error:
        if capture is not None:
            with error:
                try:
                    read_body(error, error.code)
                except OSError:
                    pass  # Preserve the HTTP status for credit and retry handling.
        retry_header = error.headers.get("Retry-After", "")
        retry = timedelta(seconds=int(retry_header)
                          ) if retry_header.isdigit() else None
        raise ProviderError(
            f"{operation} returned HTTP {error.code}.", error.code, retry) from None
    except (URLError, TimeoutError, ValueError, OSError):
        raise ProviderError(
            f"{operation} failed or returned invalid data.") from None


def safe_domain(value):
    try:
        host = domain_of(str(value or "")).rstrip(".").encode("idna").decode()
    except (ValueError, UnicodeError):
        return ""
    return (
        host
        if re.fullmatch(
            r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", host
        )
        else ""
    )


@dataclass(frozen=True)
class CompanyRow:
    name: str
    domain: str = ""
    organization_id: str = ""
    account_id: str = ""
    country: str = ""
    employees: int | None = None
    payload: dict = field(default_factory=dict, compare=False)

    @property
    def identities(self):
        return tuple(
            f"{kind}:{value}"
            for kind, value in (
                ("domain", self.domain),
                ("org", self.organization_id),
                ("account", self.account_id),
            )
            if value
        )


PERSON_KEYS = {
    "people",
    "contacts",
    "person",
    "contact",
    "employees",
    "employment_history",
    "founders",
    "owner",
    "creator",
    "owner_id",
    "creator_id",
    "contact_id",
    "person_id",
    "contact_name",
    "contact_email",
    "contact_phone",
    "people_ids",
    "org_chart_root_people_ids",
}


def company_payload(value):
    if isinstance(value, dict):
        return {
            key: company_payload(item)
            for key, item in value.items()
            if key not in PERSON_KEYS or (key == "employees" and type(item) is int)
        }
    if isinstance(value, list):
        return [company_payload(item) for item in value]
    return value


def technology_uid(value):
    return re.sub(r"[ .]+", "_", value.strip().lower())


def company_row(row, kind):
    if not isinstance(row, dict):
        raise ProviderError("Apollo returned a malformed company row.")
    org = row.get("organization") or {}
    if not isinstance(org, dict):
        raise ProviderError("Apollo returned malformed organization details.")

    country = str(row.get("country") or org.get("country") or "").strip()
    country_names = {name.lower(): code for code, name in HQ.items()} | {
        "uk": "GB", "usa": "US"}
    domain = next(
        (
            host
            for record in (row, org)
            for key in ("primary_domain", "domain", "website_url", "website")
            if (host := safe_domain(record.get(key)))
        ),
        "",
    )
    return CompanyRow(
        name=str(row.get("name") or org.get("name") or "")[:240],
        domain=domain,
        organization_id=str(
            (row.get("id") if kind == "organization" else row.get(
                "organization_id") or org.get("id")) or ""
        )[:120],
        account_id=str(
            (row.get("id") if kind == "account" else row.get("account_id")) or "")[:120],
        country=country.upper() if country.upper(
        ) in HQ else country_names.get(country.lower(), ""),
        employees=row.get("estimated_num_employees")
        if row.get("estimated_num_employees") is not None
        else org.get("estimated_num_employees"),
        payload=company_payload(row),
    )


def account_labels(row):
    labels = set()
    for record in (row.payload, row.payload.get("account")):
        if isinstance(record, dict) and isinstance(record.get("label_ids"), list):
            labels.update(str(value) for value in record["label_ids"])
    return labels


def list_rows(payload, key):
    if not isinstance(payload, dict) or not isinstance(payload.get(key), list):
        raise ProviderError(f"Provider response did not include {key}.")
    return payload[key]


def next_page(payload, page, size):
    info = payload.get("pagination") or {}
    total = info.get("total_pages")
    if type(total) is int and total >= 0:
        if not size and (page < total or payload.get("pagination", {}).get("total_entries", 0)):
            raise ProviderError(
                "Apollo pagination returned an empty page before the end.")
        return page < total
    if type(payload.get("total_entries")) is int:
        return page * PAGE_SIZE < payload["total_entries"]
    return size >= PAGE_SIZE


def search_query(offer, tech_uid, excluded_list_ids, page):
    min_employees, max_employees = RANGES[offer]
    if offer == Offer.PREBUILT:
        # Apollo's company explorer uses the dotted name in its JSON filter.
        return {
            "organization_num_employees_ranges": [f"{min_employees},{max_employees}"],
            "organization_locations": ["United States", "Australia", "UK", "Canada"],
            "currently_using_any_of_technology_uids": ["monday.com" if tech_uid == "monday_com" else tech_uid],
            "not_account_label_ids": sorted(excluded_list_ids),
            "fields": [
                "account.id", "account.name", "account.organization_id", "account.domain",
                "account.website_url", "account.label_ids", "account.estimated_num_employees", "account.country",
            ],
            "page": page,
            "per_page": PAGE_SIZE,
        }
    query = {
        "organization_locations[]": list(HQ.values()),
        "organization_num_employees_ranges[]": [f"{min_employees},{max_employees}"],
        "currently_using_any_of_technology_uids[]": [tech_uid],
        "not_account_label_ids": sorted(excluded_list_ids),
        "page": page,
        "per_page": PAGE_SIZE,
    }
    if offer == Offer.FIT:
        query[SALES_DEPARTMENT_FILTER + "[min]"] = 50
        query[SALES_DEPARTMENT_FILTER + "[max]"] = max_employees
    return query


class Apollo:
    def __init__(self, key, technology_uids):
        self.key = key
        self.technology_uids = {offer: technology_uid(
            uid) for offer, uid in technology_uids.items()}
        self.observe = None
        self.request_kind = ""

    def call(self, method, path, **kwargs):
        event = self.observe(self.request_kind) if self.observe else None
        if event:
            kwargs["receipt"] = lambda credits: self.observe.credit(
                event, credits)
        try:
            result = request(method, APOLLO + path,
                             {"X-Api-Key": self.key}, **kwargs)
        except ProviderError as error:
            if event:
                self.observe.finish(
                    event, "failed" if error.status else "uncertain", method + " " + path)
            raise
        if event:
            self.observe.finish(event, "received", method + " " + path)
        return result

    def search_request(self, offer, list_ids, page):
        return search_query(offer, self.technology_uids[offer], list_ids, page)

    def search(self, offer, list_ids, page):
        query = self.search_request(offer, list_ids, page)
        if offer == Offer.PREBUILT:
            payload = self.call("POST", "/mixed_companies/search", body=query)
        else:
            body = {"not_account_label_ids": query.pop("not_account_label_ids")}
            payload = self.call("POST", "/mixed_companies/search", query=query, body=body)
        if not isinstance(payload, dict) or not ({"organizations", "accounts"} & payload.keys()):
            raise ProviderError(
                "Apollo company search did not return result buckets.")
        rows = [
            company_row(row, kind)
            for key, kind in (("organizations", "organization"), ("accounts", "account"))
            for row in (list_rows(payload, key) if key in payload else [])
        ]
        return rows, next_page(payload, page, len(rows))

    def labels(self):
        payload = self.call("GET", "/labels")
        labels = payload if isinstance(
            payload, list) else list_rows(payload, "labels")
        if isinstance(payload, dict) and (
            payload.get("next_cursor")
            or next_page(payload, 1, 0 if not labels else 1)
            or payload.get("total_entries", len(labels)) > len(labels)
        ):
            raise ProviderError("Incomplete Apollo list directory.", 422)
        if any(not isinstance(label, dict) for label in labels):
            raise ProviderError("Apollo returned a malformed list.")
        return labels

    def company_lists(self):
        labels = self.labels()
        if any(label.get("modality") not in {"accounts", "contacts"} for label in labels):
            raise ProviderError(
                "Apollo did not identify whether a list contains companies or contacts.", status=422)
        names = {
            str(label.get("id") or label.get("_id") or ""): label.get("name")
            for label in labels
            if label["modality"] == "accounts"
        }
        for managed in LISTS.values():
            if list(names.values()).count(managed) > 1:
                raise ProviderError("Duplicate managed Apollo list name.", 422)
        if "" in names or not all(names.values()):
            raise ProviderError(
                "Apollo returned a company list without an ID or name.")
        return names

    def read_pages(self, resource, filters):
        for page in range(1, 501):
            result = self.call(
                "POST",
                f"/{resource}/search",
                body={
                    **filters,
                    "page": page,
                    "per_page": PAGE_SIZE,
                },
            )
            rows = list_rows(result, resource)
            yield from rows
            if not next_page(result, page, len(rows)):
                return
        raise ProviderError(
            f"Apollo {resource} pagination reached its limit before completion.")

    def managed_lists(self, directory=None):
        names = set(LISTS.values())
        if directory is None:
            directory = self.company_lists()
        current = {name: key for key, name in directory.items()
                   if name in names}
        for name in sorted(names - current.keys()):
            result = self.call("POST", "/labels",
                               body={"name": name, "modality": "accounts"})
            label = result.get("label") or {}
            current[name] = label.get("id") or label.get("_id")
        if not all(current.values()) or len(set(current.values())) != len(names):
            raise ProviderError(
                "Apollo did not return the three managed list IDs.")
        return current

    def account(self, account_id):
        payload = self.call("GET", f"/accounts/{quote(account_id, safe='')}")
        account = payload.get("account")
        if not isinstance(account, dict) or str(account.get("id")) != account_id:
            raise ProviderError(
                "Apollo did not confirm the saved account identity.")
        return account

    def resolve_accounts(self, candidates):
        ids = {}
        fresh = []
        for c in candidates:
            if c.account_id:
                row = company_row(self.account(c.account_id), "account")
                if matches(c, row):
                    ids[c.pk] = c.account_id
            elif c.sync_state in {"uncertain", "dispatching", "blocked"}:
                rows = [company_row(r, "account") for r in self.read_pages(
                    "accounts", {"q_organization_name": c.name})]
                possible = {r.account_id for r in rows if matches(c, r)}
                if len(possible) == 1:
                    ids[c.pk] = possible.pop()
            else:
                fresh.append(c)
        if fresh:
            result = self.call(
                "POST",
                "/accounts/bulk_create",
                body={
                    "run_dedupe": True,
                    "accounts": [
                        {"name": c.name, "domain": c.domain, "organization_id": c.organization_id} for c in fresh
                    ],
                },
            )
            if not isinstance(result, dict):
                raise ProviderError("Invalid bulk account response.")
            rows = [
                company_row(r, "account")
                for key in ("created_accounts", "accounts", "existing_accounts")
                if key in result
                for r in list_rows(result, key)
            ]
            for c in fresh:
                possible = {r.account_id for r in rows if matches(c, r)}
                if len(possible) == 1:
                    ids[c.pk] = possible.pop()
        return ids

    def read_memberships(self, ids, lists):
        # A saved account can report a label even when absent from that list.
        # Check each list independently, including for a one-account retry.
        result = {key: set() for key in ids}
        if not result:
            return result
        for name, label in lists.items():
            seen = set()
            expected = None
            for page in range(1, 501):
                payload = self.call(
                    "POST", "/accounts/search",
                    body={"account_label_ids": [label], "page": page, "per_page": PAGE_SIZE},
                )
                rows = list_rows(payload, "accounts")
                info = payload.get("pagination")
                if not isinstance(info, dict):
                    raise ProviderError(f"Missing Apollo pagination for {name}.")
                total = info.get("total_entries")
                if (
                    type(total) is not int or total < 0
                    or info.get("page") != page
                    or info.get("per_page", PAGE_SIZE) != PAGE_SIZE
                    or info.get("total_pages", (total + PAGE_SIZE - 1) // PAGE_SIZE)
                    != (total + PAGE_SIZE - 1) // PAGE_SIZE
                    or (expected is not None and total != expected)
                    or len(rows) != min(PAGE_SIZE, total - len(seen))
                ):
                    raise ProviderError(f"Incomplete or changing Apollo list: {name}.")
                expected = total
                for row in rows:
                    key = row.get("id") if isinstance(row, dict) else None
                    if not isinstance(key, str) or not key or key in seen:
                        raise ProviderError(f"Invalid or repeated account in {name}.")
                    seen.add(key)
                    labels = row.get("label_ids")
                    if not isinstance(labels, list) or label not in labels:
                        raise ProviderError(f"Apollo returned conflicting membership for {name}.")
                    if key in result:
                        result[key].add(name)
                if len(seen) == total:
                    break
            else:
                raise ProviderError(f"Apollo list exceeds the verification limit for {name}.", 422)
        return result

    def change_memberships(self, account_id, names, add):
        endpoint = "add_entity_ids_to_label_names" if add else "remove_entity_ids_from_label_names"
        self.call(
            "POST",
            f"/labels/{endpoint}",
            body={
                "entity_ids": [account_id] if isinstance(account_id, str) else list(account_id),
                "label_names": sorted(names),
                "modality": "accounts",
            },
        )


def matches(candidate, row):
    return bool(
        row.account_id
        and (row.organization_id or row.domain)
        and (not row.organization_id or row.organization_id == candidate.organization_id)
        and (not row.domain or row.domain == candidate.domain)
    )


class TheirStack:
    def __init__(self, keys, credits):
        self.keys = {slot: key.strip()
                     for slot, key in enumerate(keys, start=1) if key.strip()}
        if not self.keys:
            raise ProviderError("Configure at least one TheirStack API key.")
        if len(set(self.keys.values())) != len(self.keys):
            raise ProviderError(
                "Use distinct TheirStack API keys for configured accounts.")
        self.account_refs = {slot: sha256(
            key.encode()).hexdigest() for slot, key in self.keys.items()}
        self.credits = {slot: credits[slot - 1] or None for slot in self.keys}
        if any(budget is not None and budget < 0 for budget in self.credits.values()):
            raise ProviderError(
                "TheirStack credit budgets must be positive or left blank.")

    def lookup_batch(self, slot, domains, *, receipt=None, capture=None):
        payload = request(
            "POST",
            THEIRSTACK + "/companies/search",
            {"Authorization": f"Bearer {self.keys[slot]}"},
            body={
                "company_domain_or": list(domains),
                "company_technology_slug_or": list(TECH_SLUGS),
                "expand_technology_slugs": list(TECH_SLUGS),
                "limit": len(domains),
            },
            receipt=receipt,
            capture=capture,
        )
        return technology_results(payload, domains)


def no_match():
    return signal_result(
        "no_match", reason="No matching company confirmed under the combined TheirStack technology filter"
    )


def signal_result(status, *, signals=None, reason=""):
    return {
        "status": status,
        "signals": {slug: (signals or {}).get(slug, {"status": "unknown"}) for slug in TECH_SLUGS},
        **({"reason": reason} if reason else {}),
    }


def technology_results(payload, domains):
    rows = list_rows(payload, "data")
    matches = {domain: [] for domain in domains}
    ambiguous = set()
    unresolved = False
    for row in rows:
        if not isinstance(row, dict):
            unresolved = True
            continue
        primary = safe_domain(row.get("domain"))
        aliases = row.get("possible_domains")
        names = (
            {primary, *(safe_domain(item)
                        for item in aliases if isinstance(item, str))}
            if isinstance(aliases, list)
            else {primary}
        )
        returned_domains = names.intersection(matches)
        if not returned_domains:
            unresolved = True
        if len(returned_domains) > 1:
            ambiguous.update(returned_domains - {primary})
            returned_domains &= {primary}
        for domain in returned_domains:
            matches[domain].append(row)
    metadata = payload.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise ProviderError("TheirStack returned malformed pagination data.")
    partial = bool(
        metadata.get("truncated_companies")
        or metadata.get("truncated_results")
        or metadata.get("next_cursor")
        or payload.get("next_cursor")
    )
    results = {}
    for domain, found in matches.items():
        if domain in ambiguous or len(found) > 1 or (not found and (partial or unresolved)):
            results[domain] = signal_result(
                "uncertain", reason="TheirStack company identity could not be confirmed")
        elif not found:
            results[domain] = no_match()
        else:
            details = found[0].get("technologies_found")
            if not isinstance(details, list):
                results[domain] = signal_result(
                    "uncertain", reason="TheirStack did not return technology evidence")
                continue
            hits = {}
            malformed = False
            for entry in details:
                details_by_slug = entry.get(
                    "technology") if isinstance(entry, dict) else None
                slug = (
                    (entry.get("slug") or (details_by_slug or {}).get("slug"))
                    if (isinstance(entry, dict) and (not details_by_slug or isinstance(details_by_slug, dict)))
                    else None
                )
                if not isinstance(slug, str) or not slug:
                    malformed = True
                elif slug in TECH_SLUGS:
                    hits[slug] = company_payload(entry)
            absent = "unknown" if malformed or partial else "not_detected"
            results[domain] = signal_result(
                "found",
                signals={
                    slug: {"status": "detected", "source": hits[slug]} if slug in hits else {
                        "status": absent}
                    for slug in TECH_SLUGS
                },
            )
    return results


class SimulatedApolloIntake:
    technology_uids = APOLLO_TECH
    observe = None
    request_kind = ""

    def track(self):
        if self.observe and self.request_kind:
            self.observe(self.request_kind, outcome="simulated")

    def search_request(self, offer, list_ids, page):
        return search_query(offer, self.technology_uids[offer], list_ids, page)

    def search(self, offer, list_ids, page):
        self.track()
        low, high = RANGES[offer]
        rows = SimulatedCompany.objects.filter(
            country__in=HQ,
            employees__range=(low, high),
            apollo_technologies__contains=[offer],
        ).order_by("organization_id")
        for list_id in list_ids:
            rows = rows.exclude(lists__contains=[list_id])
        if offer == Offer.FIT:
            rows = rows.filter(sales__gte=50)
        offset = (page - 1) * PAGE_SIZE
        batch = list(rows[offset: offset + PAGE_SIZE + 1])
        return [self.row(item) for item in batch[:PAGE_SIZE]], len(batch) > PAGE_SIZE

    @staticmethod
    def row(company):
        return CompanyRow(
            company.name,
            company.domain,
            company.organization_id,
            company.account_id or "",
            company.country,
            company.employees,
            payload={"label_ids": company.lists,
                     "departmental_head_count": {"sales": company.sales}},
        )

    def company_lists(self):
        self.track()
        return {name: name for names in SimulatedCompany.objects.values_list("lists", flat=True) for name in names}

    def managed_lists(self, directory=None):
        if directory is None:
            self.track()
        return {name: name for name in LISTS.values()}

    def resolve_accounts(self, candidates):
        self.track()
        rows = {
            c.organization_id: c
            for c in SimulatedCompany.objects.filter(organization_id__in=[c.organization_id for c in candidates])
        }
        changed = []
        ids = {}
        for c in candidates:
            item = rows.get(c.organization_id)
            if item and (not c.account_id or item.account_id == c.account_id):
                if not item.account_id:
                    item.account_id = f"account-{item.organization_id}"
                    changed.append(item)
                ids[c.pk] = item.account_id
        update_rows(changed, ["account_id"])
        return ids

    def read_memberships(self, ids, lists):
        self.track()
        return {
            i: set(names) & set(lists)
            for i, names in SimulatedCompany.objects.filter(account_id__in=ids).values_list("account_id", "lists")
        }

    def change_memberships(self, account_id, names, add):
        self.track()
        items = list(SimulatedCompany.objects.filter(
            account_id__in=account_id))
        for item in items:
            current = set(item.lists)
            item.lists = sorted(current | names if add else current - names)
        update_rows(items, ["lists"])


class SimulatedTheirStack:
    credits = dict.fromkeys(range(1, 5), 10000)

    def lookup_batch(self, slot, domains, *, receipt=None, capture=None):
        values = dict(
            SimulatedCompany.objects.filter(domain__in=domains).values_list(
                "domain", "theirstack_technologies")
        )
        return {
            domain: (
                no_match()
                if not set(values.get(domain) or []).intersection(TECH_SLUGS)
                else signal_result(
                    "found",
                    signals={
                        slug: {"status": "detected", "confidence": "low"}
                        if slug in values[domain]
                        else {"status": "not_detected"}
                        for slug in TECH_SLUGS
                    },
                )
            )
            for domain in domains
        }


def scope():
    if settings.SAAS_MODE == "live":
        return "apollo:" + settings.SAAS_APOLLO_TENANT
    return "simulation"


def providers():
    if settings.SAAS_MODE == "simulation":
        return SimulatedApolloIntake(), SimulatedTheirStack()
    if settings.SAAS_MODE != "live":
        raise ProviderError("Unknown SaaS intake mode.")
    uids = {
        Offer.FIT: technology_uid(settings.SAAS_APOLLO_SALESFORCE_UID),
        Offer.PREBUILT: technology_uid(settings.SAAS_APOLLO_MONDAY_UID),
    }
    if not all([settings.SAAS_APOLLO_KEY, settings.SAAS_APOLLO_TENANT.strip(), *uids.values()]):
        raise ProviderError(
            "Configure the Apollo tenant, API credential and both exact technology identifiers.")
    if len(settings.SAAS_APOLLO_TENANT) > 72:
        raise ProviderError("Configure a valid Apollo tenant.")
    if uids != APOLLO_TECH:
        raise ProviderError(
            "Configure the exact Apollo technology identifiers for Salesforce Sales Cloud and Monday.com."
        )
    return Apollo(settings.SAAS_APOLLO_KEY, uids), TheirStack(
        settings.SAAS_THEIRSTACK_KEYS,
        settings.SAAS_THEIRSTACK_CREDITS,
    )
