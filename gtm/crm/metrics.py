import re
from collections import Counter
from datetime import timedelta
from statistics import median

from .actions import NEXT_ACTIONS, local_day
from .campaigns import ACTIVE_PROSPECT_STATES, CLOSED_STAGES
from .models import Activity, Deal, ImportRow, Prospect
from .roles import role_option
from .schema import METRICS

VERSION = "crm-metrics-1"
ACTIVE = ACTIVE_PROSPECT_STATES
CLOSED = CLOSED_STAGES
MESSAGES = {
    "email sent", "opening message sent", "follow-up message sent", "inmail sent", "connection request sent - with note",
    "opening message", "follow-up message", "inmail", "connection request (with note)",
}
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


def comparator_rows():
    return [
        record.raw["cells"] for record in ImportRow.objects.filter(gid=METRICS).order_by("batch__created_at", "row_number")
        if record.status == "snapshot"
    ]


def metrics(at, filters):
    today = local_day(at)
    start, end = filters.get("start"), filters.get("end")
    campaign, test, role = (filters.get(key) for key in ("campaign", "experiment", "role"))
    selected_role = role_option(role) if role else ""
    role_key = role_option if selected_role else role_group
    role_filter = selected_role or role
    snapshots = comparator_rows()
    threshold = 14
    for snapshot in snapshots:
        if str(snapshot.get("Metric", "")).casefold() == "stale days":
            try:
                value = int(snapshot["Display Value"])
                if value >= 0:
                    threshold = value
            except (TypeError, ValueError):
                pass

    dimensions = {}
    if campaign:
        dimensions["campaign_ref__name"] = campaign
    if test:
        dimensions["experiment__code"] = test

    def matching(model):
        return [
            record for record in model.objects.filter(**dimensions).select_related("campaign_ref", "company")
            if not role_filter or role_key(record.buyer_role) == role_filter
        ]

    prospects, all_events, deals = matching(Prospect), matching(Activity), matching(Deal)
    unknown_deal_attribution = bool(test and not deals)
    opened = [d for d in deals if d.stage not in CLOSED]

    def in_range(day, low=None, high=None):
        low = max(filter(None, (low, start)), default=None)
        high = min(filter(None, (high, end)), default=None)
        return bool(day and (not low or day >= low) and (not high or day <= high))

    events = [e for e in all_events if in_range(e.date) or (not start and not end and e.date is None)]
    touches = [e for e in events if is_kind(e, "Outbound Touch")]
    replies = [e for e in events if is_kind(e, "Reply")]
    scope_deals = [d for d in deals if not (start or end) or any(in_range(getattr(d, key)) for key in (*MILESTONES, "discovery_date"))]
    active = [p for p in prospects if p.status in ACTIVE]
    missing = [p for p in active if not p.next_action_date or p.next_action not in NEXT_ACTIONS or p.next_action == "No Action"]
    due = [p for p in active if p not in missing and p.next_action_date <= today]
    overdue = [p for p in due if p.next_action_date < today]
    stale = [d for d in opened if (stamp := last_milestone(d)) and (today - stamp).days > threshold]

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

    def breakdown(group, labels, build):
        return [row(label, **build(label)) for label in sorted(set(labels))]

    sections = []
    def add(code, name, rows, grain, stamp, predicate, limits=()):
        comparator = [entry for entry in snapshots if str(entry.get("Section", "")).upper() == code]
        status = "source formula error" if any("#REF!" in str(item) for item in comparator) else (
            "fixture-checked, workbook comparison pending" if code in "ABCHM" else "preview calculation"
        )
        sections.append({
            "code": code, "title": name, "rows": rows, "grain": grain, "timestamp": stamp,
            "predicate": predicate, "dimensions": ["campaign", "experiment", "role"],
            "version": VERSION, "validation": status, "limits": list(limits), "comparators": comparator,
            "drilldown": "/crm/activity/" if code in "BDEFGHLP" else "/crm/main/",
        })

    a = executions(today, today)
    a.update({
        "messages_sent": sum(in_range(e.date, today, today) and e.detail.casefold() in MESSAGES for e in touches),
        "open_opportunities": None if unknown_deal_attribution else len(opened), "open_proposed_pipeline": total_money(opened, "proposed_value")[0],
        "contracted_revenue": total_money(scope_deals, "contracted_revenue")[0],
        "cash_collected": total_money(scope_deals, "cash_collected")[0],
        "due_today": len(due) - len(overdue), "overdue": len(overdue), "missing_schedule": len(missing), "due_now": len(due),
    })
    add("A", "Daily and current state", [row(label.replace("_", " ").capitalize(), value=value) for label, value in a.items()],
        "Event, company, prospect and opportunity", "Amsterdam event/day, milestones and current schedule", "Actual recorded events and active schedules")
    windows = (("Today", today, today), ("Last 7 days", today - timedelta(days=6), today),
               ("Last 30 days", today - timedelta(days=29), today), ("All time", None, None))
    add("B", "Execution windows", [row(label, **executions(low, high)) for label, low, high in windows],
        "Events and distinct companies, opportunity milestones", "Event day, Date Added or milestone", "Inclusive Amsterdam calendar windows")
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
    ], "Distinct company then scoped deal", "Event day or milestone", "Legacy mixed-grain ratios", ["Ratios are not cohort conversion."])

    def event_groups(records, key, prefix):
        labels = sorted({key(e) or "Unknown" for e in records})
        return [
            row(f"{prefix}: {label}", count=len(group), companies=distinct(group), share=ratio(len(group), len(records)))
            for label in labels if (group := [e for e in records if (key(e) or "Unknown") == label])
        ]

    add("D", "Activity and response learning", event_groups(events, lambda e: e.kind, "Activity") +
        event_groups(replies, lambda e: e.response, "Response"), "Activity event and distinct company", "Event day",
        "Preserves event and response labels")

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
        raw = lambda obj: (obj.campaign_ref.name if obj.campaign_ref_id else "") if key == "campaign" else getattr(obj, key)
        extract = role_group if code == "H" else None
        label_of = lambda obj: extract(raw(obj)) if extract else raw(obj)
        labels = {label_of(e) or "Unknown" for e in touches + replies}
        if grouping:
            labels.update(label_of(p) or "Unknown" for p in prospects)
        downstream = label_of if code in ("E", "F", "H") else None
        rows = breakdown(key, labels, lambda label: performance(label, label_of, label_of if grouping else None, downstream))
        limits = ["Missing downstream attribution remains unknown."]
        if code == "G":
            limits = ["Channel qualification attribution is unavailable."]
        if code == "H":
            role_labels = [*(name for name, _ in ROLE_PATTERNS), "Other", "Unknown"]
            identities_by_role = {
                name: {identity(p) for p in prospects if role_group(p.buyer_role) == name} - {None}
                for name in role_labels
            }
            rows = []
            for label in role_labels:
                values = performance(label, label_of, label_of, downstream)
                matches = [d for d in deals if identity(d) in identities_by_role[label]]
                values["legacy_qualified"] = None if unknown_deal_attribution else sum(in_range(d.qualified_date) for d in matches)
                values["legacy_wins"] = None if unknown_deal_attribution else sum(d.stage == "Closed Won" and (in_range(d.decision_date) or
                    not (start or end)) for d in matches)
                # With no deal attribution, the source's name-based membership remains separately visible.
                rows.append(row(label, **values))
            limits.append("Legacy downstream numbers use non-exclusive company membership. Explicit deal attribution is separate.")
        add(code, name, rows, "Distinct company and event, downstream deal", "Event-time dimension and milestone",
            "Replying companies ÷ contacted companies, with explicit opportunity dimension", limits)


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
    add("I", "ICP and account learning", icp, "Prospect and company", "Recorded prospect fields and event day", "Explicit source dimensions and Unknown")

    losses = [d for d in scope_deals if d.stage == "Closed Lost" and in_range(d.decision_date)]
    wins = [d for d in scope_deals if d.stage == "Closed Won" and in_range(d.decision_date)]
    metrics_rows = [row(label.replace("_date", "").replace("_", " ").capitalize(), count=deal_count(label)) for label in MILESTONES[:-1]]
    metrics_rows.extend([row("Won", count=None if unknown_deal_attribution else len(wins)), row("Lost", count=None if unknown_deal_attribution else len(losses)),
                         row("Proposal to won", rate=ratio(None if unknown_deal_attribution else len(wins), deal_count("proposal_date")))])
    for label, pool, field in (
        ("Open proposed pipeline", opened, "proposed_value"), ("Contracted revenue", scope_deals, "contracted_revenue"),
        ("Won revenue", wins, "contracted_revenue"), ("Cash collected", scope_deals, "cash_collected"),
        ("Current annual spend", scope_deals, "current_spend"), ("Avoidable annual spend", scope_deals, "avoidable_spend"),
    ):
        total, known = total_money(pool, field)
        metrics_rows.append(row(label, value=total, recorded=known, missing=len(pool)-known))
        if field in {"proposed_value", "avoidable_spend"}:
            metrics_rows.append(row(f"Average {label.lower()}", value=ratio(total, known)))
    paybacks = [d.proposed_value * 12 / d.avoidable_spend for d in scope_deals
                if d.proposed_value and d.proposed_value > 0 and d.avoidable_spend and d.avoidable_spend > 0]
    metrics_rows.append(row("Average gross payback months", value=ratio(sum(paybacks), len(paybacks))))
    dq = Counter(p.disqualification_reason or "Unknown" for p in prospects if p.status == "Disqualified")
    metrics_rows.extend(row("Disqualified: " + name, count=count, share=ratio(count, sum(dq.values()))) for name, count in sorted(dq.items()))
    add("J", "Qualification and economics", metrics_rows, "Opportunity and disqualified prospect", "Milestone or current operator values",
        "Gross payback is proposed value × 12 ÷ annual avoidable spend; positive inputs only")
    for_loss = []
    for name, field in (("Lost reason", "lost_reason"), ("Alternative", "alternative")):
        values = Counter(getattr(d, field) or "Unknown" for d in losses)
        for_loss.extend(row(f"{name}: {label}", count=count, share=ratio(count, len(losses))) for label, count in sorted(values.items()))
    add("K", "Loss and alternatives", for_loss, "Closed Lost opportunity", "Decision Date", "Loss reasons and alternatives preserve blanks as Unknown")

    def duration(label, pairs):
        measured, invalid, same_day = [], 0, 0
        for first_value, last_value in pairs:
            first, first_at = first_value if isinstance(first_value, tuple) else (first_value, None)
            last, last_at = last_value if isinstance(last_value, tuple) else (last_value, None)
            if not first or not last:
                continue
            if last < first or (first_at and last_at and last_at < first_at):
                invalid += 1
            elif last == first and not (first_at and last_at):
                same_day += 1
            else:
                measured.append((last - first).days)
        return row(label, average_days=ratio(sum(measured), len(measured)), median_days=median(measured) if measured else None,
                   measured=len(measured), invalid=invalid, same_day_unordered=same_day)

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
    add("L", "Velocity", velocities, "Distinct company and opportunity", "Paired Amsterdam calendar days",
        "Exclude reversed dates and same-day date-only pairs", ["Same-day date-only pairs cannot establish ordering."])

    attention = [row("Overdue", count=len(overdue)), row("Missing schedule", count=len(missing)), row("Stale opportunity", count=len(stale), threshold=threshold)]
    attention.extend(row("Overdue: " + p.company_name, due=p.next_action_date.isoformat(), id=str(p.pk)) for p in overdue)
    attention.extend(row("Missing schedule: " + p.company_name, id=str(p.pk)) for p in missing)
    attention.extend(row("Stale: " + d.company_label, since=last_milestone(d).isoformat(), id=str(d.pk)) for d in stale)
    add("M", "Attention needed", attention, "Prospect and open opportunity", "Amsterdam due date and last milestone",
        "Strict greater-than stale threshold, Decision → Proposal → Assessment Sold → Fit Check Completed → Qualified → Discovery")

    issues = []
    deal_ids = {d.company_id for d in deals if d.company_id}
    duplicate_labels = Counter(p.company_name.strip().casefold() for p in prospects)
    for p in prospects:
        checks = (
            (p.status in ACTIVE and not p.campaign_ref_id, "Active missing campaign"),
            (p.status in ACTIVE and not p.buyer_role, "Active missing role"),
            (p.status in ACTIVE and not p.next_action, "Active missing action"),
            (not p.status or not p.date_added, "Missing status or Date Added"),
            (p.status == "Disqualified" and not p.disqualification_reason, "Disqualified without reason"),
            (p.status == "Converted to Opportunity" and p.company_id not in deal_ids and not unknown_deal_attribution, "Converted without opportunity"),
            (bool(p.company_name) and duplicate_labels[p.company_name.strip().casefold()] > 1, "Repeated company reference"),
        )
        issues.extend(row(label, company=p.company_name, id=str(p.pk)) for applies, label in checks if applies)
    for d in deals:
        dates = [getattr(d, key) for key in ("discovery_date", *MILESTONES) if getattr(d, key)]
        checks = ((not d.company_id, "Orphan opportunity"), (d.stage == "Closed Lost" and not d.lost_reason, "Closed Lost missing reason"),
                  (d.proposal_date and not d.qualified_date, "Proposal without qualification"),
                  (dates != sorted(dates), "Impossible milestone order"))
        issues.extend(row(label, company=d.company_label, id=str(d.pk)) for applies, label in checks if applies)
    add("N", "Data quality", issues, "Source record", "Current record and milestones", "Read-only integrity audit")
    add("O", "Qualitative context", [row(d.company_label, problem=d.problem, pain=d.pain, risk=d.risk_notes, alternative=d.alternative,
                                         stage=d.stage, id=str(d.pk)) for d in scope_deals],
        "Opportunity", "Recorded operator context", "No inferred qualitative or financial values")
    add("P", "Attribution and coverage limits", [
        row("Activity lacks exact timestamps", count=sum(e.occurred_at is None for e in events)),
        row("Activity lacks campaign", count=sum(not e.campaign_ref_id for e in events)),
        row("Activity lacks linked identity", count=sum(not e.company_id or not e.contact_id for e in events)),
        row("Broken snapshot formulas", count=sum("#REF!" in str(value) for value in snapshots) if snapshots else None),
        row("Reliable email opens", count=None), row("Qualified or won attribution by channel", count=None),
    ], "Activity and source snapshot", "Event time coverage", "Measure observed coverage. No fallback zero for unavailable sources.",
        ["A frozen workbook export is needed for formula parity.", "Date-only history cannot establish same-day ordering."])
    return {"version": VERSION, "as_of": today.isoformat(), "sections": sections}
