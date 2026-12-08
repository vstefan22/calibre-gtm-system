from django.db.models.functions import Lower, Trim

COUNTRY_LABELS = {"US": "US", "UK": "UK", "CA": "Canada", "AU": "Australia"}
COUNTRY_ALIASES = {
    "us": "US", "usa": "US", "united states": "US", "united states of america": "US",
    "gb": "UK", "uk": "UK", "united kingdom": "UK",
    "ca": "CA", "canada": "CA",
    "au": "AU", "australia": "AU",
}
COUNTRY_OPTIONS = (*COUNTRY_LABELS.values(), "Other")


def normalize_country(value):
    return COUNTRY_ALIASES.get(value.strip().lower(), value)


def country_option(value):
    return COUNTRY_LABELS.get(normalize_country(value), "Other") if value.strip() else ""


def filter_country(prospects, value):
    if not value:
        return prospects
    key = value.strip().lower()
    prospects = prospects.alias(normalized_country=Lower(Trim("country")))
    if key == "other":
        return prospects.exclude(normalized_country__in=("", *COUNTRY_ALIASES))
    if code := COUNTRY_ALIASES.get(key):
        return prospects.filter(normalized_country__in=[alias for alias, target in COUNTRY_ALIASES.items() if target == code])
    return prospects.filter(normalized_country=key)
