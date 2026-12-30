from collections import Counter, defaultdict
from statistics import median
from math import ceil
from django.db.models import Sum
from gtm.measurement.events import History
from .models import Event, Operation


def performance(qs, at, dimension):
    history = History(at)
    costs = {
        r["buyer__job"]: r["amount"]
        for r in Operation.objects.filter(at__lte=at)
        .values("buyer__job")
        .annotate(amount=Sum("consumed"))
    }
    audits = defaultdict(list)
    for event in Event.objects.filter(kind="audit", at__lte=at):
        audits[event.job_id].append(event.data["input"])
    groups = defaultdict(Counter)
    durations = defaultdict(list)
    for job in qs:
        a = job.assignment
        unit = str(a.company_id)
        events = history.by[unit]
        attempts = [e for e in events["attempt"] if e.at >= a.created_at]
        first = attempts[0].data if attempts else {}
        ready = next((e.data for e in events["ready"] if "decision" in e.data), {})
        decision = ready.get("decision", {})
        ctx = ready.get("context", job.context)
        labels = {
            **ctx,
            "country": a.company.country,
            "offer": a.offer,
            "role": first.get("role") or "No attributed touch",
            "version": decision.get("version"),
            "override": decision.get("override") or "Default hierarchy",
            "channel": first.get("channel"),
            "priority": ready.get("position"),
        }
        label = str(labels.get(dimension) or "Unknown")
        g = groups[label]
        g["companies"] += 1
        g["ready"] += int(job.ready)
        g["first_choice_available"] += int(ready.get("position") == 1)
        g["credits"] += costs.get(job.pk, 0)
        for audit in audits[job.pk]:
            g["audited"] += 1
            g["accepted"] += int(audit["verdict"] == "appropriate")
            g["review_seconds"] += audit.get("seconds", 0)
        if job.first_ready:
            durations[label].append(
                max(0, (job.first_ready - a.created_at).total_seconds())
            )
        dials = Counter(
            (e.data.get("person") or e.id, e.data.get("sequence", ""))
            for e in events["dial"]
            if e.at >= a.created_at
        )
        g["attempts"] += sum(dials.values())
        g["first_calls"] += len(dials)
        g["second_calls"] += sum(n >= 2 for n in dials.values())
        g["unique_called"] += len({p for p, _ in dials})
        if not attempts:
            continue
        g["contacted"] += 1
        for kind in ("booked", "qualified", "first_build", "signature"):
            outcomes = [e for e in events[kind] if e.at >= attempts[0].at]
            g[kind] += int(bool(outcomes))
            if kind == "signature":
                g["blueprints"] += int(
                    any(e.data.get("type") == "blueprint" for e in outcomes)
                )
        replies = {
            str(e.data.get("response", "")).lower()
            for k in ("reply", "human_reply", "linkedin_reply")
            for e in events[k]
            if e.at >= attempts[0].at
        }
        for value in ("positive", "referral", "wrong person"):
            g[value] += int(value in replies)
    for label, g in groups.items():
        times = sorted(durations[label])
        if times:
            g["median_seconds"] = round(median(times))
            g["p90_seconds"] = round(times[ceil(len(times) * 0.9) - 1])
        for key, denom in [
            ("credits", "ready"),
            ("credits", "qualified"),
            ("accepted", "audited"),
            ("positive", "contacted"),
            ("referral", "contacted"),
            ("wrong person", "contacted"),
            ("review_seconds", "companies"),
        ]:
            if g[denom]:
                g[key + "_per_" + denom] = round(g[key] / g[denom], 3)
    return groups
