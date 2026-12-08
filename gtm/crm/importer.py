import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.functions import Lower

from gtm.intake import digest, serialize_intake
from gtm.models import Company, Contact, RosterSlot, Suppression

from .models import Activity, Campaign, Deal, Experiment, ImportBatch, ImportRow, Prospect
from .schema import ACTIVITY, DATE_FIELDS, DEALS, MAIN, MANUAL_FIELDS, METRICS, MONEY_FIELDS, NUMBER_FIELDS, SCHEMAS, TESTS

AMSTERDAM = ZoneInfo("Europe/Amsterdam")
EPOCH = datetime(1899, 12, 30)
MODELS = {MAIN: Prospect, TESTS: Experiment, ACTIVITY: Activity, DEALS: Deal}


def heading(value):
    return " ".join(str(value).strip().lower().split())


def stable_id(workbook, gid, key):
    return uuid5(NAMESPACE_URL, f"calibre-crm:{workbook}:{gid}:{key}")


def parse_date(value):
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        return (EPOCH + timedelta(days=value)).date()
    value = str(value).strip()
    try:
        return date.fromisoformat(value)
    except ValueError:
        return datetime.strptime(value, "%m/%d/%Y").date()


def parse_timestamp(value):
    if isinstance(value, (float, int)) and not isinstance(value, bool):
        observed = EPOCH + timedelta(days=value)
        if observed.time() == datetime.min.time():
            return None
    else:
        value = str(value).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}", value):
            return None
        try:
            observed = datetime.fromisoformat(value)
        except ValueError:
            observed = datetime.strptime(value, "%m/%d/%Y %H:%M:%S")
    if observed.tzinfo is None:
        early = observed.replace(tzinfo=AMSTERDAM, fold=0)
        late = observed.replace(tzinfo=AMSTERDAM, fold=1)
        if early.utcoffset() != late.utcoffset():
            raise ValueError("Ambiguous Amsterdam timestamp. Include an explicit offset.")
        observed = early
    return observed.astimezone(timezone.utc)


def typed(field, value):
    if value is None or value == "":
        return None if field in DATE_FIELDS | MONEY_FIELDS | NUMBER_FIELDS | {"occurred_at"} else ""
    if isinstance(value, str) and value.lstrip().startswith("="):
        raise ValueError(f"{field}: a formula cannot be imported as operator data.")
    if field in DATE_FIELDS:
        return parse_date(value)
    if field == "occurred_at":
        return parse_timestamp(value)
    if field in MONEY_FIELDS:
        return Decimal(re.sub(r"[,\s$€£]", "", str(value)))
    if field in NUMBER_FIELDS:
        number = Decimal(str(value).replace(",", ""))
        if number < 0 or int(number) != number:
            raise ValueError(f"{field}: expected a nonnegative whole number.")
        return int(number)
    return str(value)


def domain_of(value):
    if not value:
        return ""
    return (urlsplit(value if "://" in value else "https://" + value).hostname or "").lower().removeprefix("www.")


def exact_uuid(query, value):
    try:
        return query.filter(pk=UUID(value)).first()
    except (ValueError, TypeError):
        return None


def one(rows):
    matches = list(rows[:2])
    return matches[0] if len(matches) == 1 else None


def company_contact(data, company_ref="", contact_ref=""):
    label = data.get("company_label", "")
    domain = domain_of(data.get("website", ""))
    by_label = Company.objects.annotate(folded=Lower("name")).filter(folded=label.lower())
    if company_ref:
        company = exact_uuid(Company.objects.all(), company_ref)
        if not company or (label and company.name.casefold() != label.casefold()) or (domain and company.domain != domain):
            return None, None, "Company ID needs corroboration."
    else:
        company = one(Company.objects.filter(domain=domain)) if domain else one(by_label)
        if company and label and company.name.casefold() != label.casefold():
            return None, None, "Website and company label disagree."
    if not company:
        return None, None, "Company identity needs review."
    slots = RosterSlot.objects.filter(company=company).values("contact_id")
    contacts = Contact.objects.filter(pk__in=slots)
    email = data.get("email", "")
    name = data.get("contact_name", "")
    if contact_ref:
        contact = exact_uuid(contacts, contact_ref)
        if not contact or (name and contact.name.casefold() != name.casefold()):
            return company, None, "Contact ID needs corroboration."
    else:
        possible = contacts.filter(email__iexact=email) if email else contacts.filter(name__iexact=name)
        contact = one(possible) if name or email else None
        if not contact and (name or email):
            return company, None, "Contact identity needs review."
    return company, contact, ""


def preserve_historical_suppression(data):
    kind = data["kind"].strip().casefold()
    channel = data["channel"].strip().casefold()
    phone_dnc = channel in {"phone", "call"} and data["response"].strip().casefold() == "dnc"
    if kind not in {"opt out", "opt-out"} and not phone_dnc:
        return ""
    scope = {"email": "email", "phone": "call", "call": "call", "linkedin": "linkedin"}.get(channel)
    if not scope or not data["company"] or not data["contact"]:
        return "Historical opt-out needs channel or contact review."
    Suppression.objects.get_or_create(
        scope="person", key=data["contact"].person_key, channel=scope,
        defaults={"reason": "Corroborated historical CRM opt-out"},
    )
    return ""


def validate_snapshot(payload):
    if not isinstance(payload, dict) or not all(isinstance(payload.get(k), str) and 0 < len(payload[k]) <= 240
                                                for k in ("workbook", "snapshot")):
        raise ValueError("Supply workbook and snapshot identifiers.")
    tabs = payload.get("tabs")
    if not isinstance(tabs, dict) or set(tabs) != set(SCHEMAS):
        raise ValueError("Supply only the five specified gids, including empty tabs.")
    for gid, tab in tabs.items():
        if not isinstance(tab, dict) or not isinstance(tab.get("headers"), list) or not isinstance(tab.get("rows"), list):
            raise ValueError(f"Tab {gid}: expected headers and rows.")
        headers = [heading(header) for header in tab["headers"]]
        missing = {heading(h) for h in SCHEMAS[gid]} - set(headers)
        duplicates = {h for h, n in Counter(headers).items() if n > 1}
        if missing or duplicates:
            raise ValueError(f"Tab {gid}: missing {', '.join(sorted(missing)) or 'none'}; duplicate {', '.join(sorted(duplicates)) or 'none'}.")
    return tabs


def import_record(gid, workbook, raw, occurrences):
    if gid == METRICS:
        return None, "", "snapshot"
    data = {field: typed(field, raw.get(name)) for name, field in SCHEMAS[gid].items()}
    note = ""
    if gid == TESTS:
        if not data["code"].strip():
            raise ValueError("Experiment ID is required.")
        data["manual"] = {key: data.pop(key) for key in MANUAL_FIELDS}
        key = data["code"]
    else:
        if not data["company_label"].strip():
            raise ValueError("Company is required.")
        key = data.get("event_ref")
        company, contact, note = company_contact(data, data.pop("company_ref", ""), data.pop("contact_ref", ""))
        data["company"] = company
        if gid in (ACTIVITY, MAIN):
            data["contact"] = contact
        if gid == ACTIVITY:
            data.pop("event_ref", None)
            if not data["kind"]:
                raise ValueError("Activity Type is required.")
            if data["date"] is None:
                timestamp = data["occurred_at"]
                raw_time = raw.get("Outreach Timestamp")
                data["date"] = timestamp.astimezone(AMSTERDAM).date() if timestamp else parse_date(raw_time) if raw_time else None
            if contact and company:
                data["prospect"] = one(Prospect.objects.filter(company=company, contact=contact))
            data["source"] = "historical"
        if gid == DEALS and data["stage"].casefold() == "closed lost" and not data["lost_reason"]:
            note = "; ".join(filter(None, (note, "Closed Lost has no recorded reason.")))
        if not key:
            fingerprint = digest(raw)
            occurrences[fingerprint] += 1
            key = f"{fingerprint}:{occurrences[fingerprint]}"
        campaign_name = data.pop("campaign", raw.get("Campaign", ""))
        test_code = data.pop("test", raw.get("Test", ""))
        if campaign_name:
            data["campaign_ref"] = historical_campaign(campaign_name)
        if test_code:
            test_code = catalog_label(test_code)
            data["experiment"] = Experiment.objects.get_or_create(
                code=test_code, defaults={"historical_reference": True},
            )[0]
    if gid == MAIN and workbook == "apollo-stage":
        if not data["email"] or not data["contact_name"].strip():
            raise ValueError("Apollo candidate needs an email and contact name.")
        if data["country"] not in {"US", "UK", "CA", "AU"}:
            note = "; ".join(filter(None, (note, "Country could not be resolved to a pilot market.")))
        if any(isinstance(value, str) and value.lstrip().startswith("=") for value in raw.get("Raw Apollo row", [])):
            raise ValueError("Formula found in the raw Apollo candidate.")
    model = MODELS[gid]
    pk = stable_id(workbook, gid, key)
    existing = model.objects.filter(pk=pk).first()
    if not existing and gid == TESTS:
        existing = Experiment.objects.filter(code=data["code"]).first()
        if existing and existing.historical_reference:
            for field, value in data.items():
                setattr(existing, field, value)
            existing.historical_reference = False
            existing.full_clean()
            existing.save()
            link_imported_campaigns(existing, raw)
            return existing.pk, note, "imported"
    if existing:
        if gid == ACTIVITY and raw.get("Event ID"):
            candidate = {field: value for field, value in data.items() if field not in {"company", "contact", "prospect"}}
            if any(getattr(existing, field) != value for field, value in candidate.items()):
                return existing.pk, "Existing Event ID has different facts. Review conflicting source rows.", "review"
        if gid == ACTIVITY:
            note = "; ".join(filter(None, (note, preserve_historical_suppression(data))))
        return existing.pk, note, "duplicate"
    if gid == MAIN and (company or data["email"]):
        duplicates = Prospect.objects.filter(company=company, contact=contact) if contact else Prospect.objects.filter(
            company_label__iexact=data["company_label"], email__iexact=data["email"],
        )
        if (contact or data["email"]) and duplicates.exists():
            note = "; ".join(filter(None, (note, "Possible duplicate prospect. No automatic merge.")))
    record = model(id=pk, **data)
    record.full_clean()
    record.save(force_insert=True)
    if gid == TESTS:
        link_imported_campaigns(record, raw)
    if gid == ACTIVITY:
        note = "; ".join(filter(None, (note, preserve_historical_suppression(data))))
    return pk, note, "review" if note else "imported"


def catalog_label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 180 or value.lstrip().startswith("="):
        raise ValueError("Campaign and experiment references need a name of at most 180 characters.")
    return value


def historical_campaign(name):
    return Campaign.objects.get_or_create(name=catalog_label(name))[0]


def link_imported_campaigns(experiment, raw):
    names = raw.get("Eligible Campaigns") or []
    if not isinstance(names, list):
        names = [names]
    experiment.campaigns.add(*(historical_campaign(name) for name in names))


@transaction.atomic
def import_snapshot(payload, *, apply=False):
    tabs = validate_snapshot(payload)
    serialize_intake()
    workbook, snapshot = payload["workbook"], payload["snapshot"]
    checksum = digest(tabs)
    existing = ImportBatch.objects.filter(workbook=workbook, snapshot=snapshot).first()
    if existing:
        if existing.digest != checksum:
            raise ValueError("Snapshot identifier was reused with changed content.")
        return {**existing.report, "replay": True}
    batch = ImportBatch.objects.create(workbook=workbook, snapshot=snapshot, digest=checksum)
    results, issues = {}, []
    for gid in (TESTS, MAIN, ACTIVITY, DEALS, METRICS):
        tab = tabs[gid]
        names = {heading(name): name for name in SCHEMAS[gid]}
        headers = [names.get(heading(h), str(h)) for h in tab["headers"]]
        counts, occurrences = Counter(), Counter()
        for number, values in enumerate(tab["rows"], start=2):
            raw = dict(zip(headers, values)) if isinstance(values, list) else {}
            pk, note, status = None, "", "error"
            try:
                if not isinstance(values, list) or len(values) != len(headers):
                    raise ValueError("Row width does not match the header. Include explicit blanks.")
                with transaction.atomic():
                    pk, note, status = import_record(gid, workbook, raw, occurrences)
            except (ValueError, ValidationError, IntegrityError, ArithmeticError, OverflowError) as exc:
                note = str(exc)
            counts[status] += 1
            if note:
                issues.append({"gid": gid, "row": number, "message": note})
            ImportRow.objects.create(
                batch=batch, gid=gid, row_number=number, raw={"cells": raw, "values": values},
                record_id=pk, issue=note, status=status,
            )
        results[gid] = dict(counts)
    report = {"tabs": results, "issues": issues, "snapshot": snapshot, "dry_run": not apply}
    batch.report = report
    batch.save(update_fields=["report"])
    if not apply:
        transaction.set_rollback(True)
    return report
