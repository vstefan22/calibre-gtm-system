from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
import re
from django.conf import settings
from gtm.models import Company, Offer, OfferAssignment, RosterSlot, TouchEvent, WorkItem
from gtm.crm.models import Activity, Deal, Prospect
from gtm.dialer.models import Attempt
from gtm.saas.models import Candidate
from gtm.rescue.models import Decision
from .models import Fact
from .registry import GATES, IMPLEMENTATION

ZONE = ZoneInfo("Europe/Amsterdam")
UTC = timezone.utc
DAY = timedelta(days=1)
START = datetime(2027, 1, 3, tzinfo=ZONE)
END = datetime(2027, 5, 22, tzinfo=ZONE)


def local(at):
    return at.astimezone(ZONE).date()


def stamp(day, end=False):
    return datetime.combine(day, time.max if end else time.min, ZONE)


def business(at, n):
    day = local(at)
    while n:
        day += DAY
        n -= day.weekday() < 5
    return stamp(day, True)


def staffed(at, config, minutes=60):
    dt = at.astimezone(ZONE)
    if not 0 <= config.get("start_hour", 9) < config.get("end_hour", 17) <= 24:
        raise ValueError("Invalid staffed calendar")
    while minutes > 0:
        start = max(dt, stamp(dt.date()).replace(hour=config.get("start_hour", 9)))
        end = stamp(dt.date()) + timedelta(hours=config.get("end_hour", 17))
        if dt.weekday() < 5 and end > start:
            available = (end - start).total_seconds() / 60
            if minutes <= available:
                return start + timedelta(minutes=minutes)
            minutes -= available
        dt = stamp(dt.date() + DAY)
    return dt


@dataclass
class Event:
    kind: str
    unit: str
    at: datetime
    id: str
    data: dict = field(default_factory=dict)
    ref: str = ""
    due: datetime | None = None
    amount: Decimal = Decimal(0)
    evidence: str = ""

    def view(self):
        return dict(
            kind=self.kind,
            company=self.unit,
            at=self.at.isoformat(),
            id=self.id,
            reference=self.ref,
            due=self.due.isoformat() if self.due else None,
            amount=str(self.amount),
            evidence=self.evidence,
            data=self.data,
        )


def manual(at, known=None):
    q = Fact.objects.filter(occurred__lte=at, offer__in=["", *GATES])
    if known:
        q = q.filter(created_at__lte=known).exclude(replacement__created_at__lte=known)
    else:
        q = q.filter(replacement=None)
    for f in q.order_by("occurred", "created_at"):
        amount = (
            (f.amount or Decimal(0)) * Decimal(str(f.data.get("usd_rate", 1)))
        ).quantize(Decimal("0.01"))
        yield Event(
            f.kind,
            str(
                f.company_id
                or (f.data.get("unit") if f.source == "audit" else "")
                or ""
            ),
            f.occurred,
            str(f.pk),
            {
                **f.data,
                "source": f.source,
                "offer": f.offer,
                "deal": str(f.deal_id or ""),
                "external": f.external,
                "revision": f.revision,
            },
            f.reference,
            f.due,
            amount,
            f.evidence,
        )


def operational(at, gaps):
    from gtm.models import Screening

    for screen in Screening.objects.select_related("evidence").filter(
        evidence__observed_at__lte=at, reason__in=["import", "drupal"]
    ):
        for offer, observation in screen.current_results.items():
            if not isinstance(observation, dict):
                continue
            yield Event(
                "screened",
                str(screen.company_id),
                screen.evidence.observed_at,
                f"{screen.pk}:{offer}",
                dict(
                    offer=offer,
                    result=observation.get("status"),
                    rule=screen.version,
                    source=screen.reason,
                ),
                evidence=str(screen.evidence_id),
            )
    for c in Candidate.objects.filter(created_at__lte=at, offer__in=Offer.values):
        uid = str(c.company_id or "candidate:" + str(c.pk))
        e = Event(
            "identified",
            uid,
            c.created_at,
            str(c.pk),
            {"offer": c.offer, "name": c.name, "result": c.status},
            evidence=c.reason,
        )
        yield e
        yield replace(e, kind="screened")
        if c.status == "qualified":
            yield replace(e, kind="approved")
    for result in Decision.objects.select_related("candidate").filter(
        checked_on__lte=local(at)
    ):
        candidate = result.candidate
        event = Event(
            "screened",
            str(candidate.company_id or "rescue:" + str(candidate.pk)),
            stamp(result.checked_on),
            str(result.pk),
            dict(
                offer="rescue",
                name=candidate.name,
                result=result.status,
                source="rescue",
            ),
        )
        yield replace(event, kind="identified")
        yield event
        if result.status == "qualified":
            yield replace(event, kind="approved")
    from gtm.models import Enrollment

    from gtm.contacts.models import Event as BuyerEvent
    for change in BuyerEvent.objects.filter(kind="ready",at__lte=at).select_related("job__assignment"):
        yield Event("ready",str(change.job.assignment.company_id),change.at,str(change.pk),change.data)
        yield Event("contactable",str(change.job.assignment.company_id),change.at,str(change.pk),change.data)
    for enrollment in Enrollment.objects.filter(created_at__lte=at, assignment__offer__in=Offer.values).select_related(
        "assignment"
    ):
        event = Event(
            "enrolled",
            str(enrollment.company_id),
            enrollment.created_at,
            str(enrollment.pk),
            dict(
                offer=enrollment.assignment.offer,
                state=enrollment.state,
                round=enrollment.round,
            ),
        )
        yield event
        if enrollment.round > 1:
            yield replace(event, kind="reactivation")
        if enrollment.state in ("scheduled", "active"):
            yield replace(event, kind="ready")
    for a in OfferAssignment.objects.filter(created_at__lte=at, offer__in=Offer.values):
        yield Event(
            "approved", str(a.company_id), a.created_at, str(a.pk), {"offer": a.offer}
        )
    for slot in RosterSlot.objects.filter(verified_at__lte=at,recommendation__isnull=True).select_related(
        "contact"
    ):
        if slot.contact.email or slot.contact.phone:
            yield Event(
                "contactable",
                str(slot.company_id),
                slot.verified_at,
                str(slot.pk),
                {"role": slot.role},
            )
    for p in Prospect.objects.select_related("campaign_ref").filter(
        company_id__isnull=False
    ):
        if p.date_added and p.date_added <= local(at):
            yield Event(
                "identified",
                str(p.company_id),
                stamp(p.date_added),
                str(p.pk),
                dict(
                    offer=p.campaign_ref.built_in_offer if p.campaign_ref else "",
                    industry=p.industry,
                    size=p.employee_count,
                    technology=p.software,
                    spend=str(p.annual_spend or ""),
                    country=p.country,
                ),
            )
    for deal in Deal.objects.filter(stage="Closed Lost", decision_date__lte=local(at)):
        if deal.company_id:
            yield Event(
                "loss",
                str(deal.company_id),
                stamp(deal.decision_date),
                str(deal.pk),
                dict(reason=deal.lost_reason or "Unknown"),
                evidence=deal.lost_reason,
            )
    dial_touches = set()
    attempts = (
        Attempt.objects.filter(
            scope=settings.DIALER_SCOPE,
            mode=settings.DIALER_MODE,
            authorized_at__lte=at,
        )
        .select_related("work__message__enrollment__slot")
        .prefetch_related("legs")
    )
    for a in attempts:
        child = [leg for leg in a.legs.all() if leg.kind == "child"]
        if not child and not a.touch_id:
            if a.issue:
                gaps.append("Call route " + str(a.pk) + " · " + a.issue)
            continue
        dial_touches.add(a.touch_id)
        receipt = a.outcome_receipt
        data = dict(
            receipt,
            channel="Phone",
            number=a.caller_id,
            destination=a.destination,
            person=str(a.work.message.enrollment.slot.contact_id),
            live_booking=receipt.get("value") == "crm_meeting",
            bad=receipt.get("value") == "crm_wrong_number",
            technical=any(leg.status == "failed" for leg in child),
            complete=bool(receipt),
        )
        if receipt:
            data["target"] = bool(receipt.get("target") or data["live_booking"])
            data["substantive"] = bool(receipt.get("continued"))
        if receipt.get("value") == "crm_callback" and a.work.follow_up_at:
            yield Event(
                "seller_promise",
                str(a.work.message.enrollment.company_id),
                a.authorized_at,
                "callback:" + str(a.pk),
                data,
                "callback:" + str(a.pk),
                a.work.follow_up_at,
                evidence="Complete agreed callback",
            )
        yield Event(
            "dial",
            str(a.work.message.enrollment.company_id),
            a.authorized_at,
            str(a.pk),
            data,
        )
    linked = set()
    # A CRM amendment is a note. It never retracts the original touch.
    activities = Activity.objects.filter(amendment_of=None)
    for a in activities.select_related(
        "campaign_ref", "experiment", "touch", "prospect"
    ):
        if not a.company_id or not (a.occurred_at or a.date):
            gaps.append("Unlinked or undated activity " + str(a.pk))
            continue
        when = a.occurred_at or stamp(a.date)
        if when > at:
            continue
        if a.touch_id:
            linked.add(a.touch_id)
            if a.touch_id in dial_touches:
                continue
        d = dict(
            channel=a.channel,
            person=str(a.contact_id or a.prospect_id or ""),
            role=a.buyer_role,
            variant=a.variant,
            campaign=a.campaign_ref.name if a.campaign_ref else "",
            offer=a.campaign_ref.built_in_offer if a.campaign_ref else "",
            experiment=a.experiment.code if a.experiment else "",
            arm=a.test_group,
            sequence=a.round_ref,
            local_hour=a.time_bucket,
            source=a.source,
            precision="time" if a.occurred_at else "day",
            response=a.response,
        )
        e = Event(
            "",
            str(a.company_id),
            when,
            str(a.pk),
            d,
            ref=str(
                a.touch.message.provider_id
                if a.touch_id and a.touch.message_id
                else a.pk
            ),
            evidence=a.detail,
        )
        kind = a.kind.casefold()
        if kind == "outbound touch":
            if a.channel in ("Phone", "Call"):
                d.update(
                    bad=a.response == "Wrong number",
                    live_booking=a.response == "Meeting booked",
                    complete=bool(a.response),
                )
                if d["live_booking"]:
                    d["target"] = True
                if a.prospect:
                    d["destination"] = a.prospect.phone
                yield replace(e, kind="dial")
            elif a.channel == "Email":
                yield replace(e, kind="message")
            else:
                yield replace(
                    e,
                    kind="linkedin_start"
                    if a.detail.startswith("Connection Request")
                    else "attempt",
                )
        elif kind in ("reply received", "reply"):
            if a.touch_id and a.touch.kind == "ambiguous_reply":
                gaps.append("Classify ambiguous reply " + str(a.pk))
                continue
            yield replace(
                e,
                kind="linkedin_reply"
                if a.channel == "LinkedIn"
                else "human_reply"
                if a.channel == "Email"
                else "reply",
            )
            if a.response.casefold() in (
                "positive",
                "interested in evaluating",
                "meeting requested",
            ):
                yield replace(e, kind="inquiry", ref=d["person"] or e.id)
        elif kind == "meeting booked":
            match = re.match(r"Meeting on (\d{4}-\d\d-\d\d)", a.notes)
            yield replace(
                e,
                kind="booked",
                due=stamp(datetime.fromisoformat(match[1]).date(), True)
                if match
                else None,
            )
        elif kind in ("meeting held", "meeting no-show", "opt out"):
            yield replace(
                e,
                kind={
                    "meeting held": "held",
                    "meeting no-show": "no_show",
                    "opt out": "optout",
                }[kind],
            )
        elif kind == "opportunity milestone" and a.detail in (
            "proposal_sent",
            "assessment_offered",
        ):
            yield replace(
                e,
                kind="implementation_offer"
                if a.detail == "proposal_sent"
                else "blueprint_offer",
            )
    for t in TouchEvent.objects.filter(occurred_at__lte=at).select_related("message"):
        if t.pk in linked or t.pk in dial_touches:
            continue
        k = {
            "sent": "message",
            "hard_bounce": "bounce",
            "reply": "human_reply",
            "opt_out": "optout",
            "actual_call": "dial",
            "actual_linkedin": "attempt",
        }.get(t.kind)
        if k:
            if (
                k == "human_reply"
                and t.details.get("response", "").casefold() == "positive"
            ):
                yield Event(
                    "inquiry",
                    str(t.company_id),
                    t.occurred_at,
                    str(t.pk),
                    dict(channel="Email", person=str(t.contact_id), unmatched=True),
                    str(t.contact_id),
                )
            yield Event(
                k,
                str(t.company_id),
                t.occurred_at,
                str(t.pk),
                dict(
                    channel={"actual_call": "Phone", "actual_linkedin": "LinkedIn"}.get(
                        t.kind, "Email"
                    ),
                    person=str(t.contact_id),
                    sequence=str(t.message.enrollment_id if t.message else ""),
                    source="Apollo",
                ),
                t.message.provider_id if t.message else str(t.pk),
            )
    for w in (
        WorkItem.objects.select_related("message__enrollment")
        .exclude(state__in=["held", "removed"])
        .filter(due_at__lte=at)
    ):
        e = Event(
            "scheduled",
            str(w.message.enrollment.company_id),
            w.due_at,
            str(w.pk),
            {"channel": w.channel},
            str(w.pk),
            w.due_at,
        )
        yield e
        if w.state == "done" and w.completed_at and w.completed_at <= at:
            yield replace(e, kind="fulfilled", at=w.completed_at)


class History:
    def __init__(self, at, events=None, known=None):
        self.at = at.astimezone(UTC)
        self.gaps = []
        self.names = {}
        self.deals = {}
        if events is None:
            self.names = {
                str(k): v for k, v in Company.objects.values_list("pk", "name")
            }
            self.deals = {str(d.pk): d for d in Deal.objects.all()}
            events = list(manual(at, known)) + list(operational(at, self.gaps))
        self.events = sorted(
            [e for e in events if e.at <= at], key=lambda e: e.at.astimezone(UTC)
        )
        for e in self.events:
            e.at = e.at.astimezone(UTC)
            if e.due:
                e.due = e.due.astimezone(UTC)
        self.config = {}
        self.by = defaultdict(lambda: defaultdict(list))
        self.index = defaultdict(list)
        self.dim = defaultdict(dict)
        self.coverage = {}
        self.obligations = []
        self.open = {}
        self.answers = {}
        self.wins = {}
        self.builds = {}
        self.removed = {
            e.data.get("parent") for e in self.events if e.kind == "signature_void"
        }
        seen = set()
        for e in self.events:
            d, u, k = e.data, e.unit, e.kind
            if k == "settings":
                self.config.update(
                    {
                        key: value
                        for key, value in d.items()
                        if key
                        not in ("external", "revision", "deal", "offer", "source")
                    }
                )
            if k == "coverage":
                self.coverage[e.ref] = e
            if k == "signature" and e.ref in self.removed:
                continue
            if (
                k
                in (
                    "message",
                    "dial",
                    "human_reply",
                    "booked",
                    "scheduled",
                    "buyer_promise",
                    "seller_promise",
                    "evidence_request",
                )
                and e.ref
            ):
                identity = (u, k, e.ref)
                if identity in seen:
                    continue
                seen.add(identity)
            self.add(e)
            if u and k not in ("screened", "audit_approval", "audit_rejection"):
                if d.get("name"):
                    self.names.setdefault(u, d["name"])
                for key, v in d.items():
                    if v and key in (
                        "offer",
                        "campaign",
                        "experiment",
                        "country",
                        "technology",
                        "industry",
                        "spend",
                        "size",
                        "role",
                        "channel",
                        "variant",
                    ):
                        self.dim[u].setdefault(key, v)
            if k in ("message", "dial", "linkedin_start"):
                self.add(replace(e, kind="attempt"))
            if k in ("inquiry", "inbound") and not d.get("automated"):
                self.add(replace(e, kind="interest"))
                if d.get("precision") == "day":
                    self.gaps.append("Missing inquiry time " + e.id)
                elif not d.get("automated"):
                    key = (u, e.ref or e.id)
                    if key not in self.open:
                        self.open[key] = e
                        self.obligations.append(e)
            if k == "response" and d.get("human") and not d.get("automated"):
                start = self.open.pop((u, e.ref), None)
                if start:
                    self.answers[start.id] = e
            if k == "assessment":
                result = d["gates"].get("Economic case", "unknown")
                if d.get("offer") == "fit":
                    if "spend" not in d or "recurring" not in d:
                        result = "unknown"
                    elif d["spend"] < 36000 or d["recurring"] > 0.5 * d["spend"]:
                        result = "fail"
                self.add(replace(e, kind="commercial", data={**d, "result": result}))
                self.add(
                    replace(
                        e,
                        kind="technical",
                        data={
                            **d,
                            "result": d["gates"].get("Delivery path", "unknown"),
                        },
                    )
                )
                if d["gates"].get("Decision trigger") == "pass" and result != "unknown":
                    self.add(replace(e, kind="proof", data={**d, "result": "pass"}))
                if d["assessment"]["passed"]:
                    self.add(replace(e, kind="qualified"))
            if k == "signature":
                if d["type"] != "expansion":
                    if u not in self.wins:
                        self.wins[u] = e
                        self.add(replace(e, kind="first_paid"))
                    if d["type"] in IMPLEMENTATION and u not in self.builds:
                        self.builds[u] = e
                        self.add(replace(e, kind="first_build"))
            if k == "paid_offer" and d.get("type") == "blueprint":
                self.add(replace(e, kind="blueprint_offer"))
            if k == "paid_offer" and d.get("type") in IMPLEMENTATION:
                self.add(replace(e, kind="implementation_offer"))
            if k in ("implementation_offer", "blueprint_offer"):
                self.add(replace(e, kind="paid_offer"))
        for deal in self.deals.values():
            if deal.qualified_date and not self.by[str(deal.company_id)]["qualified"]:
                self.gaps.append(
                    "Historical qualification needs evidence · " + deal.company_label
                )
            if deal.stage == "Closed Won" and str(deal.company_id) not in self.wins:
                self.gaps.append("Verify signed agreement · " + deal.company_label)

    def add(self, e):
        self.by[e.unit][e.kind].append(e)
        self.index[e.kind].append(e)

    def first(self, u, k):
        return next(iter(self.by[u][k]), None)

    def latest(self, u, k):
        return self.by[u][k][-1] if self.by[u][k] else None

    def covered(self, feed):
        e = self.coverage.get(feed)
        return bool(e and e.data.get("complete") and e.due and e.due >= self.at)
