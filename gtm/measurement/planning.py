from collections import defaultdict
from decimal import Decimal
from math import ceil
from .events import local, START, END, DAY, IMPLEMENTATION
from .stats import probability, required


def working(start, end):
    return sum((start + DAY * i).weekday() < 5 for i in range((end - start).days))


def sprint(h):
    day = local(h.at)
    remaining = working(max(day, local(START)), local(END))
    elapsed = working(local(START), min(day + DAY, local(END)))
    attempts = [
        e for u in h.by if u and (e := h.first(u, "attempt")) and START <= e.at < END
    ]
    wins = [e for e in h.wins.values() if START <= e.at < END]
    return dict(
        day=elapsed,
        remaining=remaining,
        deadline="2027-05-21",
        attempted=len(attempts),
        actual_pace=len(attempts) / elapsed if elapsed else None,
        signatures=len(wins),
        first=wins[0].view() if wins else None,
        expired=h.at >= END,
    )


def forecast(h):
    s = sprint(h)
    config = h.config
    mode = config.get("mode", "auto")
    if mode == "auto":
        mode = "growth" if s["signatures"] else "first"
    active = []
    excluded = []
    for u in h.by:
        if not u or u in h.wins:
            continue
        stages = [
            "paid_offer",
            "qualified",
            "buyer_action",
            "held",
            "booked",
            "interest",
            "attempt",
        ]
        entry = next((e for k in stages if (e := h.latest(u, k))), None)
        if not entry:
            continue
        decision = h.latest(u, "decision")
        wait = h.latest(u, "wait")
        closed = h.latest(u, "closed")
        item = dict(
            progress=bool(h.latest(u, "buyer_action")),
            company=u,
            name=h.names.get(u, u),
            stage=entry.kind,
            age=(h.at - entry.at).days,
            offer=h.dim[u].get("offer"),
            channel=h.dim[u].get("channel"),
        )
        if closed and closed.at >= entry.at:
            item["reason"] = "Closed"
        elif (
            not decision
            or not decision.data.get("verified")
            or not h.at <= decision.due < END
        ):
            item["reason"] = "Missing, expired or unsupported decision inside sprint"
        elif wait and wait.due >= decision.due:
            item["reason"] = "Agreed wait overlaps decision"
        elif decision.data.get("blocked"):
            item["reason"] = "Unresolved blocker"
        if "reason" in item:
            excluded.append(item)
        else:
            active.append(
                {
                    **item,
                    "value": decision.data.get("value"),
                    "due": decision.due.isoformat(),
                }
            )
    forecasts = {}
    for name, sc in config.get("scenarios", {}).items():
        ps = []
        expected = 0
        for item in active:
            p = sc["win"] if item["stage"] in ("qualified", "paid_offer") else None
            for segment in sc.get("segments", []):
                if all(
                    item[k] == segment[k]
                    for k in ("offer", "stage", "channel", "progress")
                    if k in segment
                ):
                    p = (
                        segment["p"]
                        if item["age"] <= segment.get("max_age", 3650)
                        and s["remaining"] >= segment.get("min_days", 0)
                        else None
                    )
                    break
            p = sc.get("units", {}).get(item["company"], p)
            if p is not None:
                ps.append(p)
                if item["value"] is not None:
                    expected += p * item["value"]
        unknown = len(active) - len(ps)
        available = max(0, s["remaining"] - sc["cycle"])
        n = round(available * config.get("pace", s["actual_pace"] or 0))
        base = probability(ps)
        chance = 1 - (1 - base) * (1 - sc["p"]) ** n
        target = config.get("goal_probability", 0.9)
        need = required(base, sc["p"], target)
        fixes = []
        for fix in sc.get("changes", []):
            if (
                fix["delay"] + sc["cycle"] > s["remaining"]
                or fix.get("viable") is not True
            ):
                continue
            added = fix["p"] * fix["units"]
            fees = added * fix["fee"]
            fixes.append(
                {
                    **fix,
                    "clients": added,
                    "bookings": fees,
                    "contribution": fees - fix["cost"],
                    "lift": (1 - chance) * (1 - (1 - fix["p"]) ** fix["units"]),
                }
            )
        fixes.sort(
            key=lambda f: f["lift" if mode == "first" else "contribution"], reverse=True
        )
        forecasts[name] = dict(
            assumptions=sc,
            existing=len(ps),
            unknown=unknown,
            probability=chance,
            expected_clients=sum(ps) + n * sc["p"],
            pipeline=expected
            if all(i["value"] is not None for i in active) and not unknown
            else None,
            remaining_days=available,
            required=need,
            pace=ceil(need / available)
            if need and available
            else 0
            if need == 0
            else None,
            future=n,
            changes=fixes,
        )
    return dict(mode=mode, scenarios=forecasts, active=active, excluded=excluded, **s)


def total(rows):
    return sum((e.amount for e in rows), Decimal("0.00"))


class Ledger:
    def __init__(self, h):
        idx = h.index
        self.contracts = {e.ref: e for e in idx["signature"]}
        self.installments = {
            e.ref: e
            for e in idx["installment"]
            if e.data.get("parent") in self.contracts
        }
        self.receipts = {
            e.ref: e
            for e in idx["payment"]
            if e.data.get("parent") in self.installments
        }
        self.refunds = defaultdict(Decimal)
        self.cash = defaultdict(Decimal)
        self.credits = defaultdict(Decimal)
        self.net = {}
        reversed_fees = defaultdict(Decimal)
        for e in idx["refund"]:
            self.refunds[e.data["parent"]] += e.amount
        for key, e in self.receipts.items():
            self.cash[e.data["parent"]] += e.amount - self.refunds[key]
            reversed_fees[self.installments[e.data["parent"]].data["parent"]] += (
                self.refunds[key]
            )
        for e in idx["credit"]:
            self.credits[e.data["parent"]] += e.amount
        cancelled = {e.data["parent"] for e in idx["cancellation"]}
        for ref, e in self.contracts.items():
            self.net[ref] = (
                0
                if ref in cancelled
                else max(0, e.amount - self.credits[ref] - reversed_fees[ref])
            )
        self.due = [
            e
            for e in self.installments.values()
            if e.due <= h.at and e.data["parent"] not in cancelled
        ]
        self.paid = sum(min(e.amount, self.cash[e.ref]) for e in self.due)
        self.owed = total(self.due)
        self.cost = total(idx["cost"]) + sum(
            Decimal(str(e.data.get("hours", 0)))
            * Decimal(str(h.config.get("loaded_rate", 0)))
            for e in idx["cost"]
        )
        self.builds = [
            e
            for e in self.contracts.values()
            if e.data["type"] in IMPLEMENTATION and local(e.at).year == 2027
        ]
        self.annual = sum(self.net[e.ref] for e in self.builds)
        self.retained = (
            sum(self.cash.values()) - self.cost - total(idx["delivery_cost"])
        )

        def first(events):
            return next((e.view() for e in events), None)

        monthly = defaultdict(Decimal)
        for e in idx["recurring"]:
            monthly[e.unit] += e.amount * (
                -1 if e.data["type"] in ("cancel", "downgrade") else 1
            )
        self.summary = dict(
            recurring=sum(monthly.values())
            if monthly and min(monthly.values()) >= 0
            else None,
            expansion=sum(
                self.net[e.ref]
                for e in self.contracts.values()
                if e.data["type"] == "expansion"
            ),
            booked=sum(self.net.values()),
            annual=self.annual,
            target=h.config.get("annual", 400000),
            invoiced=total(idx["invoice"]),
            collected=sum(self.cash.values()),
            due=self.owed,
            outstanding=self.owed - self.paid,
            refunds=total(idx["refund"]),
            cancellations=len(cancelled),
            cost=self.cost,
            cash_cost=total(idx["cost"]),
            delivery_cost=total(idx["delivery_cost"]),
            contribution=self.retained if h.covered("costs") else None,
            first_payment=first(self.receipts.values()),
            first_delivery=first(
                e
                for e in idx["accepted_delivery"]
                if e.data.get("parent") in self.contracts
            ),
            first_50k=first(
                e
                for e in self.contracts.values()
                if e.data["type"] in IMPLEMENTATION and e.amount >= 50000
            ),
        )

    def settlement(self, installment):
        balance = Decimal(0)
        for payment in self.receipts.values():
            if payment.data["parent"] == installment.ref:
                balance += payment.amount - self.refunds[payment.ref]
                if balance >= installment.amount:
                    return payment
        return None
