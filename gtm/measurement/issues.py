from datetime import timedelta
from collections import defaultdict
from django.db import transaction
from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_aware
from rest_framework.exceptions import ValidationError
from .capture import locked
from .events import DAY, business, History, local
from .models import Issue, Change, Checkpoint
from .metrics import Report, unique
from .registry import RULES


def findings(report):
    h = report.h
    at = h.at
    items = {}

    def add(
        key,
        title,
        action,
        e=None,
        critical=False,
        due=None,
        actual="",
        threshold="",
        suspected="",
        **extra,
    ):
        severity = "critical" if critical else "warning"
        if key in items:
            items[key]["details"]["related"].append(e.view())
            if critical:
                items[key]["severity"] = "critical"
            return
        items[key] = dict(
            title=title,
            severity=severity,
            details=dict(
                company=h.names.get(e.unit, e.unit) if e else "",
                event=e.view() if e else None,
                related=[],
                action=action,
                due=(due or at).isoformat(),
                actual=actual or (e.evidence if e else ""),
                threshold=threshold,
                suspected=suspected,
                **extra,
            ),
        )

    for e in h.open.values():
        due = e.at + timedelta(hours=1)
        add(
            "response:" + e.id,
            "Reply overdue" if due < at else "Interested buyer waiting",
            "Answer the buyer and record the relevant human response against this request.",
            e,
            at > e.at + DAY or bool(e.data.get("unmatched")),
            due,
            f"{int((at - e.at).total_seconds() / 60)} minutes unanswered",
            "60 elapsed minutes",
        )
    for kind, title, action, target in [
        (
            "seller_promise",
            "Seller promise overdue",
            "Fulfill the promise or agree a revised date.",
            "fulfilled",
        ),
        (
            "buyer_promise",
            "Buyer commitment overdue",
            "Check seller dependencies and confirm the buyer’s next step.",
            "fulfilled",
        ),
        (
            "evidence_request",
            "Buyer evidence overdue",
            "Check which required item is missing.",
            "fulfilled",
        ),
        (
            "evaluation",
            "Evaluation deadline missed",
            "Review acceptance criteria with the buyer.",
            "review_result",
        ),
        (
            "review",
            "Approval overdue",
            "Identify the blocking reviewer.",
            "review_result",
        ),
        (
            "scheduled",
            "Missing execution evidence",
            "Reconcile the planned step with the provider before retrying.",
            "fulfilled",
        ),
        (
            "delivery_due",
            "Acceptance outstanding",
            "Review the agreed deliverables and acceptance conditions.",
            "accepted_delivery",
        ),
        ("wait", "Agreed wait ended", "Review the agreed follow-up.", "fulfilled"),
        (
            "next",
            "Next action overdue",
            "Confirm who controls the next action.",
            "fulfilled",
        ),
    ]:
        for e in h.index[kind]:
            if kind == "wait" and any(
                x.at > e.at
                for k in ("wait", "buyer_action", "inquiry", "signature", "closed")
                for x in h.by[e.unit][k]
            ):
                continue
            if e.due >= at or any(
                x.at >= e.at
                and (
                    x.ref == e.ref
                    if target != "accepted_delivery"
                    else x.data.get("parent") == e.data.get("parent")
                )
                and x.data.get("result", "pass") == "pass"
                for x in h.by[e.unit][target]
            ):
                continue
            if kind == "scheduled" and any(
                x.at >= e.at and x.ref == e.ref for x in h.by[e.unit]["message"]
            ):
                continue
            if e.ref.startswith("callback:") and any(
                x.at > e.at and x.data.get("person") == e.data.get("person")
                for x in h.by[e.unit]["dial"]
            ):
                continue
            route = e.data.get("mailbox") if kind == "scheduled" else None
            add(
                "route:" + route if route else kind + ":" + e.id,
                title,
                action,
                e,
                critical=kind in ("review", "evaluation")
                or kind == "seller_promise"
                and at > business(e.due, 2)
                or bool(e.data.get("blocking")),
                due=e.due,
            )
    for e in report.ledger.due:
        missing = e.amount - report.ledger.cash[e.ref]
        if missing > 0:
            add(
                "payment:" + e.id,
                "Unpaid installment",
                "Reconcile payments and confirm the collection plan.",
                e,
                at >= business(e.due, 5),
                e.due,
                f"USD {missing} outstanding",
            )
    for e in h.index["notice"]:
        slack = (local(e.due) - local(at)).days - e.data.get("remaining_days", 0)
        if slack < 14:
            add(
                "notice:" + e.id,
                "Renewal notice at risk",
                "Review cancellation evidence and reprice any overlap.",
                e,
                slack < 0,
                e.due,
                f"{slack} days of slack",
                "14 days",
            )
    for e in unique(h.index["qualified"]):
        unit = e.unit
        if unit in h.wins or h.latest(unit, "closed"):
            continue
        wait = h.latest(unit, "wait")
        if wait and wait.due >= at:
            continue
        next_step = h.latest(unit, "next")
        if (
            not next_step
            or not next_step.data.get("verified")
            or not next_step.data.get("owner")
        ):
            add(
                "next:" + unit,
                "Missing agreed next action",
                "Confirm a dated action with the buyer and assign an owner.",
                e,
                at > business(e.at, 2),
                e.at,
            )
        latest = max(
            (
                x
                for kind in [
                    "buyer_action",
                    "inquiry",
                    "held",
                    "human_reply",
                    "interest",
                    "qualified",
                ]
                for x in h.by[unit][kind]
            ),
            key=lambda x: x.at,
        )
        age = (at - latest.at).days
        if age >= 7:
            add(
                "silent:" + unit,
                "No recent buyer activity",
                "Check the last buyer commitment and record any agreed wait. Silence alone is not a loss reason.",
                latest,
                age >= 14,
                latest.at + 7 * DAY,
                f"{age} days",
                "7 days",
            )
        decisions = h.by[unit]["decision"]
        slips = sum(b.due > a.due for a, b in zip(decisions, decisions[1:]))
        if slips:
            add(
                "slip:" + unit,
                "Decision postponed",
                "Verify the new approval date before forecasting.",
                decisions[-1],
                slips >= 2,
                decisions[-1].due,
                f"{slips} postponements",
            )
    for e in h.index["refund"] + h.index["cancellation"]:
        if not any(x.ref == e.ref and x.at >= e.at for x in h.by[e.unit]["resolution"]):
            add(
                "reversal:" + e.id,
                "Commercial reversal",
                "Review the affected agreement, update exposure and record a resolution.",
                e,
                True,
                e.at,
            )
    for e in h.index["auth_failure"]:
        route = e.data.get("mailbox") or e.ref
        if not any(x.ref == route and x.at > e.at for x in h.index["recovered"]):
            add(
                "route:" + route,
                "Authentication failure",
                "Inspect authentication headers and sender configuration.",
                e,
                due=e.at,
            )
    for e in h.index["no_show"]:
        if not any(
            x.at >= e.at
            for k in ("next", "booked", "seller_promise", "closed")
            for x in h.by[e.unit][k]
        ):
            add(
                "noshow:" + e.unit,
                "Missed meeting without follow-up",
                "Confirm whether to rebook and schedule the next action.",
                e,
                at >= business(e.at, 1),
                e.at,
            )
    for e in h.index["booked"]:
        if (
            e.due
            and e.due + DAY < at
            and not any(
                x.at >= e.at
                for kind in ("held", "no_show", "closed")
                for x in h.by[e.unit][kind]
            )
        ):
            add(
                "slot:" + e.unit,
                "Missing meeting disposition",
                "Confirm attendance or the replacement slot.",
                e,
                due=e.due,
            )
    routes = defaultdict(list)
    for e in h.index["dial"]:
        routes[e.data.get("number") or "unknown"].append(e)
    for name, dials in routes.items():
        if dials[-1].data.get("technical") and not any(
            x.ref == name and x.at > dials[-1].at for x in h.index["recovered"]
        ):
            repeated = len(dials) >= 3 and all(
                x.data.get("technical")
                and x.data.get("error") == dials[-1].data.get("error")
                for x in dials[-3:]
            )
            add(
                "voice:" + name,
                "Calling route failure",
                "Check the destination leg, permissions and provider error before changing the script.",
                dials[-1],
                repeated,
                dials[-1].at,
            )
    for e in h.index["incident"]:
        if any(x.ref == e.ref and x.at > e.at for x in h.index["recovered"]):
            continue
        add(
            "route:" + e.ref,
            "Service failure · " + e.ref[:180],
            e.data.get(
                "action",
                "Inspect source records, repair the route and verify recovery.",
            ),
            e,
            True,
            e.at,
        )
    for key, e in h.coverage.items():
        if not h.covered(key):
            add(
                "feed:" + key,
                "Incomplete coverage · " + key[:180],
                "Reconcile missing source records before interpreting affected rates.",
                e,
                False,
                e.due,
            )
    for e in h.index["budget"]:
        if (
            e.data.get("limit")
            and e.data.get("used", 0) >= 0.8 * e.data["limit"]
            and not e.data.get("qualified")
        ):
            add(
                "budget:" + e.ref,
                "Acquisition budget at risk",
                "Review the source and qualified outcomes before investing more.",
                e,
                e.data["used"] >= e.data["limit"],
            )
    if h.config.get("pace"):
        remaining = (
            len({e.unit for e in h.index["ready"] if not h.first(e.unit, "attempt")})
            / h.config["pace"]
        )
        if remaining < 5 and h.covered("inventory"):
            add(
                "inventory",
                "Contactable inventory low",
                "Review missing contact routes and offer inventory.",
                critical=remaining < 2,
                actual=f"{remaining:.1f} working days",
                threshold="5 days",
            )
    if h.gaps:
        add(
            "history",
            "Historical evidence needs review",
            "Open Measurement health to reconcile each record.",
            actual=f"{len(h.gaps)} gaps",
        )
    for code, rule in RULES.items():
        if rule["review"] == "descriptive":
            continue
        result = report.metric(code)
        if result["zero_checkpoint"]:
            add(
                "zero:" + code,
                "No successes at fixed checkpoint",
                rule["diagnose"],
                metric=code,
                actual=f"Zero in the first {result['zero_checkpoint']} independent units. Review without declaring a cause.",
            )
        red = result["grade"] == "critical"
        if red or (code in ["E1", "E2"] and result["grade"] == "watch"):
            action = rule["diagnose"]
            if code == "Q2":
                low = [
                    e
                    for e in h.index["commercial"]
                    if e.data.get("offer") == "fit"
                    and e.data.get("spend", 36000) < 36000
                ]
                if low:
                    action = f"{len(low)} replacement assessments below $36,000. Check edition, licensed seats and original spend estimates."
            add(
                "metric:" + code,
                rule["metric"],
                action,
                critical=red and code in ("E1", "E2"),
                actual=f"{result['value']:.3g}% · {result['confidence']}",
                threshold=f"{rule['green_when']} {rule['green_boundary_pct']}%",
                metric=code,
                sample=result["sample"],
                window=result["window"],
                interval=result["interval"],
            )
    return items


@transaction.atomic
def sweep(at, force=False):
    locked()
    point, _ = Checkpoint.objects.get_or_create(name="worker")
    if (
        not force
        and not point.dirty
        and point.evaluated
        and timedelta(0) <= at - point.evaluated < timedelta(minutes=5)
    ):
        return
    h = History(at)
    found = findings(Report(h))
    current = {i.identity: i for i in Issue.objects.select_for_update()}
    for key, values in found.items():
        issue = current.get(key)
        action = ""
        if not issue:
            issue = Issue(identity=key, opened=at)
            action = "detected"
        elif issue.state == "resolved":
            if (
                issue.details.get("manual")
                and issue.details.get("event") == values["details"].get("event")
                and issue.severity == values["severity"]
            ):
                continue
            issue.state = "open"
            issue.opened = at
            action = "reopened"
        elif issue.severity != "critical" and values["severity"] == "critical":
            issue.state = "open"
            action = "escalated"
        elif issue.state == "snoozed" and issue.until <= at:
            issue.state = "open"
            action = "resumed"
        if issue.details and not values["details"]["event"]:
            values["details"]["due"] = issue.details["due"]
        issue.seen = at
        issue.details = values["details"]
        issue.title = values["title"]
        issue.severity = values["severity"]
        issue.save()
        if action:
            Change.objects.create(
                issue=issue,
                actor="worker",
                action=action,
                at=at,
                note=issue.details["actual"],
            )
    for key, issue in current.items():
        if key in found:
            continue
        if issue.details.pop("manual", False):
            issue.save(update_fields=["details"])
        if issue.state == "resolved":
            continue
        if key.startswith("route:"):
            if issue.details.get("healthy") and issue.seen == at:
                continue
            if not issue.details.get("healthy"):
                issue.seen = at
                issue.details["healthy"] = True
                issue.save(update_fields=["details", "seen"])
                continue
        issue.state = "resolved"
        issue.save(update_fields=["state"])
        Change.objects.create(issue=issue, actor="worker", action="recovered", at=at)
    point.evaluated = at
    point.dirty = False
    point.save()


@transaction.atomic
def change(pk, actor, data, at):
    issue = Issue.objects.select_for_update().get(pk=pk)
    key = data.get("key")
    if not key:
        raise ValidationError("Missing operation key")
    previous = Change.objects.filter(key=key).first()
    action = data.get("action")
    note = str(data.get("note", "")).strip()
    if previous:
        if (
            previous.issue_id != issue.pk
            or previous.action != action
            or previous.actor != actor
            or previous.note != note
        ):
            raise ValidationError("Conflicting operation")
        return
    if action == "assign" and note and len(note) <= 150:
        issue.owner = note
    elif action == "snooze" and note and issue.severity != "critical":
        until = parse_datetime(data.get("until", ""))
        if not until or not is_aware(until) or until <= at:
            raise ValidationError("Choose a future timestamp")
        issue.until = until
        issue.state = "snoozed"
    elif action == "resolve" and note and issue.severity != "critical":
        issue.details["manual"] = True
        issue.state = "resolved"
    elif action in ("acknowledge", "start", "reopen"):
        issue.state = {
            "acknowledge": "acknowledged",
            "start": "in progress",
            "reopen": "open",
        }[action]
    else:
        raise ValidationError(
            "Provide a reason. Critical conditions need verified recovery."
        )
    issue.save()
    Change.objects.create(
        key=key, issue=issue, actor=actor, at=at, action=action, note=note
    )
