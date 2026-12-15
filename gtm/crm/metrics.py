import re
from collections import Counter
from datetime import timedelta
from statistics import median

from .actions import local_day
from .campaigns import ACTIVE_PROSPECT_STATES
from .choices import NEXT_ACTIONS
from .models import Activity, Deal, Prospect
from .roles import role_option

VERSION = "crm-metrics-2"
CHANNELS = {"call": "Call", "phone": "Call", "email": "Email", "linkedin": "LinkedIn", "inbound": "Inbound"}
FALLBACK = ("decision_date", "proposal_date", "assessment_sold_date", "fit_completed_date", "qualified_date", "discovery_date")
MILESTONES = ("qualified_date", "fit_offered_date", "fit_accepted_date", "fit_completed_date", "assessment_offered_date",
              "assessment_sold_date", "proposal_date", "decision_date")
ROLE_PATTERNS = (
    ("Finance", r"\b(cfo|fcfo)\b|chief financial|financ|controller|treasurer"),
    ("Operations", r"\b(coo|fcoo)\b|chief operating|operations|operation|operating officer"),
    ("IT/Technology", r"\b(cio|cto|fcio|fcto|it)\b|chief information|chief technology|technology|information technology"),
    ("Procurement", r"procurement|purchasing|sourcing"),
    ("Executive/Owner", r"\b(ceo|fceo)\b|chief executive|founder|owner|president|managing director|managing partner"),
    ("Functional Owner", r"director|head of|vice president|\bvp\b|manager|chief"),
)


def role_group(value):
    role = value.strip().casefold()
    if not role or role == "unknown":
        return "Unknown"
    return next((label for label, pattern in ROLE_PATTERNS if re.search(pattern, role)), "Other")


def identity(record):
    if record.company_id:
        return ("company", record.company_id)
    name = record.company_name if isinstance(record, Prospect) else record.company_label
    if name.strip():
        return ("legacy name", name.strip().casefold())
    return None


def distinct(records):
    return len({key for record in records if (key := identity(record))})


def ratio(top, bottom):
    return top / bottom if bottom and top is not None else None


def row(label, **values):
    return {"label": label, **values}


def is_kind(event, kind):
    actual = event.kind.strip().casefold()
    expected = kind.casefold()
    return actual == expected or (expected == "reply" and actual == "reply received")


def total_money(records, field):
    values = [getattr(record, field) for record in records if getattr(record, field) is not None]
    return (sum(values) if values else None, len(values))


def last_milestone(deal):
    return next((getattr(deal, key) for key in FALLBACK if getattr(deal, key)), None)


def band(value, bounds, labels):
    if value is None:
        return "Unknown"
    return next((label for bound, label in zip(bounds, labels) if value < bound), labels[-1])


def metrics(at, filters):
    today = local_day(at)
    start, end = filters.get("start"), filters.get("end")
    campaign, test, role = (filters.get(key) for key in ("campaign", "experiment", "role"))
    selected_role = role_option(role) if role else ""
    role_key = role_option if selected_role else role_group
    role_filter = selected_role or role
    dimensions = {}
    if campaign:
        dimensions["campaign_ref__name"] = campaign
    if test:
        dimensions["experiment__code"] = test

    def matching(model):
        return [
            record for record in model.objects.filter(**dimensions).select_related(
                "campaign_ref", "company", *(("message_variant",) if model is Activity else ()),
            )
            if not role_filter or role_key(record.buyer_role) == role_filter
        ]

    prospects, all_events, deals = matching(Prospect), matching(Activity), matching(Deal)
    unknown_deal_attribution = bool(test and not deals)

    def in_range(day, low=None, high=None):
        low = max(filter(None, (low, start)), default=None)
        high = min(filter(None, (high, end)), default=None)
        return bool(day and (not low or day >= low) and (not high or day <= high))

    events = [e for e in all_events if in_range(e.date) or (not start and not end and e.date is None)]
    touches = [e for e in events if is_kind(e, "Outbound Touch")]
    replies = [e for e in events if is_kind(e, "Reply")]
    scope_deals = [d for d in deals if not (start or end) or any(in_range(getattr(d, key)) for key in (*MILESTONES, "discovery_date"))]
    def executions(low=None, high=None):
        all_time = all(value is None for value in (low, high, start, end))
        def dated_or_all(day):
            return all_time or in_range(day, low, high)
        selected_touches = [e for e in touches if e.company_label and dated_or_all(e.date)]
        return {
            "companies_added": distinct([p for p in prospects if dated_or_all(p.date_added)]),
            "touches": len(selected_touches), "companies_contacted": distinct(selected_touches),
            "replies": sum(bool(e.company_label) and dated_or_all(e.date) for e in replies),
            "qualified": None if unknown_deal_attribution else sum(in_range(d.qualified_date, low, high) for d in deals),
            "proposals": None if unknown_deal_attribution else sum(in_range(d.proposal_date, low, high) for d in deals),
            "wins": None if unknown_deal_attribution else sum(d.stage == "Closed Won" and dated_or_all(d.decision_date) for d in deals),
        }

    def deal_count(field, stage=None):
        return None if unknown_deal_attribution else sum((stage is None or d.stage == stage) and in_range(getattr(d, field)) for d in deals)

    sections = []

    def add(code, name, rows):
        sections.append({"code": code, "title": name, "rows": rows})

    add("current", "Current state", [
        row("Cash Collected", value=total_money(deals, "cash_collected")[0]),
        row("Contracted Revenue", value=total_money(deals, "contracted_revenue")[0]),
    ])
    scheduled = [p.next_action_date for p in prospects if p.status in ACTIVE_PROSPECT_STATES
                 and p.next_action in NEXT_ACTIONS and p.next_action != "No Action" and p.next_action_date]
    daily = {**executions(today, today), "due_today": scheduled.count(today),
             "overdue": sum(day < today for day in scheduled)}
    add("A", "Daily", [row(label.replace("_", " ").capitalize(), value=value) for label, value in daily.items()])
    windows = (("Today", today, today), ("Last 7 days", today - timedelta(days=6), today),
               ("Last 30 days", today - timedelta(days=29), today), ("All time", None, None))
    add("B", "Execution windows", [row(label, **executions(low, high)) for label, low, high in windows])
    funnel = [
        ("Companies contacted", distinct(touches)), ("Companies replied", distinct(replies)),
        ("Positive replies", distinct([e for e in replies if e.response.casefold() == "positive"])),
        ("Meetings booked", distinct([e for e in events if is_kind(e, "Meeting Booked")])),
        ("Meetings held", distinct([e for e in events if is_kind(e, "Meeting Held")])),
        ("Qualified", deal_count("qualified_date")), ("Fit Check accepted", deal_count("fit_accepted_date")),
        ("Fit Check completed", deal_count("fit_completed_date")), ("Assessment sold", deal_count("assessment_sold_date")),
        ("Proposal", deal_count("proposal_date")), ("Won", deal_count("decision_date", "Closed Won")),
    ]
    add("C", "Core funnel", [
        row(label, count=count, from_previous=ratio(count, funnel[i-1][1]) if i else None,
            from_contacted=ratio(count, funnel[0][1])) for i, (label, count) in enumerate(funnel)
    ])

    def event_groups(records, key, prefix):
        labels = sorted({key(e) or "Unknown" for e in records})
        return [
            row(f"{prefix}: {label}", count=len(group), companies=distinct(group), share=ratio(len(group), len(records)))
            for label in labels if (group := [e for e in records if (key(e) or "Unknown") == label])
        ]

    add("D", "Activity and response learning", event_groups(events, lambda e: e.kind, "Activity") +
        event_groups(replies, lambda e: e.response, "Response"))

    def performance(label, extract, prospect_extract=None, deal_extract=None):
        t = [e for e in touches if (extract(e) or "Unknown") == label]
        r = [e for e in replies if (extract(e) or "Unknown") == label]
        subset = [d for d in deals if deal_extract and deal_extract(d) and deal_extract(d) == label]
        available = bool(deal_extract and not unknown_deal_attribution and any(deal_extract(d) for d in deals) and label != "Unknown")
        population = distinct(t)
        return {
            "companies": distinct([p for p in prospects if (prospect_extract(p) or "Unknown") == label]) if prospect_extract else distinct(t + r),
            "contacted": population, "touches": len(t), "replies": len(r),
            "reply_rate": ratio(distinct(r), population),
            "qualified": sum(in_range(d.qualified_date) for d in subset) if available else None,
            "proposals": sum(in_range(d.proposal_date) for d in subset) if available else None,
            "wins": sum(d.stage == "Closed Won" and in_range(d.decision_date) for d in subset) if available else None,
        }

    for code, name, key, grouping in (("E", "Campaign", "campaign", True), ("F", "Message variant", "variant", False),
                                      ("G", "Channel", "channel", False), ("H", "Buyer role", "buyer_role", True)):
        def raw(obj):
            if key == "campaign":
                return obj.campaign_ref.name if obj.campaign_ref_id else ""
            if key == "variant" and isinstance(obj, Activity) and obj.message_variant_id:
                return obj.message_variant.name
            return getattr(obj, key)

        extractor = role_group if code == "H" else CHANNELS.get if code == "G" else None

        def label_of(obj):
            value = raw(obj)
            if code == "G":
                return extractor(value.strip().casefold())
            return extractor(value) if extractor else value

        labels = {label_of(e) or "Unknown" for e in touches + replies}
        if grouping:
            labels.update(label_of(p) or "Unknown" for p in prospects)
        downstream = label_of if code in ("E", "F", "H") else None
        if code == "G":
            labels = ("Call", "Email", "LinkedIn", "Inbound")
        elif code == "H":
            labels = [*(name for name, _ in ROLE_PATTERNS), "Other", "Unknown"]
        else:
            labels = sorted(labels)
        rows = [row(label, **performance(label, label_of, label_of if grouping else None, downstream)) for label in labels]
        if code == "G":
            rows = [{key: value for key, value in item.items() if key not in {"qualified", "proposals", "wins"}} for item in rows]
        add(code, name, rows)

    attributes = {
        "Software": lambda p: p.software or "Unknown",
        "Employee band": lambda p: band(p.employee_count, (50, 100, 250, 500), ("<50", "50–99", "100–249", "250–499", "500+")),
        "Spend band": lambda p: band(p.annual_spend, (50000, 75000, 150000, 300000),
                                    ("<$50k", "$50k–$74,999", "$75k–$149,999", "$150k–$299,999", "$300k+")),
        "Spend evidence": lambda p: p.spend_evidence or "Unknown",
        "Industry": lambda p: p.industry or "Unknown",
    }
    icp = []
    for name, classify in attributes.items():
        for label in sorted({classify(p) for p in prospects}):
            matching = [p for p in prospects if classify(p) == label]
            identities = {identity(p) for p in matching} - {None}
            icp.append(row(f"{name}: {label}", prospects=len(matching), companies=distinct(matching),
                           contacted=distinct([e for e in touches if identity(e) in identities]),
                           replies=sum(identity(e) in identities for e in replies)))
    add("I", "ICP and account learning", icp)

    losses = [d for d in scope_deals if d.stage == "Closed Lost" and in_range(d.decision_date)]
    wins = [d for d in scope_deals if d.stage == "Closed Won" and in_range(d.decision_date)]
    metrics_rows = [row(label.replace("_date", "").replace("_", " ").capitalize(), count=deal_count(label)) for label in MILESTONES[:-1]]
    metrics_rows.extend([row("Won", count=None if unknown_deal_attribution else len(wins)), row("Lost", count=None if unknown_deal_attribution else len(losses)),
                         row("Proposal to won", rate=ratio(None if unknown_deal_attribution else len(wins), deal_count("proposal_date")))])
    total, known = total_money(scope_deals, "avoidable_spend")
    metrics_rows.extend([
        row("Avoidable annual spend", value=total, recorded=known, missing=len(scope_deals) - known),
        row("Average avoidable annual spend", value=ratio(total, known)),
    ])
    paybacks = [d.proposed_value * 12 / d.avoidable_spend for d in scope_deals
                if d.proposed_value and d.proposed_value > 0 and d.avoidable_spend and d.avoidable_spend > 0]
    metrics_rows.append(row("Average gross payback months", value=ratio(sum(paybacks), len(paybacks))))
    dq = Counter(p.disqualification_reason or "Unknown" for p in prospects if p.status == "Disqualified")
    metrics_rows.extend(row("Disqualified: " + name, count=count, share=ratio(count, sum(dq.values()))) for name, count in sorted(dq.items()))
    add("J", "Qualification and economics", metrics_rows)

    def duration(label, pairs):
        measured = []
        for first_value, last_value in pairs:
            first, first_at = first_value if isinstance(first_value, tuple) else (first_value, None)
            last, last_at = last_value if isinstance(last_value, tuple) else (last_value, None)
            if not first or not last:
                continue
            if last > first or (last == first and first_at and last_at and first_at <= last_at):
                measured.append((last - first).days)
        return row(label, average_days=ratio(sum(measured), len(measured)), median_days=median(measured) if measured else None,
                   measured=len(measured))

    def first_days(records):
        result = {}
        for record in records:
            key = identity(record)
            if not key or not record.date:
                continue
            old = result.get(key)
            if old is None or record.date < old[0]:
                result[key] = (record.date, record.occurred_at)
            elif record.date == old[0]:
                result[key] = (record.date, min(old[1], record.occurred_at) if old[1] and record.occurred_at else None)
        return result

    first_touch, first_reply = first_days(touches), first_days(replies)
    added = {}
    for prospect in prospects:
        key = identity(prospect)
        if key and prospect.date_added and (key not in added or prospect.date_added < added[key]):
            added[key] = prospect.date_added
    velocities = [
        duration("Date added to first outreach", ((day, first_touch.get(key)) for key, day in added.items())),
        duration("First outreach to first reply", ((day, first_reply.get(key)) for key, day in first_touch.items())),
    ]
    for label, first, last in (
        ("Qualified to Fit Check completed", "qualified_date", "fit_completed_date"),
        ("Fit Check completed to assessment sold", "fit_completed_date", "assessment_sold_date"),
        ("Assessment sold to proposal", "assessment_sold_date", "proposal_date"),
        ("Proposal to decision", "proposal_date", "decision_date"), ("Qualified to decision", "qualified_date", "decision_date"),
    ):
        velocities.append(duration(label, ((getattr(d, first), getattr(d, last)) for d in scope_deals)))
    add("L", "Velocity", velocities)
    return {"version": VERSION, "as_of": today.isoformat(), "sections": sections}
