import ipaddress
import re
from datetime import UTC, date, datetime, time
from urllib.parse import unquote_plus, urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rest_framework import serializers

from .models import COUNTRIES
from .planning import digest


TRACKERS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id", "gclid", "fbclid"}
FORMATS = {"in_person": "In person", "online": "Online", "hybrid": "Hybrid"}
AVAILABILITY = {"available", "sold_out", "cancelled", "postponed", "unknown"}
COUNTRY_ALIASES = {"nl": "NL", "netherlands": "NL", "nederland": "NL", "ba": "BA",
                   "bosnia and herzegovina": "BA", "bosnia & herzegovina": "BA", "bosna i hercegovina": "BA"}


def public_url(value):
    if not isinstance(value, str) or len(value) > 1000 or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return ""
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        if (parts.scheme not in {"https", "http"} or parts.username is not None
                or "." not in host or host.endswith((".localhost", ".local", ".internal"))
                or parts.port is not None and parts.port not in {80, 443}):
            return ""
        if ":" in host:
            return ""
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            return ""
        if not re.fullmatch(r"[a-z0-9.-]+", host) or not re.search(r"[a-z]", host.rsplit(".", 1)[1]):
            return ""
        query = "&".join(parameter for parameter in parts.query.split("&")
                         if unquote_plus(parameter.partition("=")[0]).lower() not in TRACKERS)
        return urlunsplit((parts.scheme, host, parts.path or "/", query, parts.fragment))
    except (ValueError, UnicodeError):
        return ""


def event_url(value):
    url = public_url(value)
    if not url:
        return ""
    parts = urlsplit(url)
    path = parts.path.strip("/").lower()
    generic = {"", "calendar", "events", "agenda", "event", "search", "upcoming", "whats-on"}
    return url if path not in generic or parts.query or parts.fragment else ""


def normalized(value):
    return " ".join(value.casefold().split())


def optional_text(limit):
    return serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=limit)


class Listing(serializers.Serializer):
    title = serializers.CharField(max_length=220)
    organizer = optional_text(160)
    source_url = serializers.CharField(max_length=1000)
    date = serializers.RegexField(r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
    date_evidence = serializers.CharField(max_length=320)
    time = optional_text(30)
    zone = optional_text(100)
    published_time = optional_text(60)
    published_zone = optional_text(80)
    format = serializers.ChoiceField(choices=FORMATS)
    remote_public = serializers.BooleanField(required=False, default=False)
    country = optional_text(100)
    city = optional_text(100)
    region = optional_text(100)
    venue = optional_text(160)
    language = optional_text(100)
    price = optional_text(100)
    currency = optional_text(10)
    availability = serializers.ChoiceField(choices=sorted(AVAILABILITY), required=False, default="unknown")
    registration_url = optional_text(1000)
    description = optional_text(450)
    event_id = optional_text(180)
    organizer_listing = serializers.BooleanField(required=False, default=False)
    updated_on = optional_text(10)
    recurring = serializers.BooleanField(required=False, default=False)


def utc_instant(day, clock, zone):
    if not clock or not zone:
        return None
    try:
        tz = ZoneInfo(zone)
        local = datetime.combine(day, time.fromisoformat(clock))
    except (ValueError, ZoneInfoNotFoundError):
        return None
    utc = {local.replace(tzinfo=tz, fold=fold).astimezone(UTC) for fold in (0, 1)}
    valid = [instant for instant in utc if instant.astimezone(tz).replace(tzinfo=None) == local]
    return valid[0].isoformat() if len(valid) == 1 else None


# Month spellings accepted when the citation uses public-facing local dates.
MONTHS = (
    "january januari januar siječanj sijecanj siječnja", "february februari februar veljača veljače",
    "march maart mart ožujak ožujka", "april travanj travnja", "may mei maj svibanj svibnja",
    "june juni jun lipanj lipnja", "july juli jul srpanj srpnja", "august augustus avgust kolovoz kolovoza",
    "september septembar rujan rujna", "october oktober oktobar listopad listopada",
    "november novembar studeni studenoga", "december decembar prosinac prosinca",
)


def supports_date(excerpt, day):
    text = normalized(excerpt)
    d, m, y = day.day, day.month, day.year
    declared_years = set(re.findall(r"(?<!\d)(?:19|20)\d{2}(?!\d)", text))
    if declared_years and str(y) not in declared_years:
        return False
    if re.search(rf"(?<!\d){day.isoformat()}(?!\d)", text):
        return True
    months = {variant for month in MONTHS[m - 1].split() for variant in (month, month[:3])}
    names = "(?:" + "|".join(sorted(months)) + ")"
    number = rf"0?{d}(?:st|nd|rd|th)?"
    return bool(re.search(rf"\b(?:{number}[. ]+{names}|{names}[. ]+{number})\b", text)
                or re.search(rf"(?<![\d/-])0?{d}[./-]0?{m}(?:[./-]{y})?(?![\d/-])", text)
                or re.search(rf"(?<![\d/-])0?{m}/0?{d}/{y}(?![\d/-])", text))


def eligible(facts, scope, snapshot):
    if not scope["start"] <= facts["date"] <= scope["end"]:
        return False
    if scope["kind"] == "online":
        return (snapshot["format_filter"] != "in_person"
                and (facts["format"] == "online" or facts["format"] == "hybrid" and facts["remote_public"]))
    return (facts["format"] in {"in_person", "hybrid"} and facts["country"] == scope["country"]
            and all(not snapshot[f"{field}_filter"]
                    or normalized(facts[field]) == normalized(snapshot[f"{field}_filter"])
                    for field in ("city", "region")))


def normalize_listing(record, scope, snapshot, checked_at):
    fields = dict(record.fields)
    if isinstance(fields.get("format"), str):
        fields["format"] = normalized(fields["format"]).replace("-", "_").replace(" ", "_")
    form = Listing(data=fields)
    if not form.is_valid():
        return None
    facts = {key: value if value is not None else "" for key, value in form.validated_data.items()}
    for key in ("organizer", "time", "zone", "published_time", "published_zone", "country", "city", "region", "venue", "language", "price",
                "currency", "registration_url", "description", "event_id", "updated_on"):
        facts.setdefault(key, "")
    url = event_url(facts.pop("source_url"))
    excerpt = facts.pop("date_evidence")
    try:
        day = date.fromisoformat(facts["date"])
    except ValueError:
        return None
    if not url or url != record.url or not supports_date(excerpt, day):
        return None
    facts["country"] = COUNTRY_ALIASES.get(normalized(facts["country"]), "")
    if facts["format"] == "online":
        facts.update(country="", city="", region="", venue="")
    elif facts["country"] not in COUNTRIES and facts["format"] == "in_person":
        return None
    if facts["time"] and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", facts["time"]):
        return None
    if facts["updated_on"]:
        try:
            facts["updated_on"] = date.fromisoformat(facts["updated_on"]).isoformat()
        except ValueError:
            facts["updated_on"] = ""
    if not eligible(facts, scope, snapshot):
        return None
    facts["registration_url"] = public_url(facts["registration_url"])
    if normalized(facts["price"]) == "free":
        extract = normalized(record.price_extract)
        confirms_free = re.search(r"\b(free|gratis|besplatno)\b", extract)
        conditional = re.search(r"\b(not|only|except|unless|from|if|niet|samo|nije)\b", extract)
        if not confirms_free or conditional:
            facts["price"] = ""
    facts["instant"] = utc_instant(day, facts["time"], facts["zone"])
    facts["notes"] = []
    if facts["time"] and facts["zone"] and not facts["instant"]:
        facts["notes"].append("Published time could not be converted unambiguously.")
    facts["sources"] = [{
        "url": url, "checked_at": checked_at.isoformat(), "extract": excerpt, "opened": record.opened,
        "organizer": facts["organizer_listing"] and record.opened, "fixture": record.fixture,
        "date": facts["date"], "time": facts["time"], "zone": facts["zone"], "availability": facts["availability"],
        "in_search_results": record.in_search_results,
    }]
    facts["checked_at"] = checked_at.isoformat()
    return facts


def identity_keys(facts):
    day = facts["date"]
    url = facts["sources"][0]["url"]
    yield digest(["url", url, day])
    if facts["event_id"]:
        yield digest(["provider", urlsplit(url).hostname, facts["event_id"], day])
    location = ["online"] if facts["format"] == "online" else [facts["country"], facts["city"], facts["venue"]]
    if facts["organizer"] and all(location):
        yield digest(["exact", day, *map(normalized, [facts["title"], facts["organizer"], *location])])


def merge_facts(first, other):
    def precedence(facts):
        primary = facts["sources"][0]["organizer"]
        return primary, facts["updated_on"] if primary else ""

    preferred = max((first, other), key=precedence)
    winner = dict(preferred)
    sources = {}
    for source in [*other["sources"], *first["sources"], preferred["sources"][0]]:
        sources[source["url"]] = source
    winner["sources"] = [sources.pop(preferred["sources"][0]["url"]), *sources.values()]
    winner["notes"] = list(dict.fromkeys(first["notes"] + other["notes"]))
    winner["remote_public"] = first["remote_public"] or other["remote_public"]
    for field in ("time", "zone", "availability"):
        values = {first[field], other[field]} - {"", "unknown"}
        if len(values) > 1 and not (preferred["updated_on"] and precedence(first) != precedence(other)):
            if field == "availability":
                winner[field] = next((value for value in ("cancelled", "postponed", "sold_out") if value in values), "unknown")
                winner["notes"].append("Sources disagree on availability.")
            else:
                winner["instant"] = None
                winner["notes"].append(f"Sources disagree on the published {field}.")
        elif len(values) == 1 and winner[field] in {"", "unknown"}:
            winner[field] = values.pop()
    if winner["time"] != preferred["time"] or winner["zone"] != preferred["zone"]:
        winner["instant"] = None
    winner["checked_at"] = max(first["checked_at"], other["checked_at"])
    return winner
