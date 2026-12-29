from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median
from gtm.calendar import shift_months
from gtm.crm.roles import role_option
from .events import DAY, ZONE, local, business, staffed
from .planning import Ledger, forecast
from .registry import RULES, DIMENSIONS, IMPLEMENTATION
from .stats import summarize

TRANSITIONS = {
    "A4": ("approved", "contactable"),
    "F1": ("attempt", "interest"),
    "F2": ("attempt", "booked"),
    "F3": ("booked", "held"),
    "F4": ("held", "qualified"),
    "F5": ("attempt", "qualified"),
    "F6": ("qualified", "first_build"),
    "F7": ("attempt", "first_build"),
    "R2": ("partner", "referral"),
    "R3": ("referral", "held"),
    "R4": ("inbound", "held"),
    "R6": ("interest", "booked"),
    "R7": ("nurture", "qualified"),
    "Q1": ("held", "proof"),
    "Q4": ("qualified", "approver"),
    "Q5": ("qualified", "evaluation_start"),
    "Q7": ("blueprint_offer", "signature"),
    "Q8": ("blueprint_delivery", "first_build"),
    "D1": ("qualified", "implementation_offer"),
    "D2": ("implementation_offer", "terms_discussed"),
    "D3": ("implementation_offer", "first_build"),
    "P1": ("attempt", "first_paid"),
    "P2": ("qualified", "first_paid"),
    "P3": ("qualified", "paid_offer"),
    "P4": ("paid_offer", "first_paid"),
    "B1": ("held", "buyer_action"),
}
ASSESS = {
    "A2": "audit_approval",
    "A3": "audit_rejection",
    "A6": "premise",
    "A7": "remit",
    "Q2": "commercial",
    "Q3": "technical",
}
DUE = {
    "A5": "launch",
    "A8": "scheduled",
    "B2": "buyer_promise",
    "B3": "evidence_request",
    "D4": "decision",
    "D7": "seller_promise",
    "Q6": "evaluation",
    "Q9": "review",
    "P7": "delivery_due",
}
FEEDS = {
    "E1": "delivery",
    "E3": "replies",
    "E4": "delivery",
    "E5": "calendar",
    "E6": "delivery",
    "C1": "voice",
    "F2": "calendar",
    "F3": "calendar",
}


def unique(events, key=lambda e: e.unit):
    seen = set()
    for e in events:
        ident = key(e)
        if ident not in seen:
            seen.add(ident)
            yield e


class Report:
    def __init__(self, h, filters=None):
        self.h = h
        self.filters = filters or {}
        self.ledger = Ledger(h)
        self.plan = forecast(h)

    def match(self, e):
        d = {**self.h.dim.get(e.unit, {})}
        d.update({k: v for k, v in e.data.items() if v})
        for key in DIMENSIONS:
            value = self.filters.get(key)
            if value and value != str(d.get(key) or "Unknown"):
                if (
                    key != "role"
                    or not role_option(value)
                    or role_option(value) != role_option(d.get(key, ""))
                ):
                    return False
        day = local(e.at).isoformat()
        return self.filters.get("start", "") <= day <= self.filters.get("end", "9999")

    def metric(self, code, window=None, detail=False):
        rule = RULES[code]
        window = window or next(iter(rule["windows"]), None)
        h = self.h
        idx = h.index
        at = h.at
        today = local(at)
        rows = []
        gaps = []
        amount = None
        ledger = self.ledger
        cfg = h.config

        def add(e, success=None, *, deadline=None, out=None, state=None, reason=""):
            if not self.match(e):
                return
            if state is None:
                if deadline and deadline > at:
                    state = "immature"
                elif success is None:
                    state = "unknown"
                elif success:
                    state = "converted"
                else:
                    state = (
                        "late" if out and deadline and out.at > deadline else "missed"
                    )
            days = (out.at - e.at).total_seconds() / 86400 if out else None
            entry = e.view()
            entry["data"] = {
                **entry["data"],
                "offer": entry["data"].get("offer")
                or h.dim.get(e.unit, {}).get("offer"),
            }
            rows.append(
                dict(
                    company=e.unit,
                    name=h.names.get(e.unit, e.data.get("name") or e.ref or e.unit),
                    status=state,
                    success=success,
                    reason=reason,
                    days=days,
                    entry=entry,
                    outcome=out.view() if out else None,
                    deadline=deadline.isoformat() if deadline else None,
                )
            )

        if code in ["E4", "E6"] and not h.covered("replies"):
            gaps.append("Check reply coverage")
        if code in FEEDS and not h.covered(FEEDS[code]):
            gaps.append("Check " + FEEDS[code] + " coverage")
        if code in TRANSITIONS:
            start, finish = TRANSITIONS[code]
            entries = idx[start] if code in ("R7", "Q7", "Q8") else unique(idx[start])
            for e in entries:
                u = e.unit
                if (
                    code in ("P1", "P2", "P3", "P4")
                    and u in h.wins
                    and h.wins[u].at < e.at
                ):
                    add(e, state="excluded", reason="Already acquired")
                    continue
                if (
                    code in ("F6", "D1")
                    and e.data.get("implementation_eligible") is False
                ):
                    add(e, state="excluded", reason="Implementation does not apply")
                    continue
                if code == "Q5" and not e.data.get("requires_evaluation"):
                    add(
                        e,
                        state="excluded"
                        if "requires_evaluation" in e.data
                        else "unknown",
                        reason="Evaluation applicability",
                    )
                    continue
                if code == "F3" and not e.due:
                    add(e, state="unknown", reason="Original slot missing")
                    continue
                base = e.due if code in ("F3", "R7") else e.at
                deadline = (
                    business(base, 5)
                    if code == "A4"
                    else base.astimezone(ZONE) + DAY * window
                )
                candidates = h.by[u][finish]
                if code == "B1":
                    candidates = sorted(
                        candidates + h.by[u]["signature"], key=lambda x: x.at
                    )

                def applicable(x):
                    if x.at < (base if code == "R7" else e.at):
                        return False
                    if code == "Q7":
                        return x.data.get("type") == "blueprint"
                    if code == "Q1":
                        return x.data.get("result") == "pass"
                    if code == "P4":
                        return any(
                            terms.ref
                            and terms.ref == x.data.get("offer_ref")
                            and e.at <= terms.at <= x.at
                            for terms in h.by[u]["paid_offer"]
                        )
                    if code == "F3" and x.data.get("chain"):
                        return x.data["chain"] == e.ref
                    return True

                out = next(filter(applicable, candidates), None)
                add(e, bool(out and out.at <= deadline), deadline=deadline, out=out)
        elif code in ASSESS:
            events = idx[ASSESS[code]]
            if code in ("A2", "A3"):
                events = [
                    e
                    for e in events
                    if e.data.get("source") == "audit"
                    or e.data.get("random_sample") is True
                ]
            if code in ("A6", "A7"):
                events = unique(
                    events,
                    lambda e: e.unit if code == "A6" else e.data.get("person", e.id),
                )
            for e in events:
                result = e.data.get("result")
                add(
                    e,
                    result == "pass" if result in ("pass", "fail") else None,
                    state="excluded"
                    if code in ("A6", "A7") and result == "unknown"
                    else None,
                )
        elif code in DUE:
            results = defaultdict(list)
            entries = idx[DUE[code]]
            if code in ("D4", "P7"):
                entries = unique(entries)
            for e in entries:
                if code == "P7" and (
                    e.unit not in h.wins or h.wins[e.unit].ref != e.data.get("parent")
                ):
                    continue
                target = {
                    "A5": "attempt",
                    "Q6": "review_result",
                    "Q9": "review_result",
                    "P7": "accepted_delivery",
                    "D4": "resolution",
                }.get(code, "fulfilled")
                out = next(
                    (
                        x
                        for x in h.by[e.unit][target]
                        if x.at >= e.at
                        and (
                            target == "attempt"
                            or (
                                x.data.get("parent") == e.data.get("parent")
                                if code == "P7"
                                else x.ref == e.ref
                            )
                        )
                    ),
                    None,
                )
                if code == "A8" and not out:
                    out = next(
                        (x for x in h.by[e.unit]["message"] if x.ref == e.ref), None
                    )
                deadline = business(e.due, 1) if code == "A8" else e.due
                success = bool(
                    out
                    and out.at <= deadline
                    and out.data.get("result", "pass") == "pass"
                )
                if code == "B3" and deadline <= at:
                    results[e.unit].append((e, success, out))
                else:
                    add(
                        e,
                        not success if code == "D4" else success,
                        out=out,
                        deadline=deadline,
                    )
            for group in results.values():
                add(
                    group[0][0],
                    all(x[1] for x in group),
                    reason=", ".join(x[0].ref for x in group),
                )
        elif code in ("R5", "R5S"):
            for e in h.obligations:
                due = staffed(e.at, cfg) if code == "R5S" else e.at + timedelta(hours=1)
                answer = h.answers.get(e.id)
                add(e, bool(answer and answer.at <= due), out=answer, deadline=due)
        elif code == "E2":
            for e in idx["gmail"]:
                add(e, True)
            latest = rows[-1] if rows else None
            amount = (latest["entry"]["data"]["rate"], 100) if latest else (None, None)
            if not latest:
                gaps.append("No personal Gmail report")
        elif code in ("E1", "E3", "E4", "E5", "E6", "R1"):
            accepted = {}
            used = set()
            for e in idx["linkedin_start" if code == "R1" else "message"]:
                d = e.data
                person = d.get("person")
                seq = d.get("sequence") or d.get("campaign")
                key = (e.unit, person, seq)
                events = h.by[e.unit]
                failures = events["bounce"] + events["rejected"]
                failure = next(
                    (x for x in failures if x.ref == e.ref and x.at >= e.at), None
                )
                if code == "E1":
                    pending = any(
                        x.ref == e.ref for x in events["deferred"]
                    ) and not any(x.ref == e.ref for x in events["accepted"])
                    add(e, True if failure else None if pending else False, out=failure)
                    continue
                if code in ("E4", "E6") and failure:
                    add(e, state="excluded", reason="Final delivery failure")
                    continue
                if (
                    code in ("E4", "E6")
                    and any(x.ref == e.ref for x in events["deferred"])
                    and not any(x.ref == e.ref for x in events["accepted"])
                ):
                    add(e, state="unknown", reason="Deferred without final status")
                    continue
                end = d.get("planned_end")
                if not end or not person:
                    add(
                        e,
                        state="unknown",
                        reason="Missing planned sequence end or person",
                    )
                    continue
                deadline = datetime.fromisoformat(end) + 14 * DAY
                if code in ("E4", "E6", "R1"):
                    distinct = (e.unit, person, seq if code == "R1" else "")
                    if distinct in accepted:
                        continue
                    accepted[distinct] = e
                target = {
                    "R1": "linkedin_reply",
                    "E3": "human_reply",
                    "E4": "interest",
                    "E5": "booked",
                    "E6": "optout",
                }[code]

                def eligible(x):
                    if x.at < e.at or x.data.get("automated"):
                        return False
                    if code == "E3":
                        return x.ref == e.ref and key not in used
                    if code == "E5":
                        return (
                            x == h.first(e.unit, "booked")
                            and x.data.get("channel") == "Email"
                            and e.unit not in used
                            and x.data.get("message") == e.ref
                        )
                    return x.data.get("person") == person and (
                        code == "R1" or x.data.get("channel") == "Email"
                    )

                out = next(filter(eligible, events[target]), None)
                if out:
                    used.add(e.unit if code == "E5" else key)
                add(e, bool(out and out.at <= deadline), out=out, deadline=deadline)
        elif code.startswith("C"):
            seen = set()
            bad_numbers = {
                x.data.get("destination") for x in idx["dial"] if x.data.get("bad")
            }
            for e in idx["dial"]:
                d = e.data
                if code == "C2":
                    num = d.get("destination")
                    if not num:
                        add(e, state="unknown", reason="Unknown number")
                    elif num not in seen:
                        seen.add(num)
                        add(
                            e,
                            num in bad_numbers
                            if d.get("bad") is not None or num in bad_numbers
                            else None,
                        )
                    continue
                if code in ("C4", "C5") and not d.get("target"):
                    add(
                        e,
                        state="excluded" if d.get("target") is False else "unknown",
                        reason="Target not confirmed",
                    )
                    continue
                flag = {
                    "C1": "technical",
                    "C3": "target",
                    "C4": "substantive",
                    "C5": "live_booking",
                    "C6": "live_booking",
                }[code]
                value = d.get(flag)
                if value and flag == "live_booking":
                    value = e.unit not in seen
                    seen.add(e.unit)
                add(e, value)
        elif code == "D5":
            for e in unique(
                sorted(
                    idx["first_paid"] + idx["closed"], key=lambda e: e.at, reverse=True
                )
            ):
                if any(x.at <= e.at for x in h.by[e.unit]["qualified"]):
                    add(
                        e,
                        e.data.get("outcome")
                        in ("no decision", "indefinite", "silence"),
                    )
        elif code == "D6":
            for e in unique(idx["qualified"]):
                if e.unit in h.wins or h.latest(e.unit, "closed"):
                    continue
                next_step = h.latest(e.unit, "next")
                add(
                    e,
                    bool(
                        next_step
                        and next_step.due > at
                        and next_step.data.get("owner")
                        and next_step.data.get("verified")
                    ),
                    out=next_step,
                )
        elif code == "P5":
            for e in unique(sorted(ledger.installments.values(), key=lambda e: e.due)):
                payment = ledger.settlement(e)
                add(
                    e,
                    bool(payment and payment.at <= e.due),
                    deadline=e.due,
                    out=payment,
                )
        elif code == "P6":
            for u in h.by:
                e = min(
                    (
                        h.by[u][k][0]
                        for k in ["attempt", "inbound", "referral"]
                        if h.by[u][k]
                    ),
                    key=lambda x: x.at,
                    default=None,
                )
                out = h.wins.get(u)
                if e and (not out or out.at >= e.at):
                    add(e, bool(out), out=out, state="open" if not out else None)
                elif out:
                    add(out, state="unknown", reason="Missing acquisition")
        elif code == "A1":
            monday = today - DAY * today.weekday()
            for e in unique(idx["attempt"]):
                if local(e.at) >= monday:
                    add(e, True)
            pace = cfg.get("pace")
            amount = (len(rows), pace * min(today.weekday() + 1, 5) if pace else None)
            if not pace:
                gaps.append("Set the weekly acquisition plan")
        elif code.startswith("V"):
            if any(self.filters.get(k) for k in DIMENSIONS + ["start", "end"]):
                gaps.append("Portfolio totals require unfiltered scope")
                amount = (None, None)
            else:
                amount = self.financial(code, add, gaps)
        result = summarize(rule, rows, gaps, window, amount, detail)
        result["lifetime"] = sum(
            bool(r["success"]) or r["status"] == "late"
            for r in rows
            if r["status"] not in ("excluded", "unknown")
        )
        if code == "P5":
            result["settled_due"] = result["top"] + result["counts"].get("late", 0)
        if detail:
            result["rows"] = rows
            times = sorted(
                r["days"] for r in rows if r["days"] is not None and r["days"] >= 0
            )
            if times:
                result["timing"] = dict(
                    median=median(times),
                    p75=times[int(0.75 * (len(times) - 1))],
                    p90=times[int(0.9 * (len(times) - 1))],
                    completed=len(times),
                )
        return result

    def financial(self, code, add, gaps):
        h = self.h
        cfg = h.config
        ledger = self.ledger
        entries = []
        values = (None, None)
        if code == "V1":
            entries = [
                e
                for e in h.index["decision"]
                if e is h.latest(e.unit, "decision")
                and e.unit not in h.builds
                and h.first(e.unit, "qualified")
                and e.data.get("type") in IMPLEMENTATION
                and e.data.get("verified")
                and not e.data.get("blocked")
                and not h.latest(e.unit, "closed")
                and h.at <= e.due
                and local(e.due).year == 2027
            ]
            probability = cfg.get("implementation_win")
            if probability is None or any(e.data.get("value") is None for e in entries):
                gaps.append("Supply implementation probability and supported values")
            else:
                values = (
                    sum(Decimal(str(e.data["value"])) for e in entries)
                    * Decimal(str(probability)),
                    max(0, Decimal(str(cfg.get("annual", 400000))) - ledger.annual),
                )
        if code == "V2":
            entries = ledger.builds
            values = (ledger.annual, cfg.get("target_due"))
        if code == "V3":
            entries = [x for x in h.builds.values() if local(x.at).year == 2027]
            values = (len(entries), cfg.get("client_goal"))
        if code == "V4":
            entries = ledger.due
            values = (ledger.paid, ledger.owed)
        if code in ("V5", "V6", "V7"):
            entries = (
                list(h.wins.values())
                if code != "V7"
                else list(unique(h.index["qualified"]))
            )
            if not h.covered("costs") or not cfg.get("cost_cohort_closed"):
                gaps.append("Reconcile costs and close the cohort")
            if code == "V6":
                values = (ledger.retained, cfg.get("profit_plan"))
            else:
                rate = (
                    cfg.get("scenarios", {}).get("base", {}).get("win")
                    if code == "V7"
                    else 1
                )
                values = (
                    ledger.cost,
                    Decimal(str(cfg.get("allowance", 0)))
                    * Decimal(str(rate or 0))
                    * len(entries),
                )
                if not entries and ledger.cost:
                    gaps.append("Spend incurred without outcomes")
        if code == "V8":
            start = shift_months(local(h.at), -12)
            opening = defaultdict(Decimal)
            retained = defaultdict(Decimal)
            for e in h.index["recurring"]:
                if local(e.at) <= start:
                    opening[e.unit] += e.amount * (
                        -1 if e.data.get("type") in ("downgrade", "cancel") else 1
                    )
                elif e.data.get("type") in ("downgrade", "cancel"):
                    retained[e.unit] += e.amount
            entries = list(
                unique(e for e in h.index["recurring"] if opening[e.unit] > 0)
            )
            values = (
                sum(max(0, opening[e.unit] - retained[e.unit]) for e in entries),
                sum(opening[e.unit] for e in entries),
            )
        for e in entries:
            add(e, True)
        if not values[1] or values[0] is None:
            gaps.append("Missing target, eligible denominator or assumptions")
        return values
