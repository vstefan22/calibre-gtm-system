"""Synthetic worker. No network transport or outbound dispatch is available here."""

import re
from datetime import timedelta, datetime
from uuid import uuid4
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q, Sum, F
from django.utils import timezone
from gtm.crm.models import Prospect
from gtm.eligibility import (
    campaign_evidence_reason,
    hold_reason,
    suppressed,
    ACTIVE_ENROLLMENTS,
    OPEN_ENROLLMENTS,
)
from gtm.intake import digest, latest_screen
from gtm.models import Contact, Company, RosterSlot, Enrollment, Suppression
from .models import (
    Buyer,
    Discovery,
    Event,
    Identity,
    Operation,
    Settings,
    SimulatedPerson,
    Strategy,
)
from . import rules


def record(job, kind, at, **data):
    return Event.objects.create(job=job, kind=kind, at=at, data=data)


def safe_url(url):
    try:
        parts = urlsplit(url)
        return (
            parts.scheme == "https"
            and (parts.hostname or "").endswith(".example")
            and not parts.username
            and len(url) <= 200
        )
    except ValueError:
        return False


PURCHASING_CONFLICT = "Resolve centralized purchasing entity before activation"


def purchasing_job(company, screen, offer, at):
    """Reference the buying entity's own qualified inventory. Never copy its roster."""
    facts = screen.evidence.facts
    domain = facts.get("buying_domain")
    if (
        facts.get("purchasing") != "centralized"
        or not isinstance(domain, str)
        or not domain.endswith(".example")
    ):
        return None
    matches = list(
        Company.objects.filter(
            Q(domain__iexact=domain) | Q(aliases__key__iexact=domain)
        ).distinct()[:2]
    )
    if len(matches) != 1 or matches[0].pk == company.pk:
        return None
    parent = matches[0]
    assignment = getattr(parent, "assignment", None)
    if (
        not assignment
        or assignment.offer != offer
        or block(parent, latest_screen(parent), offer, at)
    ):
        return None
    if Enrollment.objects.filter(
        company__in=[parent, company], state__in=OPEN_ENROLLMENTS
    ).exists():
        return None
    return Discovery.objects.get_or_create(assignment=assignment)[0]


def block(company, screen, offer, at):
    if offer not in rules.BASE or not company.domain.endswith(".example"):
        return "Reserved preview companies only"
    reason = campaign_evidence_reason(screen, offer, at) or hold_reason(company, at)
    if reason:
        return reason
    keys = [
        company.identity_key,
        company.domain,
        *company.aliases.values_list("key", flat=True),
    ]
    if Suppression.objects.filter(
        scope="company", key__in=keys, channel="all"
    ).exists():
        return "Company suppressed"
    if screen.evidence.facts.get("buying_domain", company.domain) != company.domain:
        return PURCHASING_CONFLICT
    return ""


def allowed(company, contact, channel):
    aliases = Identity.objects.filter(contact=contact).values("value")
    return (
        not suppressed(company, contact, channel)
        and not Suppression.objects.filter(
            Q(scope="person", key__in=aliases)
            | Q(scope="address", key__in=aliases)
            | Q(scope="company", key__in=company.aliases.values("key")),
            channel__in=["all", channel],
        ).exists()
    )


def usage(at, kind):
    qs = (
        Operation.objects.filter(kind="phone")
        if kind == "phone"
        else Operation.objects.exclude(kind="phone")
    )
    day = timezone.localdate(at)
    return {
        period: qs.filter(at__date__gte=start).aggregate(
            total=Sum(F("consumed") + F("reserved"))
        )["total"]
        or 0
        for period, start in [("daily", day), ("monthly", day.replace(day=1))]
    }


def lookup(buyer, kind, at, settings):
    p = buyer.person
    key = digest(["simulation", p.person, kind])
    op = Operation.objects.filter(key=key).first()
    if op and op.state == "uncertain":
        # Only a specific provider reconciliation can release an uncertain reservation.
        if p.response not in ("confirmed", "not_charged"):
            return "uncertain"
        if p.response == "not_charged":
            op.state = "missing"
            op.reserved = 0
            op.save()
            return "missing"
    if op and op.state not in ("pending", "uncertain"):
        return op.state
    if op and p.response == "pending":
        return "pending"
    if not op:
        price = 9 if kind == "phone" else 1
        bucket = "phone" if kind == "phone" else "email"
        if any(
            total + price > getattr(settings, bucket + "_" + period)
            for period, total in usage(at, bucket).items()
        ):
            return "budget"
        op = Operation.objects.create(
            key=key,
            kind=kind,
            buyer=buyer,
            at=at,
            state="reserved",
            reserved=price,
            receipt={"request_id_str": str(uuid4())},
        )
    if p.response == "uncertain" or (p.response == "pending" and kind == "phone"):
        op.state = p.response
    else:
        op.state = "missing" if p.response == "missing" else "complete"
        op.consumed = (
            (9 if kind == "phone" and p.phone else 1) if op.state == "complete" else 0
        )
        op.reserved = 0
    op.save()
    return op.state


def resolve(person):
    keys = {"person": person.person}
    if person.saved_id:
        if not person.saved_id.startswith("sim-"):
            return None
        keys["saved"] = person.saved_id
    if person.profile and safe_url(person.profile):
        keys["profile"] = person.profile
    aliases = Q()
    for k, v in keys.items():
        aliases |= Q(kind=k, value=v)
    ids = set(
        Identity.objects.filter(aliases, tenant="simulation").values_list(
            "contact_id", flat=True
        )
    )
    if person.saved_id:
        ids.update(
            Contact.objects.filter(apollo_id=person.saved_id).values_list(
                "pk", flat=True
            )
        )
    if len(ids) > 1:
        return None
    if (
        person.email_status == "verified"
        and person.email.lower().endswith("@" + person.domain)
        and person.saved_id
    ):
        ids.update(
            Contact.objects.filter(
                email__iexact=person.email, rosterslot__company__domain=person.domain
            ).values_list("pk", flat=True)
        )
        if len(ids) > 1:
            return None
    if ids:
        contact = Contact.objects.select_for_update().get(pk=ids.pop())
        if contact.name.casefold() != person.name.casefold():
            return None
    else:
        contact, _ = Contact.objects.get_or_create(
            person_key="sim:" + digest(person.person),
            defaults=dict(
                name=person.name,
                apollo_id=person.saved_id or None,
                timezone=person.zone,
                linkedin=keys.get("profile", ""),
            ),
        )
    for k, v in keys.items():
        Identity.objects.get_or_create(
            kind=k, value=v, tenant="simulation", defaults={"contact": contact}
        )
    return contact


def verified(person, manual, at):
    evidence = manual or person.evidence
    observed = datetime.fromisoformat(manual["at"]) if manual else person.observed
    if (
        person.evidence.get("contradicted")
        or not observed
        or not at - timedelta(days=30) <= observed <= at
    ):
        return None
    if (
        not safe_url(evidence.get("source", ""))
        or not evidence.get("excerpt")
        or evidence.get("employer") != person.domain
        or evidence.get("title") != person.title
        or evidence.get("name") != person.name
    ):
        return None
    if evidence.get("confidence") not in ("confirmed", "corroborated") or evidence.get(
        "historical"
    ):
        return None
    return observed, evidence


def phone_valid(number):
    return bool(re.fullmatch(r"\+120255501\d\d", number))


def channel(b, company, kind, at, settings):
    p, c = b.person, b.contact
    if not allowed(company, c, "call" if kind == "phone" else "email"):
        return "suppressed"
    if kind == "phone":
        if company.country != "US" or not company.hq_verified:
            return "ineligible"
        try:
            ZoneInfo(c.timezone)
        except (ValueError, ZoneInfoNotFoundError):
            return "timezone required"
        if phone_valid(c.phone):
            return "verified"
    elif c.email and c.email.lower().endswith("@" + company.domain):
        return "verified"
    if not (p.saved_id and getattr(p, kind)) and not (kind == "email" and p.masked):
        state = lookup(b, kind, at, settings)
        if state != "complete":
            return state
    if kind == "phone":
        if not phone_valid(p.phone):
            return "unavailable"
        c.phone = p.phone
    else:
        email = p.email.lower()
        if p.email_status != "verified":
            return "unverified"
        try:
            validate_email(email)
        except ValidationError:
            return "unavailable"
        if not email.endswith("@" + company.domain):
            return "unavailable"
        if Suppression.objects.filter(
            scope="address", key=email, channel__in=["all", "email"]
        ).exists():
            return "suppressed"
        if Contact.objects.filter(email__iexact=email).exclude(pk=c.pk).exists():
            return "identity conflict"
        alias, _ = Identity.objects.get_or_create(
            kind="address", value=email, defaults={"contact": c}
        )
        if alias.contact_id != c.pk:
            return "identity conflict"
        c.email = email
    c.save(update_fields=[kind])
    return "verified"


def project(job, lead, b):
    if not lead:
        return "Missing CRM intake lead"
    c = b.contact
    if (
        lead.contact_id
        and lead.contact_id != c.pk
        and (
            str(lead.contact_id) != job.projection.get("id")
            or lead.personalization
            or lead.notes
            or lead.status != "New"
        )
    ):
        return "Existing CRM buyer preserved"
    fields = dict(
        contact_name=c.name,
        buyer_role=b.person.title,
        email=c.email if b.email_status == "verified" else "",
        phone=c.phone if b.phone_status == "verified" else "",
        linkedin=c.linkedin,
        buyer_zone=c.timezone,
    )
    if any(
        getattr(lead, k) and getattr(lead, k) not in [v, job.projection.get(k)]
        for k, v in fields.items()
    ):
        return "Manual CRM values preserved"
    lead.contact = c
    for k, v in fields.items():
        setattr(lead, k, v)
    lead.save(update_fields=["contact", *fields])
    job.projection = {"id": str(c.pk), **fields}
    return ""


def finish(job, at, state, reason="", active=None, count=0, due=None):
    was = job.ready
    job.ready = bool(active)
    job.active = active.contact if active else None
    job.selected = count
    job.state = state
    job.reason = reason
    job.due = due
    job.lease = None
    job.attempts = 0
    if job.ready and not job.first_ready:
        job.first_ready = at
    if was != job.ready:
        record(
            job,
            "ready" if job.ready else "unready",
            at,
            contact=str(job.active_id or ""),
            role=(
                active.role if isinstance(active, RosterSlot) else active.person.title
            )
            if active
            else "",
            position=getattr(active, "position", getattr(active, "rank", None)),
            decision=getattr(active, "decision", {}),
            context=job.context,
            channel=job.workflow,
        )
    job.save()


@transaction.atomic
def process(pk, token, at):
    job = (
        Discovery.objects.select_for_update(of=("self",))
        .select_related("assignment")
        .get(pk=pk, lease=token)
    )
    company = Company.objects.select_for_update().get(pk=job.assignment.company_id)
    settings, _ = Settings.objects.select_for_update().get_or_create(pk=1)
    if settings.paused:
        return finish(job, at, "queued", due=at + timedelta(minutes=1))
    screen = latest_screen(company)
    offer = job.assignment.offer
    if reason := block(company, screen, offer, at):
        job.context.pop("buying_company", None)
        if reason == PURCHASING_CONFLICT and (
            parent := purchasing_job(company, screen, offer, at)
        ):
            job.context = {
                "buying_company": str(parent.assignment.company_id),
                "buying_domain": screen.evidence.facts["buying_domain"],
            }
            if (
                job.state != "linked"
                and not job.history.filter(kind="purchasing", data=job.context).exists()
            ):
                record(job, "purchasing", at, **job.context)
            return finish(
                job,
                at,
                "linked",
                "Use the buying company’s roster",
                due=at + timedelta(days=1),
            )
        return finish(
            job, at, "blocked", reason, count=job.selected, due=at + timedelta(days=1)
        )
    lead = (
        Prospect.objects.select_for_update()
        .filter(company=company, from_company_intake=True)
        .first()
    )
    job.context = rules.context(offer, screen.evidence.facts, lead)
    strategy = Strategy.objects.filter(offer=offer).order_by("-version").first()
    config = strategy.rules if strategy else rules.defaults(offer)
    version = strategy.version if strategy else 1
    existing = company.roster.filter(ended_at=None, recommendation__isnull=True)
    occupied = set(existing.values_list("rank", flat=True))
    # Reconcile imported, independently verified roster members without rewriting them.
    legacy = list(existing.select_related("contact").order_by("rank"))
    legacy_buyer = next(
        (
            s
            for s in legacy
            if s.verified_at >= at - timedelta(days=30)
            and allowed(company, s.contact, "email")
            and s.contact.email.endswith(".example")
            and job.workflow == "email_first"
            and rules.imported_role(offer, s.role)
        ),
        None,
    )
    if len(occupied) == 3:
        return finish(
            job,
            at,
            "preserved",
            "Existing roster retained",
            active=legacy_buyer,
            count=3,
            due=at + timedelta(days=1),
        )
    action = job.request
    rows = []
    observations = {}
    waiting = set()
    previous = list(
        job.buyers.exclude(position=None)
        .order_by("position")
        .values_list("pk", flat=True)
    )
    job.buyers.update(position=None)
    people = SimulatedPerson.objects.filter(
        domain=company.domain, person__startswith="sim-"
    ).order_by("-saved_id", "person")
    for p in people.iterator(chunk_size=50):
        b, _ = Buyer.objects.get_or_create(job=job, person=p)
        if b.excluded:
            continue
        check = verified(p, b.manual, at)
        if not check:
            continue
        observed, proof = check
        decision = rules.assess(offer, p.title, job.context, proof, config, version)
        if not decision:
            continue
        if p.masked and not p.saved_id:
            b.decision = decision
            observations[b.pk] = observed
            rows.append(b)
            continue
        c = resolve(p)
        if (
            not c
            or (b.contact_id and b.contact_id != c.pk)
            or c.rosterslot_set.filter(ended_at=None).exclude(company=company).exists()
        ):
            waiting.add("identity conflict")
            continue
        if (
            existing.filter(contact=c).exists()
            or job.buyers.filter(contact=c).exclude(pk=b.pk).exists()
        ):
            continue
        if not any(allowed(company, c, ch) for ch in ("email", "call")):
            continue
        b.contact = c
        decision.update(
            source=proof["source"], evidence=proof, verified_at=observed.isoformat()
        )
        if b.decision != decision:
            record(
                job,
                "assessment",
                at,
                buyer=str(b.pk),
                decision=decision,
                context=job.context,
            )
        b.decision = decision
        b.save()
        observations[b.pk] = observed
        rows.append(b)
    ordered = rules.order(rows)
    current = (
        Enrollment.objects.filter(company=company, state__in=OPEN_ENROLLMENTS)
        .select_related("slot")
        .first()
    )
    selected = []
    # An existing conversation owns its slot even if a new buyer now ranks higher.
    pinned = next(
        (b for b in ordered if current and b.slot_id == current.slot_id), None
    )
    for b in ordered:
        if b.person.masked and not b.person.saved_id:
            p = b.person
            if Suppression.objects.filter(
                scope="person", key=p.person, channel="all"
            ).exists():
                continue
            outcome = lookup(b, "identity", at, settings)
            if outcome != "complete":
                waiting.add(outcome)
                continue
            c = resolve(p)
            if (
                not c
                or b.contact_id
                and b.contact_id != c.pk
                or job.buyers.filter(contact=c).exclude(pk=b.pk).exists()
                or c.rosterslot_set.filter(ended_at=None)
                .exclude(recommendation=b)
                .exists()
                or not any(allowed(company, c, ch) for ch in ("email", "call"))
            ):
                waiting.add("identity conflict")
                continue
            b.contact = c
            observed, proof = verified(p, b.manual, at)
            b.decision.update(
                source=proof["source"], evidence=proof, verified_at=observed.isoformat()
            )
            if not Buyer.objects.filter(pk=b.pk, decision=b.decision).exists():
                record(
                    job,
                    "assessment",
                    at,
                    buyer=str(b.pk),
                    decision=b.decision,
                    context=job.context,
                )
            b.save()
        selected.append(b)
        if len(selected) == 3 - len(occupied):
            break
    if pinned and pinned not in selected:
        selected = selected[: 2 - len(occupied)] + [pinned]
    preferred = action.get("primary")
    if preferred:
        selected.sort(key=lambda x: str(x.pk) != preferred)
    if previous != [b.pk for b in selected]:
        record(
            job,
            "selection",
            at,
            ordered=[str(b.pk) for b in selected],
            manual=preferred,
            version=version,
            hierarchy=config,
            context=job.context,
        )
    old = company.roster.filter(ended_at=None, recommendation__job=job)
    for slot in old:
        if not any(x.slot_id == slot.pk for x in selected):
            slot.ended_at = at
            slot.save(update_fields=["ended_at"])
    taken = set(company.roster.filter(ended_at=None).values_list("rank", flat=True))
    attempted = set(
        Enrollment.objects.filter(company=company, round=1).values_list(
            "slot__contact_id", flat=True
        )
    )
    preparing = bool(
        current and current.messages.filter(step__gte=3, sent_at__lte=at).exists()
    )
    sent = (
        current
        and current.state in ACTIVE_ENROLLMENTS
        and current.messages.filter(step=1, sent_at__lte=at).exists()
    )
    primary = legacy_buyer if not current or current.slot == legacy_buyer else None
    pending_phone = False
    phone_first = job.workflow in ("call_first", "call_only")
    for position, b in enumerate(selected, 1):
        c, p = b.contact, b.person
        b.position = position
        if not b.slot_id or b.slot.ended_at:
            rank = min({1, 2, 3} - taken)
            taken.add(rank)
            b.slot = RosterSlot(company=company, contact=c, rank=rank)
        slot = b.slot
        slot.role = p.title
        slot.executive = rules.matches(
            rules.normalize(p.title), rules.EXEC + "|Executive Director"
        )
        slot.source_url = b.decision["source"]
        slot.verified_at = observations[b.pk]
        slot.save()
        b.slot = slot
        is_current = bool(current and current.slot_id == slot.pk)
        requested = str(b.pk) == action.get("buyer")
        needs = (
            not primary
            and not pending_phone
            and (is_current or (not current and c.pk not in attempted))
        )
        prepare_next = preparing and c.pk not in attempted
        if (
            ((needs or prepare_next) and not phone_first)
            or c.email
            or (requested and action.get("channel") == "email")
            or (p.saved_id and p.email)
        ):
            b.email_status = channel(b, company, "email", at, settings)
        if prepare_next and b.email_status == "verified":
            preparing = False
        if (
            (needs and phone_first)
            or (is_current and sent)
            or c.phone
            or (p.saved_id and p.phone)
        ):
            b.phone_status = channel(b, company, "phone", at, settings)
            if needs and b.phone_status in ("pending", "uncertain"):
                pending_phone = True
        for result in (b.email_status, b.phone_status):
            if result in ("budget", "pending", "uncertain", "identity conflict"):
                waiting.add(result)
        if needs and (b.phone_status if phone_first else b.email_status) == "verified":
            primary = b
        b.save()
    job.request = {k: v for k, v in action.items() if k == "primary"}
    if (
        not selected
        and lead
        and job.projection
        and job.projection.get("id") == str(lead.contact_id)
        and not current
    ):
        # Remove only fields still owned by the previous projection.
        if (
            not lead.personalization
            and not lead.notes
            and lead.status == "New"
            and all(
                getattr(lead, k) == v for k, v in job.projection.items() if k != "id"
            )
        ):
            for k in job.projection:
                if k != "id":
                    setattr(lead, k, "")
            lead.contact = None
            lead.save()
            job.projection = {}
    reason = (
        project(job, lead, primary or selected[0])
        if selected
        and not isinstance(primary, RosterSlot)
        and not (current and not primary)
        else "No verified suitable decision-maker"
    )
    if legacy_buyer and primary == legacy_buyer:
        reason = ""
    state = "ready" if primary else "needs evidence"
    due = at + timedelta(days=1)
    if current and not pinned and not legacy_buyer:
        from gtm.transitions import enforce_holds

        enforce_holds(company, at)
    if "uncertain" in waiting:
        state = "reconciling"
        due = None
    elif "pending" in waiting:
        state = "pending"
        due = at + timedelta(minutes=1)
    elif "budget" in waiting:
        state = "budget"
        due = at + timedelta(hours=1)
    elif reason or "identity conflict" in waiting:
        state = "review"
    if not primary and not reason:
        reason = "No eligible opening channel"
    finish(
        job,
        at,
        state,
        reason or ", ".join(sorted(waiting)),
        primary,
        len(occupied) + len(selected),
        due,
    )


def drain(at, limit=25):
    if Settings.objects.filter(pk=1, paused=True).exists():
        return
    for _ in range(limit):
        with transaction.atomic():
            job = (
                Discovery.objects.select_for_update(skip_locked=True, of=("self",))
                .filter(
                    assignment__offer__in=rules.BASE,
                    assignment__company__domain__endswith=".example",
                )
                .filter(Q(state="queued", due=None) | Q(due__lte=at))
                .order_by("due", "created_at")
                .first()
            )
            if not job:
                return
            job.lease = uuid4()
            job.due = at + timedelta(minutes=5)
            job.state = "running"
            job.attempts += 1
            job.save()
        try:
            process(job.pk, job.lease, at)
        except Exception as error:
            Discovery.objects.filter(pk=job.pk, lease=job.lease).update(
                state="failed",
                reason=type(error).__name__,
                lease=None,
                due=at + timedelta(minutes=2**job.attempts)
                if job.attempts < 5
                else None,
            )
