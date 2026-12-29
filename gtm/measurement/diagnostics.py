from collections import Counter, defaultdict
from datetime import datetime
from .events import DAY, local, ZONE


def comparisons(rows, at):
    """Compare equal calendar spans of fully observed entrants, retaining offer mix."""
    mature = [x for x in rows if x["status"] in ("converted", "missed", "late")]

    def period(x):
        return local(datetime.fromisoformat(x["deadline"] or x["entry"]["at"]))

    pairs = []
    for days in (28, 90, 180):
        groups = [defaultdict(list), defaultdict(list)]
        for row in mature:
            age = (local(at) - period(row)).days
            if 0 <= age < 2 * days:
                groups[age // days][
                    row["entry"]["data"].get("offer") or "Unknown"
                ].append(int(row["success"]))

        def aggregate(group):
            return dict(
                n=sum(map(len, group.values())), wins=sum(map(sum, group.values()))
            )

        a, b = groups
        current, previous = aggregate(a), aggregate(b)
        mix = None
        if (
            a
            and set(a) == set(b)
            and "Unknown" not in a
            and all(min(len(a[k]), len(b[k])) >= 20 for k in a)
        ):
            mix = (
                100 * sum(sum(a[k]) / len(a[k]) * len(b[k]) for k in a) / previous["n"]
            )
        pairs.append(
            dict(days=days, current=current, previous=previous, standardized=mix)
        )
    return pairs


def diagnostics(h):
    # These counts describe observed evidence only. They never imply inbox placement.
    groups = defaultdict(Counter)
    outcomes = defaultdict(dict)
    for kind in (
        "rejected",
        "deferred",
        "accepted",
        "bounce",
        "human_reply",
        "seed_inbox",
        "seed_spam",
        "auth_failure",
    ):
        for x in h.index[kind]:
            if x.ref:
                outcomes[x.unit, x.ref][kind] = x.at
    for e in h.index["message"]:
        result = outcomes[e.unit, e.ref]
        observed = {kind: 1 for kind, stamp in result.items() if stamp >= e.at}
        if not {"accepted", "rejected", "bounce", "deferred"} & observed.keys():
            observed["transport_unknown"] = 1
        for label, key in (
            ("Mailbox", "mailbox"),
            ("Sending domain", "domain"),
            ("Receiving provider", "receiving_provider"),
        ):
            bucket = groups[(label, str(e.data.get(key) or "Unknown"))]
            bucket["submitted"] += 1
            bucket.update(observed)
    for e in h.index["dial"]:
        bucket = groups[("Caller", e.data.get("number") or "Unknown")]
        bucket["initiated"] += 1
        for key in (
            "bad",
            "technical",
            "target",
            "heard",
            "substantive",
            "live_booking",
        ):
            bucket[key] += int(bool(e.data.get(key)))
        for key in ("value", "ask", "objection", "line_type"):
            if e.data.get(key):
                bucket[f"{key} · {e.data[key]}"] += 1
    return [
        dict(dimension=k, label=v, counts=counts) for (k, v), counts in groups.items()
    ]


def investigations(h, metrics):
    for m in metrics:
        if m["id"] == "Q2":
            low = {
                e.unit
                for e in h.index["commercial"]
                if e.data.get("offer") == "fit" and e.data.get("spend", 36000) < 36000
            }
            if low:
                m["diagnose"] = (
                    f"{len(low)} companies below $36,000 avoidable spend. Compare confirmed annual spend with Salesforce edition, licensed seats and employee counts."
                )
        if m["grade"] == "critical":
            yield m


def response_times(h):
    for e in h.obligations:
        end = h.answers.get(e.id)
        stop = end.at if end else h.at
        day = e.at.astimezone(ZONE).replace(hour=0, minute=0, second=0, microsecond=0)
        staffed = 0
        while day < stop:
            if day.weekday() < 5:
                start = max(e.at, day.replace(hour=h.config.get("start_hour", 9)))
                close = min(stop, day + DAY * h.config.get("end_hour", 17) / 24)
                staffed += max(0, (close - start).total_seconds())
            day += DAY
        yield dict(
            company=e.unit,
            name=h.names.get(e.unit, e.unit),
            ref=e.ref,
            answered=bool(end),
            elapsed=round((stop - e.at).total_seconds() / 60, 1),
            staffed=round(staffed / 60, 1),
        )
