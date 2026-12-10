import hashlib
import json
from datetime import timedelta
from zoneinfo import ZoneInfo


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def upcoming_week(day):
    return day + timedelta(days=7 - day.weekday())


def travel_location(period):
    return period.country, period.city, period.zone, period.uncertain


def plan(config, week):
    periods = list(config.travel.all())
    days = [(week + timedelta(days=offset)) for offset in range(7)]
    segments = []
    for day in days:
        period = next((period for period in periods if period.start <= day <= period.end), None)
        country, city, zone, uncertain = travel_location(period) if period else (
            config.country, config.city, config.zone, False,
        )
        location = {"country": country, "city": city, "zone": zone, "uncertain": uncertain}
        if segments and all(segments[-1][field] == value for field, value in location.items()):
            segments[-1]["end"] = day.isoformat()
        else:
            segments.append({**location, "start": day.isoformat(), "end": day.isoformat()})
    return {
        "locations": segments, "terms": config.terms, "markets": config.markets,
        "organizers": config.organizers, "city_filter": config.city_filter,
        "region_filter": config.region_filter, "format_filter": config.format_filter,
        "online": {"kind": "online", "start": days[0].isoformat(), "end": days[-1].isoformat()},
    }


def pass_scopes(snapshot):
    physical = [
        {"kind": "physical", **segment} for segment in snapshot["locations"] if not segment["uncertain"]
    ]
    if snapshot["format_filter"] == "online":
        physical = []
    # The online pass also checks hybrid listings with publicly available remote access.
    return [*physical, snapshot["online"]]


def automatic_week(config, at):
    local = at.astimezone(ZoneInfo(config.zone))
    sunday = local.date() - timedelta(days=(local.weekday() + 1) % 7)
    if local.date() == sunday and local.hour < config.refresh_hour:
        return None
    return sunday + timedelta(days=1)
