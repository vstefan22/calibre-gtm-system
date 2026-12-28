from math import sqrt, ceil, log, log1p, prod
from random import Random
from collections import Counter
from statistics import median


def wilson(x, n):
    p = x / n
    z = 1.96
    return [
        100
        * (p + z * z / (2 * n) + sign * z * sqrt((p * (1 - p) + z * z / (4 * n)) / n))
        / (1 + z * z / n)
        for sign in (-1, 1)
    ]


def band(rule, value):
    def compare(side):
        op = rule[side + "_when"]
        from decimal import Decimal

        limit = Decimal(str(rule[side + "_boundary_pct"]))
        value_for_comparison = Decimal(str(value))
        return {
            "<": value_for_comparison < limit,
            ">": value_for_comparison > limit,
            "<=": value_for_comparison <= limit,
            ">=": value_for_comparison >= limit,
        }[op]

    return "critical" if compare("red") else "good" if compare("green") else "watch"


def clustered(rows):
    totals = Counter(r["company"] for r in rows)
    hits = Counter(r["company"] for r in rows if r["success"])
    n = len(rows)
    if "" in totals or len(totals) < 50 or len(hits) < 10 or len(totals - hits) < 10:
        return None
    if max(totals.values()) > 0.1 * n or n * n < 30 * sum(
        t * t for t in totals.values()
    ):
        return None
    clusters = [(hits[k], totals[k]) for k in sorted(totals)]
    rng = Random(1729)
    samples = []
    for _ in range(5000):
        draw = rng.choices(clusters, k=len(clusters))
        samples.append(100 * sum(x for x, _ in draw) / sum(t for _, t in draw))
    samples.sort()
    return [samples[124], samples[4874]] if samples[124] < samples[4874] else None


def summarize(rule, rows, gaps, window, amount=None, detail=False):
    code = rule["id"]
    eligible = [r for r in rows if r["status"] in ("converted", "missed", "late")]
    top, n = sum(bool(r["success"]) for r in eligible), len(eligible)
    sample = n
    counts = dict(Counter(r["status"] for r in rows))
    if amount is not None:
        top, n = amount
    from decimal import Decimal

    value = Decimal(str(top)) * 100 / Decimal(str(n)) if n and top is not None else None
    if code == "P6":
        durations = [r["days"] for r in eligible if r.get("days") is not None]
        sample = len(durations)
        value = median(durations) if durations else None
    status = "unknown"
    confidence = "descriptive"
    interval = None
    minimum = 5 if rule["review"] == "cost" else rule["minimum_denominator"] or 0
    if code in ("A6", "A7") and counts.get("excluded") and n:
        missing = counts["excluded"]
        if band(rule, 100 * top / (n + missing)) != band(
            rule, 100 * (top + missing) / (n + missing)
        ):
            gaps.append("Unknown answers could change the grade")
    if counts.get("unknown"):
        gaps.append("Missing outcome evidence")
    if not gaps and value is not None:
        if sample < minimum:
            status = "small sample"
        elif rule["review"] == "descriptive" or (
            window and rule["windows"] and window != rule["windows"][0]
        ):
            status = "descriptive"
        else:
            status = band(rule, value)
        if (
            sample >= minimum
            and amount is None
            and code != "P6"
            and rule["review"] == "sample"
        ):
            units = [r["company"] for r in eligible]
            if len(set(units)) == len(units) and all(units):
                interval = wilson(top, n)
            elif detail and sample <= 10000:
                interval = clustered(eligible)
            if interval:
                confidence = (
                    "supported"
                    if status in ("good", "critical")
                    and all(band(rule, v) == status for v in interval)
                    else "provisional"
                )
            else:
                confidence = "descriptive · repeated or sparse observations"
    elif not rows and amount is None and not gaps:
        status = "no entries"
    elif not gaps and counts.get("immature"):
        status = "immature"
    checkpoint = {"E4": 299, "C5": 29, "F5": 598, "F6": 14, "F7": 5990}.get(code)
    warning = False
    if (
        checkpoint
        and sample >= checkpoint
        and not gaps
        and (not window or window == rule["windows"][0])
    ):
        first = eligible[:checkpoint]
        warning = len({r["company"] for r in first}) == checkpoint and not any(
            r["success"] for r in first
        )
    return {
        **rule,
        "zero_checkpoint": checkpoint if warning else None,
        "value": float(value) if value is not None else None,
        "top": top,
        "bottom": n,
        "sample": sample,
        "grade": status,
        "confidence": confidence,
        "interval": interval,
        "counts": counts,
        "gaps": gaps,
        "window": window,
    }


def probability(ps):
    return 1 - prod(1 - p for p in ps)


def required(current, p, goal):
    if current >= goal:
        return 0
    if p == 0:
        return None
    return 1 if p == 1 else ceil((log(1 - goal) - log1p(-current)) / log1p(-p))


def experiment_review(arms, stop, today):
    """One prespecified endpoint. Screen repeated reads without testing segments."""
    if not stop or today <= stop:
        return "Exploratory · enrollment checkpoint pending"
    if any(not a["assigned"] or a["mature"] != a["assigned"] for a in arms.values()):
        return "Exploratory · incomplete follow-up or unmatched assignments"
    if any(
        min(a["converted"], a["mature"] - a["converted"]) < 10 for a in arms.values()
    ):
        return "Descriptive only · fewer than ten successes or misses in an arm"
    return "Checkpoint reached · inspect uncertainty and replicate before changing the campaign"


def holm(values):
    ordered = sorted(values, key=values.get)
    result = {}
    last = 0
    for i, key in enumerate(ordered):
        last = max(last, min(1, values[key] * (len(values) - i)))
        result[key] = last
    return result
