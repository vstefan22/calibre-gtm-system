import json
import re
from dataclasses import dataclass
from datetime import timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings

from gtm.crm.importer import domain_of
from gtm.models import Offer

from .models import Candidate, SimulatedCompany

HQ = {"US": "United States", "GB": "United Kingdom", "CA": "Canada", "AU": "Australia"}
RANGES = {Offer.FIT: (51, 500), Offer.PREBUILT: (300, 1000)}
TECH = {Offer.FIT: ("Salesforce Sales Cloud", "salesforce"), Offer.PREBUILT: ("Monday.com", "monday")}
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


def request(method, url, headers, *, query=None, body=None):
    if query:
        url += "?" + urlencode(query, doseq=True)
    content = json.dumps(body).encode() if body is not None else None
    req = Request(url, data=content, method=method, headers={
        "Accept": "application/json", "Content-Type": "application/json", **headers,
    })
    try:
        with build_opener(NoRedirects()).open(req, timeout=20) as response:
            return json.load(response)
    except HTTPError as error:
        retry_header = error.headers.get("Retry-After", "")
        retry = timedelta(seconds=int(retry_header)) if retry_header.isdigit() else None
        raise ProviderError(f"Provider returned HTTP {error.code}.", error.code, retry) from None
    except (URLError, TimeoutError, ValueError, OSError):
        raise ProviderError("Provider request failed or returned invalid data.") from None


def safe_domain(value):
    try:
        host = domain_of(str(value or "")).rstrip(".").encode("idna").decode()
    except (ValueError, UnicodeError):
        return ""
    return host if re.fullmatch(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", host) else ""


@dataclass(frozen=True)
class CompanyRow:
    name: str
    domain: str = ""
    organization_id: str = ""
    account_id: str = ""
    country: str = ""
    employees: int | None = None

    @property
    def identities(self):
        return tuple(f"{kind}:{value}" for kind, value in (
            ("domain", self.domain), ("org", self.organization_id), ("account", self.account_id),
        ) if value)


def company_row(row, kind):
    if not isinstance(row, dict):
        raise ProviderError("Apollo returned a malformed company row.")
    org = row.get("organization") or {}
    if not isinstance(org, dict):
        raise ProviderError("Apollo returned malformed organization details.")
    if kind == "contact":
        account = row.get("account") or {}
        if not isinstance(account, dict):
            raise ProviderError("Apollo returned malformed account details.")
        employer = dict(account)
        employer["organization"] = org or account.get("organization") or {}
        employer["organization_id"] = row.get("organization_id") or account.get("organization_id")
        employer["name"] = account.get("name") or org.get("name") or row.get("organization_name")
        employer["id"] = row.get("account_id") or account.get("id")
        return company_row(employer, "account")

    country = str(row.get("country") or org.get("country") or "").strip()
    country_names = {name.lower(): code for code, name in HQ.items()} | {"uk": "GB", "usa": "US"}
    return CompanyRow(
        name=str(row.get("name") or org.get("name") or "")[:240],
        domain=safe_domain(row.get("primary_domain") or row.get("domain") or row.get("website_url")
                           or org.get("primary_domain") or org.get("website_url")),
        organization_id=str((row.get("id") if kind == "organization" else
                             row.get("organization_id") or org.get("id")) or "")[:120],
        account_id=str((row.get("id") if kind == "account" else row.get("account_id")) or "")[:120],
        country=country.upper() if country.upper() in HQ else country_names.get(country.lower(), ""),
        employees=row.get("estimated_num_employees") or org.get("estimated_num_employees"),
    )


def list_rows(payload, key):
    if not isinstance(payload, dict) or not isinstance(payload.get(key), list):
        raise ProviderError(f"Provider response did not include {key}.")
    return payload[key]


def next_page(payload, page, size):
    info = payload.get("pagination") or {}
    total = info.get("total_pages")
    if type(total) is int and total >= 0:
        if not size and page <= total:
            raise ProviderError("Apollo pagination returned an empty page before the end.")
        return page < total
    if type(payload.get("total_entries")) is int:
        return page * PAGE_SIZE < payload["total_entries"]
    return size >= PAGE_SIZE


def search_query(offer, tech_uid, excluded_domains, page):
    min_employees, max_employees = RANGES[offer]
    query = {
        "organization_locations[]": list(HQ.values()),
        "organization_num_employees_ranges[]": [f"{min_employees},{max_employees}"],
        "currently_using_any_of_technology_uids[]": [tech_uid],
        "not_organization_websites_list[]": sorted(excluded_domains),
        "page": page,
        "per_page": PAGE_SIZE,
    }
    if offer == Offer.FIT:
        department = "organization_department_or_subdepartment_counts[master_sales]"
        query[department + "[min]"] = 50
        query[department + "[max]"] = max_employees
    return query


class Apollo:
    def __init__(self, key, technology_uids):
        self.key = key
        self.technology_uids = technology_uids

    def call(self, method, path, **kwargs):
        return request(method, APOLLO + path, {"X-Api-Key": self.key}, **kwargs)

    def search(self, offer, domains, page):
        # A bounded query leaves room for encoded filters. The entire exclusion index
        # is also applied to both response buckets before any TheirStack request.
        query = search_query(offer, self.technology_uids[offer], (), page)
        size = len(urlencode(query, doseq=True))
        for domain in sorted(domains):
            size += len(urlencode({"not_organization_websites_list[]": domain})) + 1
            if size > 7000:
                break
            query["not_organization_websites_list[]"].append(domain)
        payload = self.call("POST", "/mixed_companies/search", query=query)
        if not isinstance(payload, dict) or not ({"organizations", "accounts"} & payload.keys()):
            raise ProviderError("Apollo company search did not return result buckets.")
        rows = [
            company_row(row, kind)
            for key, kind in (("organizations", "organization"), ("accounts", "account"))
            for row in (list_rows(payload, key) if key in payload else [])
        ]
        return rows, next_page(payload, page, len(rows))

    def labels(self):
        payload = self.call("GET", "/labels")
        labels = payload if isinstance(payload, list) else list_rows(payload, "labels")
        if any(not isinstance(label, dict) for label in labels):
            raise ProviderError("Apollo returned a malformed list.")
        return labels

    def all_list_members(self):
        for label in self.labels():
            modality = label.get("modality")
            label_id = label.get("id") or label.get("_id")
            name = label.get("name")
            if not label_id or not name or modality not in {"accounts", "contacts"}:
                raise ProviderError("Apollo returned a list with missing or unsupported metadata.")
            kind = "account" if modality == "accounts" else "contact"
            try:
                for row in self.read_pages(modality, {f"{kind}_label_ids": [label_id]}):
                    yield name, company_row(row, kind)
            except ProviderError as error:
                raise ProviderError(f"Could not read Apollo list {name}. {error}", error.status, error.retry) from error

    def read_pages(self, resource, filters):
        for page in range(1, 501):
            result = self.call("POST", f"/{resource}/search", body={
                **filters, "page": page, "per_page": PAGE_SIZE,
            })
            rows = list_rows(result, resource)
            yield from rows
            if not next_page(result, page, len(rows)):
                return
        raise ProviderError(f"Apollo {resource} pagination reached its limit before completion.")

    def managed_lists(self):
        names = set(LISTS.values())
        current = {label["name"]: label.get("id") or label.get("_id") for label in self.labels()
                   if label.get("name") in names and label.get("modality") == "accounts"}
        for name in sorted(names - current.keys()):
            result = self.call("POST", "/labels", body={"name": name, "modality": "accounts"})
            label = result.get("label") or {}
            current[name] = label.get("id") or label.get("_id")
        if not all(current.values()):
            raise ProviderError("Apollo did not return the three managed list IDs.")
        return current

    def account(self, account_id):
        payload = self.call("GET", f"/accounts/{quote(account_id, safe='')}")
        account = payload.get("account")
        if not isinstance(account, dict) or str(account.get("id")) != account_id:
            raise ProviderError("Apollo did not confirm the saved account identity.")
        return account

    def account_id(self, candidate):
        def same_company(row):
            item = company_row(row, "account")
            return (candidate.organization_id and item.organization_id == candidate.organization_id
                    or candidate.domain and item.domain == candidate.domain
                    and (not item.organization_id or not candidate.organization_id))

        if candidate.account_id:
            if not same_company(self.account(candidate.account_id)):
                raise ProviderError("Apollo saved account belongs to another company.")
            return candidate.account_id
        # Read back existing accounts before retrying a potentially accepted creation.
        matches = [row for row in self.read_pages("accounts", {"q_organization_name": candidate.name})
                   if same_company(row)]
        if not matches:
            details = {"name": candidate.name, "domain": candidate.domain}
            if candidate.organization_id:
                details["organization_id"] = candidate.organization_id
            result = self.call("POST", "/accounts/bulk_create", body={"accounts": [details], "run_dedupe": True})
            matches = [row for key in ("created_accounts", "accounts", "existing_accounts")
                       for row in result.get(key, []) if same_company(row)]
        ids = {str(row["id"]) for row in matches if row.get("id")}
        if len(ids) != 1:
            raise ProviderError("Apollo account identity could not be confirmed uniquely.")
        return ids.pop()

    def memberships(self, account_id, lists):
        account = self.account(account_id)
        ids = account.get("label_ids")
        if isinstance(ids, list):
            return {name for name, label_id in lists.items() if label_id in ids}
        result = set()
        for name, label_id in lists.items():
            filters = {"account_label_ids": [label_id]}
            if account.get("name"):
                filters["q_organization_name"] = account["name"]
            if any(str(row.get("id")) == account_id for row in self.read_pages("accounts", filters)):
                result.add(name)
        return result

    def change_memberships(self, account_id, names, add):
        endpoint = "add_entity_ids_to_label_names" if add else "remove_entity_ids_from_label_names"
        self.call("POST", f"/labels/{endpoint}", body={
            "entity_ids": [account_id], "label_names": sorted(names),
        })


class TheirStack:
    def __init__(self, keys, credits):
        self.keys = keys
        self.credits = credits

    def lookup(self, slot, domain, technology):
        headers = {"Authorization": f"Bearer {self.keys[slot - 1]}"}
        if technology:
            payload = request("POST", THEIRSTACK + "/companies/technologies", headers,
                              body={"company_domain": domain, "keyword_slug_or": [technology], "limit": 1})
        else:
            payload = request("POST", THEIRSTACK + "/companies/search", headers,
                              body={"company_domain_or": [domain], "limit": 1})
        rows = list_rows(payload, "data")
        if not rows:
            return None
        record = rows[0]
        if not isinstance(record, dict):
            raise ProviderError("TheirStack returned a malformed company record.")
        if not technology:
            if safe_domain(record.get("domain")) != domain:
                raise ProviderError("TheirStack returned a company outside the requested domain.")
            return {"domain": domain}
        details = record.get("technology") or {}
        if not isinstance(details, dict) or details.get("slug") != technology:
            raise ProviderError("TheirStack returned a technology outside the requested filter.")
        return {"slug": details["slug"], "name": details.get("name", ""), "confidence": record.get("confidence")}


class SimulatedApolloIntake:
    def search(self, offer, domains, page):
        low, high = RANGES[offer]
        rows = SimulatedCompany.objects.exclude(domain__in=domains).filter(
            country__in=HQ, employees__range=(low, high),
            apollo_technologies__contains=[offer],
        ).order_by("organization_id")
        if offer == Offer.FIT:
            rows = rows.filter(sales__gte=50)
        offset = (page - 1) * PAGE_SIZE
        batch = list(rows[offset:offset + PAGE_SIZE + 1])
        return [self.row(item) for item in batch[:PAGE_SIZE]], len(batch) > PAGE_SIZE

    @staticmethod
    def row(company):
        return CompanyRow(company.name, company.domain, company.organization_id, company.account_id or "",
                          company.country, company.employees)

    def all_list_members(self):
        for item in SimulatedCompany.objects.exclude(lists=[]).iterator():
            for name in item.lists:
                yield name, self.row(item)

    def managed_lists(self):
        return {name: name for name in LISTS.values()}

    def account_id(self, candidate):
        item = SimulatedCompany.objects.get(organization_id=candidate.organization_id)
        if not item.account_id:
            item.account_id = f"account-{item.organization_id}"
            item.save(update_fields=["account_id"])
        return item.account_id

    def memberships(self, account_id, lists):
        return set(lists) & set(SimulatedCompany.objects.get(account_id=account_id).lists)

    def change_memberships(self, account_id, names, add):
        item = SimulatedCompany.objects.get(account_id=account_id)
        current = set(item.lists)
        item.lists = sorted(current | names if add else current - names)
        item.save(update_fields=["lists"])


class SimulatedTheirStack:
    credits = (10000,) * 4

    def lookup(self, slot, domain, technology):
        values = SimulatedCompany.objects.get(domain=domain).theirstack_technologies
        if values is None:
            return None
        if technology is None:
            return {"domain": domain}
        return {"slug": technology, "confidence": "low"} if technology in values else None


def scope():
    if settings.SAAS_MODE == "live":
        return "apollo:" + settings.SAAS_APOLLO_TENANT
    return "simulation"


def providers():
    if settings.SAAS_MODE == "simulation":
        return SimulatedApolloIntake(), SimulatedTheirStack()
    if settings.SAAS_MODE != "live":
        raise ProviderError("Unknown SaaS intake mode.")
    uids = {Offer.FIT: settings.SAAS_APOLLO_SALESFORCE_UID, Offer.PREBUILT: settings.SAAS_APOLLO_MONDAY_UID}
    if not all([settings.SAAS_APOLLO_KEY, settings.SAAS_APOLLO_TENANT.strip(), *uids.values()]):
        raise ProviderError("Configure the Apollo tenant, API credential and both exact technology identifiers.")
    if (len(settings.SAAS_APOLLO_TENANT) > 72 or len(set(uids.values())) != 2
            or settings.SAAS_APOLLO_DAILY_PAGES < 1):
        raise ProviderError("Configure a valid Apollo tenant, distinct technologies and a positive page budget.")
    keys, credits = settings.SAAS_THEIRSTACK_KEYS, settings.SAAS_THEIRSTACK_CREDITS
    if len(set(keys)) != 4 or not all(keys) or len(credits) != 4 or min(credits) < 3:
        raise ProviderError("Configure four distinct TheirStack accounts and their approved credit budgets.")
    return Apollo(settings.SAAS_APOLLO_KEY, uids), TheirStack(keys, credits)
