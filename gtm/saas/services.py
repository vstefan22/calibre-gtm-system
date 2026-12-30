import re
from django.db.models import Count
from dataclasses import asdict
from datetime import time, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils.timezone import now

from calibre.saas_loop import source_version
from .matching import matches
from .ownership import services as ownership
from .qualification import RESULT_REASONS, crossover_facts, destination_offer, ownership_rejection, review_reason
from .verification import RETRY, Verification, batch_checks, mark_item, unpack
from gtm.crm.models import Campaign, Prospect
from gtm.intake import digest, serialize_intake
from gtm.models import Company, CompanyAlias, Evidence, Offer, OfferAssignment, Screening, SourceRun, Suppression

from .bulk import update_rows
from .models import (
    ApolloCompany,
    ApolloPage,
    Candidate,
    CandidateIdentity,
    Exclusion,
    IntakeRun,
    OfferRoute,
    ProviderRequest,
)
from .providers import (
    TECH,
    ProviderError,
    account_labels,
    providers,
    scope,
    technology_uid,
)

CET = timezone(timedelta(hours=1))
OFFERS = (Offer.FIT, Offer.PREBUILT)
TARGET = 10

MAX_PAGES = 500
SCREEN_VERSION = "apollo-saas-6"
WORKER_VERSION = source_version()
STOP_KEY = "screening_stopped"


def run_day(at):
    return at.astimezone(CET).date()


def visible_run(run, day):
    return (
        run.day == day
        or run.problems.get(STOP_KEY)
        or run.checkpoints.get("resumed_on") == day.isoformat()
    )


def workspace_lock(current_scope):
    return int.from_bytes(sha256(f"saas-intake:{current_scope}".encode()).digest()[:8], "big", signed=True)


@transaction.atomic
def enqueue(at, *, manual=False, start_key=None):
    local = at.astimezone(CET)
    if not manual and (not settings.SAAS_SCHEDULE or local.weekday() > 4 or local.time() < time(10)):
        return None
    current_scope = scope()
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [~workspace_lock(current_scope)])
    runs = IntakeRun.objects.filter(scope=current_scope)
    if start_key:
        existing = runs.filter(start_key=start_key).first()
        if existing:
            return existing
    active = runs.filter(state__in=[IntakeRun.State.QUEUED, IntakeRun.State.RUNNING]).first()
    if active:
        return active
    today = runs.filter(day=local.date()).order_by("-number")
    last = today.first()
    previous = last or runs.order_by("-day", "-number").first()
    if not manual and previous and previous.problems.get(STOP_KEY):
        return previous
    # Resume the same run shown in Operations, even after midnight.
    if manual and previous and previous.state == IntakeRun.State.INCOMPLETE and visible_run(previous, local.date()):
        last = previous
        if last.uses_daily_budget:
            last.scheduled_pages_at_takeover = last.apollo_pages
        last.generation = uuid4()
        last.state = IntakeRun.State.QUEUED
        last.retry_at = None
        last.cancelled_at = None
        last.list_snapshot = None
        stopped = last.problems.get(STOP_KEY)
        last.problems = {}
        if last.day != local.date():
            last.checkpoints["resumed_on"] = local.date().isoformat()
        for offer in OFFERS:
            checkpoint = last.checkpoints.get(offer, {})
            checkpoint.pop("guard_page", None)
            if checkpoint.get("exhausted") and not stopped:
                checkpoint.update(page=1, exhausted=False, restart=True)
        last.save(
            update_fields=[
                "generation",
                "scheduled_pages_at_takeover",
                "state",
                "retry_at",
                "cancelled_at",
                "list_snapshot",
                "problems",
                "checkpoints",
            ]
        )
        return last

    targets = dict.fromkeys(OFFERS, TARGET)
    if not manual:
        if (last and last.cancelled_at) or today.filter(scheduled=True).exists():
            return last
        qualified = Candidate.objects.filter(run__in=today, status=Candidate.Status.QUALIFIED)
        targets = {offer: max(0, TARGET - qualified.filter(offer=offer).count()) for offer in OFFERS}
        if not any(targets.values()):
            return last
    return IntakeRun.objects.create(
        scope=current_scope,
        start_key=start_key,
        day=local.date(),
        number=last.number + 1 if last else 1,
        scheduled=not manual,
        targets=targets,
        theirstack_slot=previous.theirstack_slot if previous else 1,
    )


@transaction.atomic
def cancel(run_id, generation, at):
    run = (
        IntakeRun.objects.select_for_update()
        .filter(
            pk=run_id,
            scope=scope(),
            generation=generation,
            state__in=[IntakeRun.State.QUEUED, IntakeRun.State.RUNNING],
        )
        .first()
    )
    if not run:
        return False
    run.cancelled_at = at
    run.state = IntakeRun.State.INCOMPLETE
    run.retry_at = None
    run.phase = ""
    run.problems["provider"] = "Screening cancelled by operator."
    run.save(update_fields=["cancelled_at", "state", "retry_at", "phase", "problems"])
    return True


class RunStopped(Exception):
    pass


def current(run):
    return IntakeRun.objects.filter(pk=run.pk, generation=run.generation, cancelled_at=None)


def guard(run, *, lock=False):
    query = current(run)
    if lock:
        query = query.select_for_update(no_key=True)
    if not query.values_list("pk", flat=True).first():
        raise RunStopped


def target(run, offer):
    return run.targets.get(offer, TARGET)


def phase(run, name):
    if run.phase == name:
        return
    run.phase = name
    if not current(run).update(phase=name):
        raise RunStopped


class RequestObserver:
    def __init__(self, run):
        self.run = run

    def __call__(self, kind, *, retry=False, outcome="dispatching", reserved=0, slot=None):
        if kind in {"apollo_lists", "apollo_search", "theirstack"} and source_version() != WORKER_VERSION:
            raise ProviderError("Worker files changed during screening. Resume with the updated worker.", 422)
        # One atomic statement fences cancellation and debits a page before network I/O.
        event = ProviderRequest(
            run=self.run,
            sync_batch=getattr(self, "sync_batch", None),
            kind=kind,
            outcome=outcome,
            reserved=1 if kind == "apollo_search" else reserved,
            slot=slot,
            retry=retry or (kind in {"apollo_lists", "apollo_search"} and self.run.retry_at is not None),
            estimated_credits=1 if kind == "apollo_search" else None,
        )
        eligible = "WHERE id=%s AND generation=%s AND cancelled_at IS NULL"
        owner = (
            "UPDATE saas_intakerun SET apollo_pages=apollo_pages+1 " + eligible + " RETURNING id"
            if kind == "apollo_search"
            else "SELECT id FROM saas_intakerun " + eligible + " FOR NO KEY UPDATE"
        )
        with connection.cursor() as cursor:
            cursor.execute(
                f"""WITH owner AS ({owner})
                INSERT INTO saas_providerrequest
                (id,created_at,run_id,kind,retry,estimated_credits,sync_batch_id,outcome,reserved,slot,operation)
                SELECT %s,statement_timestamp(),id,%s,%s,%s,%s,%s,%s,%s,'' FROM owner""",
                [
                    self.run.pk,
                    self.run.generation,
                    event.pk,
                    kind,
                    event.retry,
                    event.estimated_credits,
                    event.sync_batch_id,
                    outcome,
                    event.reserved,
                    slot,
                ],
            )
            if cursor.rowcount != 1:
                raise RunStopped
        if kind == "apollo_search":
            self.discovery_event = event
            self.run.apollo_pages += 1
        return event

    @staticmethod
    def finish(event, outcome, operation):
        ProviderRequest.objects.filter(pk=event.pk).update(outcome=outcome, operation=operation, completed_at=now())

    @staticmethod
    def credit(event, credits):
        event.provider_credits = credits
        ProviderRequest.objects.filter(pk=event.pk).update(provider_credits=credits)


def totals(run):
    counts = dict(
        run.candidates.filter(status=Candidate.Status.QUALIFIED)
        .values_list("offer")
        .annotate(n=Count("pk"))
    )
    return {offer: counts.get(offer, 0) for offer in OFFERS}


def exclusion(run, row, reason):
    return Exclusion(
        run=run, identity=identity(row), reason=reason[:320], name=row.name or row.domain or "Unknown company"
    )


def log_exclusion(run, row, reason):
    Exclusion.objects.bulk_create([exclusion(run, row, reason)], ignore_conflicts=True)


def identity(row):
    return next(iter(row.identities), "row:" + digest(asdict(row)))


def company_list_snapshot(run, apollo):
    snapshot = run.list_snapshot or {}
    if "company_lists" not in snapshot:
        phase(run, "apollo_lists")
        apollo.request_kind = "apollo_lists"
        snapshot = {"company_lists": apollo.company_lists(), "checked_at": now().isoformat()}
        save_list_snapshot(run, snapshot)
    return snapshot


def save_list_snapshot(run, snapshot):
    if not current(run).update(list_snapshot=snapshot):
        raise RunStopped
    run.list_snapshot = snapshot


def alias_keys(run, row):
    keys = [row.domain] if row.domain else []
    if row.domain and len(row.domain) <= 246:
        keys.append(f"domain:{row.domain}")
    keys.extend(f"apollo:{digest([run.scope, key])}" for key in row.identities if not key.startswith("domain:"))
    return keys


def local_exclusion(run, row, *, reviewing=None):
    keys = alias_keys(run, row)
    matching_domain = (
        [row.domain, "www." + row.domain, row.domain + ".", "www." + row.domain + "."] if row.domain else []
    )
    by_domain = Q(pk__in=[])
    for domain in matching_domain:
        by_domain |= Q(domain__iexact=domain)
    company_ids = CompanyAlias.objects.filter(key__in=keys).values("company_id")
    companies = (
        Company.objects.filter(
            by_domain | Q(identity_key__in=keys) | Q(pk__in=company_ids),
        )
        .select_related("assignment")
        .order_by("pk")
    )
    suppression_keys = {*keys, *row.identities, *matching_domain, row.organization_id, row.account_id}
    if Suppression.objects.filter(scope="company", key__in=suppression_keys - {""}).exists():
        return "Permanently suppressed"
    if (
        CandidateIdentity.objects.filter(scope=run.scope, key__in=row.identities or (identity(row),))
        .exclude(candidate=reviewing)
        .exists()
    ):
        return "Previously screened"
    matched = list(companies)
    if Suppression.objects.filter(scope="company", key__in=[company.identity_key for company in matched]).exists():
        return "Permanently suppressed"
    if len(matched) > 1:
        return "Multiple existing Calibre companies match this identity"
    if matched:
        company = matched[0]
        if hasattr(company, "assignment"):
            return f"Already assigned to {company.assignment.get_offer_display()}"
        if company.screenings.exists():
            return "Existing Calibre company with screening history"
        return "Existing Calibre company"
    if (
        row.domain
        and Prospect.objects.filter(
            website__iregex=rf"^(https?://)?(www\.)?{re.escape(row.domain)}\.?(:[0-9]+)?([/?#]|$)",
        ).exists()
    ):
        return "Existing CRM company"
    return ""


def flags_for(run, items):
    entries = []
    for item in items:
        row = unpack(item)
        aliases = alias_keys(run, row)
        domains = (
            [prefix + row.domain + suffix for prefix in ("", "www.") for suffix in ("", ".")] if row.domain else []
        )
        entries.append(
            dict(
                id=str(item.pk),
                name=row.name,
                domain=row.domain,
                org=row.organization_id,
                domains=domains,
                aliases=aliases,
                identities=row.identities or [identity(row)],
                suppression=list(({*aliases, *row.identities, *domains, row.organization_id, row.account_id} - {""})),
            )
        )
    return matches(run.scope, entries)


def screening_problem(run, row, unresolved):
    if (
        not row.organization_id
        or not row.domain
        or not row.name
        or (run.scope == "simulation" and not row.domain.endswith(".example"))
    ):
        return Candidate.Status.REVIEW, "Company identity could not be verified"
    if unresolved:
        return Candidate.Status.REVIEW, "Company may match an existing CRM entry"
    return None


class Decisions:
    def __init__(self):
        self.rows = {}
        self.campaigns = dict(Campaign.objects.filter(built_in_offer__in=OFFERS).values_list("built_in_offer", "pk"))

    def add(self, model, **fields):
        obj = model(**fields)
        self.rows.setdefault(model, []).append(obj)
        return obj

    def flush(self):
        # All UUIDs are already known. Send the related inserts together inside the caller's transaction.
        with connection.connection.pipeline():
            for model in (
                Company,
                CompanyAlias,
                SourceRun,
                Evidence,
                Screening,
                OfferAssignment,
                Prospect,
                Candidate,
                OfferRoute,
                CandidateIdentity,
            ):
                if model in self.rows:
                    model.objects.bulk_create(self.rows[model])
        if OfferAssignment in self.rows:
            from gtm.contacts.intake import queue
            queue(self.rows[OfferAssignment])


@transaction.atomic
def record_decision(run, row, offer, status, reason, technology=None, *, source_offer=None, manual_review=None, prior=None):
    if not manual_review:
        guard(run, lock=True)
    serialize_intake()
    if existing := local_exclusion(run, row, reviewing=prior):
        log_exclusion(run, row, existing)
        return
    records = Decisions()
    candidate = stage_decision(records, run, row, offer, status, reason, technology, source_offer, manual_review, prior)
    records.flush()
    if prior:
        prior.save()
    return candidate


def stage_decision(
    records, run, row, offer, status, reason, technology, source_offer=None, manual_review=None, prior=None
):
    if status == Candidate.Status.QUALIFIED and (blocked := ownership.blocked(run,row)):
        raise ReviewConflict(blocked)
    source_offer = source_offer or offer
    evidence = {
        "apollo": asdict(row),
        "technology": technology,
        "source_offer": source_offer,
        "assigned_offer": offer if status == Candidate.Status.QUALIFIED else None,
        "apollo_filter": TECH[source_offer][0],
        "sales_department_minimum": 50 if offer == Offer.FIT else None,
    }
    if manual_review:
        evidence["manual_review"] = manual_review
    company = None
    if status == Candidate.Status.QUALIFIED:
        company = records.add(
            Company,
            identity_key=f"apollo:{digest([run.scope, row.organization_id])}",
            name=row.name[:160],
            domain=row.domain,
            country=row.country,
            hq_verified=bool(row.country),
        )
        for key in alias_keys(run, row):
            records.add(CompanyAlias, key=key, company=company)
        source = records.add(
            SourceRun,
            key=f"saas:{company.pk}",
            source="Simulated Apollo Companies" if run.scope == "simulation" else "Apollo Companies",
            content_hash=digest(evidence),
            row_count=1,
        )
        observed = now()
        entry = records.add(
            Evidence,
            company=company,
            source_run=source,
            url=f"https://{row.domain}",
            observed_at=observed,
            facts={"country": row.country, "offers": {}, **evidence},
            content_hash=source.content_hash,
            excerpt=f"{row.name} qualified for {Offer(offer).label}. {reason}.",
        )
        checks = {
            "apollo": "Company was sourced by Apollo",
            "offer_criteria": "Apollo applied the original offer filters"
            if source_offer == offer
            else "The operator verified the missing criteria"
            if manual_review
            else "Destination offer criteria verified",
            "technology": "Operator verified the target technology"
            if manual_review and manual_review.get("technology_evidence")
            else "TheirStack confirmed the target technology",
        }
        screening = records.add(
            Screening,
            company=company,
            evidence=entry,
            version=SCREEN_VERSION,
            input_hash=entry.content_hash,
            reason="apollo_saas",
            results={
                offer: {
                    "status": Screening.Result.PASS,
                    "checks": {
                        key: {"status": Screening.Result.PASS, "label": label, "evidence": str(entry.pk)}
                        for key, label in checks.items()
                    },
                }
            },
        )
        records.add(
            OfferAssignment,
            company=company,
            screening=screening,
            offer=offer,
            reason="Qualified by Apollo company screening",
            campaign_version=SCREEN_VERSION,
        )
        records.add(
            Prospect,
            company=company,
            from_company_intake=True,
            status="New",
            website=f"https://{company.domain}",
            country=company.country,
            campaign_ref_id=records.campaigns[offer],
            date_added=run_day(observed) if manual_review else run.day,
            employee_count=row.employees if type(row.employees) is int else None,
            software=TECH[offer][0],
        )
    if prior:
        prior.evidence = {
            **evidence,
            "previous_decision": {"reason": prior.reason, "status": prior.status, "evidence": prior.evidence},
        }
        prior.run = run
        prior.offer = offer
        prior.status = status
        prior.reason = reason
        prior.manual = bool(manual_review)
        prior.company = company
        prior.sync_version += 1
        prior.sync_state = "pending"
        prior.sync_attempts = 0
        prior.synced_at = prior.next_sync = None
        prior.sync_error = ""
        return prior
    candidate = records.add(
        Candidate,
        run=run,
        scope=run.scope,
        offer=offer,
        name=row.name or row.domain or "Unknown company",
        domain=row.domain,
        organization_id=row.organization_id,
        account_id=row.account_id,
        status=status,
        reason=reason,
        evidence=evidence,
        company=company,
        manual=bool(manual_review),
        sync_state="pending"
        if row.organization_id
        and row.domain
        and reason not in {"Company identity could not be verified", "Company may match an existing CRM entry"}
        else "not_applicable",
    )
    keys = row.identities or (identity(row),)
    for key in keys:
        records.add(CandidateIdentity, scope=run.scope, key=key, candidate=candidate)
    return candidate


@transaction.atomic
def reject_owned_inventory(run, *, page=None):
    """Close owned inventory before verification, including queued rows from older runs."""
    guard(run, lock=True)
    serialize_intake()
    pending = ApolloCompany.objects.filter(page__run__scope=run.scope).filter(
        Q(state__in=[ApolloCompany.State.WAITING, ApolloCompany.State.ROUTED])
        | Q(state=ApolloCompany.State.SCREENED, decision__status=Candidate.Status.REVIEW)
    )
    if page is not None:
        pending = pending.filter(page=page)
    items = (
        pending.select_for_update(of=("self",))
        .select_related("page", "offer_route")
        .order_by("page__created_at", "position")
    )
    owned = [(item, reason) for item in items if (reason := ownership_rejection(unpack(item)))]
    if not owned:
        return 0
    records = Decisions()
    changed, exclusions, routes = [], [], []
    identities = set()
    decisions = {}
    flags = flags_for(run, [item for item, _ in owned])
    for item, reason in owned:
        row = unpack(item)
        route = getattr(item, "offer_route", None)
        prior = None
        if item.decision_id:
            prior = Candidate.objects.select_for_update().get(pk=item.decision_id)
            if prior.status != Candidate.Status.REVIEW or prior.company_id or prior.sync_state == "dispatching":
                continue
        suspect, crm, unresolved, _ = flags[item.pk]
        keys = row.identities or (identity(row),)
        conflict = crm or not identities.isdisjoint(keys) or (suspect and local_exclusion(run, row, reviewing=prior))
        if not prior and keys in decisions:
            item.decision = decisions[keys]
        elif prior or not conflict:
            candidate = stage_decision(
                records, prior.run if prior else run, row, prior.offer if prior else item.page.offer,
                Candidate.Status.REJECTED, reason, route.evidence if route else None, item.page.offer, prior=prior,
            )
            if conflict or screening_problem(run, row, unresolved):
                candidate.sync_state = "not_applicable"
            if prior:
                candidate.save()
            item.decision = candidate
            decisions[keys] = candidate
            identities.update(keys)
        if route and route.state != OfferRoute.State.CLOSED:
            route.state = OfferRoute.State.CLOSED
            route.candidate = item.decision
            routes.append(route)
        item.state = ApolloCompany.State.EXCLUDED
        item.processed_run_id = item.processed_run_id or run.pk
        item.reason = reason
        exclusions.append(exclusion(run, row, reason))
        changed.append(item)
    records.flush()
    Exclusion.objects.bulk_create(exclusions, ignore_conflicts=True)
    update_rows(routes, ["state", "candidate"])
    update_rows(changed, ["processed_run", "decision", "state", "reason"])
    return len(changed)


def discovered(run, offer):
    return (
        ApolloCompany.objects.filter(page__run__scope=run.scope, page__offer=offer, state=ApolloCompany.State.WAITING)
        .select_related("page")
        .order_by(
            "page__created_at",
            "position",
        )
    )


def apply_list_exclusions(page, entries):
    excluded_ids = set(page.filters["not_account_label_ids"])
    exclusions = []
    for item in entries:
        row = unpack(item)
        if account_labels(row).isdisjoint(excluded_ids):
            continue
        item.state = ApolloCompany.State.EXCLUDED
        item.processed_run = page.run
        item.reason = "Company belongs to an excluded Apollo list."
        exclusions.append(exclusion(page.run, row, item.reason))
    if exclusions:
        Exclusion.objects.bulk_create(exclusions, ignore_conflicts=True)


def save_discovery(run, offer, cursor, filters, rows, more, problem, event=None):
    with transaction.atomic():
        if event:
            ProviderRequest.objects.filter(pk=event.pk).update(
                outcome="held" if problem else "complete", completed_at=now()
            )
        number = run.discovery_pages.filter(offer=offer).count() + 1
        page = ApolloPage.objects.create(
            run=run, request=event, offer=offer, number=number, filters=filters, problem=problem, has_more=more
        )
        entries = []
        for position, row in enumerate(rows):
            company = asdict(row)
            payload = company.pop("payload")
            entries.append(
                ApolloCompany(
                    page=page,
                    position=position,
                    company=company,
                    payload=payload,
                    state=ApolloCompany.State.HELD if problem else ApolloCompany.State.WAITING,
                    reason=problem,
                )
            )
        if not problem:
            apply_list_exclusions(page, entries)
        ApolloCompany.objects.bulk_create(entries)
        if entries:
            cursor["guard_page"] = str(page.pk)
        cursor["page"] += 1
        cursor["exhausted"] = not more
        IntakeRun.objects.filter(pk=run.pk, generation=run.generation).update(checkpoints=run.checkpoints)


def fetch_page(run, offer, apollo, list_ids, cursor):
    phase(run, "apollo_search")
    apollo.request_kind = "apollo_search"
    query = apollo.search_request(offer, list_ids, cursor["page"])
    previous = run.discovery_pages.filter(offer=offer).order_by("-number").first()
    if previous and not cursor.pop("restart", False):
        if {key: value for key, value in query.items() if key != "page"} != {
            key: value for key, value in previous.filters.items() if key != "page"
        }:
            cursor.pop("fingerprint", None)
            cursor["page"] = 1
        elif previous.filters.get("page") == cursor["page"] and not previous.problem:
            # A response completed while a cancelled generation was being replaced.
            cursor["page"] += 1
            cursor["exhausted"] = not previous.has_more
            current(run).update(checkpoints=run.checkpoints)
            return
        query = apollo.search_request(offer, list_ids, cursor["page"])
    guard(run)
    if run.requests.filter(
        kind="apollo_search", outcome__in=["dispatching", "received", "uncertain"], discovery__isnull=True
    ).exists():
        raise ProviderError(
            "Unresolved paid Apollo search. Check provider receipts before another discovery request.", 422
        )
    apollo.observe.discovery_event = None
    rows, more = apollo.search(offer, list_ids, cursor["page"])
    problem = "Apollo returned an empty page with more pages pending." if more and not rows else ""
    fingerprint = digest([identity(row) for row in rows])
    if rows and more and cursor.get("fingerprint") == fingerprint and cursor["page"] > 1:
        problem = "Apollo repeated the prior page without new identities."
    cursor["fingerprint"] = fingerprint
    save_discovery(run, offer, cursor, query, rows, more, problem, apollo.observe.discovery_event)
    if problem:
        raise ProviderError(problem, status=422)
    guard(run)
    if any(ownership_rejection(row) for row in rows):
        ownership.prepare(run,page=cursor["guard_page"])


def check_page_progress(page_id):
    # The first paid search must prove that a company reached technology
    # screening before we can buy another page or switch offers.
    rows = ApolloCompany.objects.filter(page_id=page_id)
    if rows.filter(offer_route__isnull=False).exists():
        return
    if ownership.mode()=="enforced" and rows.filter(state="ownership").exists():
        raise ProviderError("Waiting for ownership review. Release eligible companies before resuming.", 422)
    reasons = rows.values("reason").annotate(n=Count("pk")).order_by("-n")
    detail = ", ".join(f"{r['n']} {r['reason'] or 'unprocessed'}" for r in reasons[:3])
    raise ProviderError(f"Apollo batch {str(page_id)[:8]} sent no companies to screening. {detail}", 422)


def collect_batch(run, offer, count, expected):
    batch = []
    identities = set()
    while not batch:
        changed = []
        excluded = []
        items = list(discovered(run, offer)[:100])
        if not items:
            return []
        guard(run)
        flags = flags_for(run, items)
        for item in items:
            if item.page_id != items[0].page_id:
                break
            row = unpack(item)
            filters = item.page.filters
            key = "currently_using_any_of_technology_uids"
            technologies = filters.get(key, filters.get(key + "[]"))
            suspect, crm, unresolved, routed = flags[item.pk]
            prior = ownership.prior_for(item)
            existing = local_exclusion(run, row, reviewing=prior) if suspect else ""
            existing = existing or ("Existing CRM company" if crm else "")
            item.processed_run = run
            if not (
                isinstance(technologies, list)
                and len(technologies) == 1
                and isinstance(technologies[0], str)
                and technology_uid(technologies[0]) == expected
            ):
                item.state = ApolloCompany.State.HELD
                item.reason = "Saved candidate was fetched with a different Apollo technology filter."
            elif existing:
                item.state = ApolloCompany.State.EXCLUDED
                item.reason = existing
                excluded.append(exclusion(run, row, existing))
            elif ownership.mode()=="enforced" and (block:=ownership.blocked(run,row)):
                item.state = ApolloCompany.State.HELD
                item.reason = block
            elif routed:
                item.state = ApolloCompany.State.EXCLUDED
                item.reason = "Company already has a saved offer route."
            elif problem := screening_problem(run, row, unresolved):
                item.decision = record_decision(run, row, offer, *problem, prior=prior)
                item.state = ApolloCompany.State.SCREENED
                item.reason = problem[1]
            elif identities.isdisjoint(row.identities):
                batch.append(item)
                identities.update(row.identities)
                if len(batch) == count:
                    break
                continue
            else:
                continue
            changed.append(item)
        if changed:
            with transaction.atomic():
                guard(run, lock=True)
                Exclusion.objects.bulk_create(excluded, ignore_conflicts=True)
                update_rows(changed, ["state", "reason", "processed_run", "decision"])
        if not batch and changed and not discovered(run, offer).filter(page_id=items[0].page_id).exists():
            check_page_progress(items[0].page_id)
    return batch


@transaction.atomic
def settle_batch(run, work):
    if not work:
        return
    guard(run, lock=True)
    serialize_intake()
    flags = flags_for(run, [check.source or item for item, check in work])
    used = set(
        OfferRoute.objects.filter(verification_id__in=[c.pk for _, c in work]).values_list("verification_id", flat=True)
    )
    counts = totals(run)
    records = Decisions()
    changed = {}
    for item, check in work:
        original = check.source or item
        source = original.page.offer
        row = unpack(original)
        result = check.result
        candidate = None
        suspect, crm, unresolved, routed = flags[original.pk]
        prior = ownership.prior_for(original)
        existing = local_exclusion(run, row, reviewing=prior) if suspect else ""
        if existing or crm or routed or check.pk in used:
            reason = existing or ("Existing CRM company" if crm else "Company already has a saved offer route.")
            log_exclusion(run, row, reason)
            state = ApolloCompany.State.EXCLUDED
        else:
            destination = destination_offer(source, result)
            missing, rejected = crossover_facts(row, source, destination) if destination else ([], "")
            route_state = OfferRoute.State.CLOSED
            if unresolved:
                status, reason = Candidate.Status.REVIEW, "Company may match an existing CRM entry"
            elif not destination:
                status, reason = Candidate.Status.REVIEW, review_reason(result)
            elif rejected:
                status, reason = Candidate.Status.REJECTED, rejected
            elif all(result.get("signals", {}).get(key, {}).get("status") == "detected"
                     for key in ("salesforce", "monday")) and not crossover_facts(
                         row, source, Offer.PREBUILT if source == Offer.FIT else Offer.FIT)[1]:
                missing, _ = crossover_facts(row, source, Offer.PREBUILT if source == Offer.FIT else Offer.FIT)
                route_state = OfferRoute.State.REVIEW if missing else OfferRoute.State.PAIR
                reason = "Confirm dual eligibility." if missing else "Awaiting balanced SaaS pair."
            elif missing or counts[destination] >= target(run, destination):
                route_state = OfferRoute.State.REVIEW if missing else OfferRoute.State.READY
                reason = "Awaiting manual company review." if missing else f"Saved for {Offer(destination).label}."
            else:
                status, reason = Candidate.Status.QUALIFIED, RESULT_REASONS["matched"]
                counts[destination] += 1
            state = ApolloCompany.State.ROUTED
            if route_state == OfferRoute.State.CLOSED:
                candidate = stage_decision(records, run, row, destination or source, status, reason, result, source,prior=prior)
                if prior:
                    prior.save()
                state = ApolloCompany.State.SCREENED
            elif prior:
                candidate = prior
            if not check._state.adding:
                records.add(
                    OfferRoute,
                    source=original,
                    verification=check,
                    destination=destination or source,
                    state=route_state,
                    evidence=result,
                    candidate=candidate,
                    missing_facts=missing,
                )
        for observation in (original, item):
            observation.processed_run = run
            observation.decision = candidate
            observation.state, observation.reason = state, reason
            changed[observation.pk] = observation
    records.flush()
    update_rows(changed.values(), ["processed_run", "decision", "state", "reason"])
    return settle_pairs(run, counts) if any(r.state == OfferRoute.State.PAIR for r in records.rows.get(OfferRoute, [])) else counts


@transaction.atomic
def settle_pairs(run, counts=None):
    from random import SystemRandom
    from gtm.models import ExperimentPair
    guard(run, lock=True)
    serialize_intake()
    counts = counts or totals(run)
    capacity = min(target(run, offer) - counts[offer] for offer in OFFERS)
    if capacity <= 0:
        return counts
    waiting = OfferRoute.objects.select_for_update(of=("self",)).filter(
        state=OfferRoute.State.PAIR, verification__scope=run.scope
    ).select_related("source__page").order_by("created_at","pk")
    members = []
    for route in waiting:
        item = route.source
        row = unpack(item)
        prior = ownership.prior_for(item)
        if local_exclusion(run, row, reviewing=prior) or ownership.blocked(run,row):
            continue
        members.append((route,item,row,prior))
        if len(members) < 2:
            continue
        SystemRandom().shuffle(members)
        pair = ExperimentPair.objects.create()
        records = Decisions()
        for offer,(route,item,row,prior) in zip(OFFERS,members,strict=True):
            candidate = stage_decision(records,run,row,offer,Candidate.Status.QUALIFIED,
                "Balanced SaaS pair",route.evidence,item.page.offer,prior=prior)
            records.rows[OfferAssignment][-1].pair = pair
            route.candidate = item.decision = candidate
            route.destination = offer
            route.state = OfferRoute.State.CLOSED
            item.processed_run = run
            counts[offer] += 1
        records.flush()
        for route,item,row,prior in members:
            if prior:
                prior.save()
            route.save(update_fields=["candidate","destination","state"])
            item.save(update_fields=["processed_run","decision"])
            mark_item(item,ApolloCompany.State.SCREENED,"Balanced SaaS pair")
        members.clear()
        capacity -= 1
        if not capacity:
            break
    return counts


@transaction.atomic
def settle_saved_route(run, route_id):
    guard(run, lock=True)
    serialize_intake()
    route = OfferRoute.objects.select_for_update(of=("self",)).select_related("source__page").get(pk=route_id)
    if route.state != OfferRoute.State.READY or totals(run)[route.destination] >= target(run, route.destination):
        return
    item = route.source
    row = unpack(item)
    if ownership.mode()=="enforced" and ownership.blocked(run,row):
        return
    prior = ownership.prior_for(item)
    existing = local_exclusion(run, row,reviewing=prior)
    if existing:
        reason = existing
        log_exclusion(run, row, reason)
        mark_item(item, ApolloCompany.State.EXCLUDED, reason)
    else:
        route.candidate = record_decision(
            run,
            row,
            route.destination,
            Candidate.Status.QUALIFIED,
            RESULT_REASONS["matched"],
            route.evidence,
            source_offer=item.page.offer,prior=prior,
        )
        item.processed_run = run
        item.decision = route.candidate
        item.save(update_fields=["processed_run", "decision"])
        mark_item(item, ApolloCompany.State.SCREENED, RESULT_REASONS["matched"])
    route.state = OfferRoute.State.CLOSED
    route.save(update_fields=["candidate", "state"])


class ReviewConflict(Exception):
    pass


@transaction.atomic
def decide_route(current_scope, route_id, decision, actor, at, offer=None, evidence=""):
    serialize_intake()
    route = (
        OfferRoute.objects.select_for_update(of=("self",))
        .select_related("source__page__run", "source__processed_run", "candidate")
        .get(
            pk=route_id,
            verification__scope=current_scope,
        )
    )
    status = Candidate.Status.QUALIFIED if decision == "qualify" else Candidate.Status.REJECTED
    destination = offer or route.destination
    if route.decided_at and route.candidate and route.candidate.status == status and route.destination == destination:
        return route
    if route.source.state=="ownership":
        raise ReviewConflict("Resolve the ownership review first.")
    if route.state != OfferRoute.State.REVIEW:
        raise ReviewConflict("This company is no longer pending manual review.")
    item = route.source
    row = unpack(item)
    # Saved Apollo rows may have been screened in a later run than discovery.
    run = item.processed_run or item.page.run
    prior = ownership.prior_for(item)
    if reason := local_exclusion(run, row, reviewing=prior):
        raise ReviewConflict(reason)
    if destination != route.destination and not evidence:
        raise ReviewConflict("Record the technology evidence before switching offers.")
    facts, rejected = crossover_facts(row, item.page.offer, destination)
    if status == Candidate.Status.QUALIFIED and rejected:
        raise ReviewConflict(rejected)
    if (decision == "qualify" and route.missing_facts and all(
        route.evidence.get("signals",{}).get(key,{}).get("status")=="detected"
        for key in ("salesforce","monday")
    )):
        if not evidence.strip():
            raise ReviewConflict("Record evidence for the missing dual qualification criteria.")
        route.evidence = {**route.evidence,"dual_confirmation":evidence}
        route.state = OfferRoute.State.PAIR
        route.decided_at = at
        route.decided_by = actor
        route.save(update_fields=["evidence","state","decided_at","decided_by"])
        mark_item(item,ApolloCompany.State.ROUTED,"Awaiting balanced SaaS pair.")
        return route
    reason = "Qualified by manual company review" if decision == "qualify" else "Disqualified by manual company review"
    route.candidate = record_decision(
        run,
        row,
        destination,
        status,
        reason,
        route.evidence,
        source_offer=item.page.offer,
        prior=prior,
        manual_review={
            "decision": decision,
            "actor_id": str(actor.pk),
            "decided_at": at.isoformat(),
            "facts": facts,
            "proposed_offer": route.destination,
            "technology": TECH[destination][0],
            "technology_evidence": evidence,
        },
    )
    route.state = OfferRoute.State.CLOSED
    route.destination = destination
    route.decided_at = at
    route.decided_by = actor
    route.save(update_fields=["candidate", "state", "destination", "decided_at", "decided_by"])
    item.decision = route.candidate
    item.save(update_fields=["decision"])
    mark_item(item, ApolloCompany.State.SCREENED, reason)
    return route


@transaction.atomic
def review_unmatched(workspace, pk, actor, at, decision, evidence, version, key, offer=None):
    serialize_intake()
    candidate = Candidate.objects.select_for_update().select_related("run").get(pk=pk, scope=workspace)
    desired = Candidate.Status.QUALIFIED if decision == "qualify" else Candidate.Status.REJECTED
    manual = candidate.evidence.get("manual_review", {})
    destination = offer or candidate.offer
    if manual.get("key") == str(key) and candidate.status == desired:
        if destination != candidate.offer or manual.get("technology_evidence") != evidence:
            raise ReviewConflict("This review was already saved with a different decision.")
        return candidate
    if (
        candidate.sync_version != version
        or candidate.status != Candidate.Status.REVIEW
        or candidate.sync_state in {"dispatching", "not_applicable"}
        or candidate.company_id
    ):
        raise ReviewConflict("This decision changed or is synchronizing. Refresh before reviewing.")
    route = OfferRoute.objects.select_related("source__page").filter(candidate=candidate).first()
    if not route or route.state!=OfferRoute.State.CLOSED or route.source.state=="ownership" or candidate.reason == "Company may match an existing CRM entry":
        raise ReviewConflict("Resolve the company identity before reviewing technology.")
    item = route.source
    row = unpack(item)
    if reason := local_exclusion(candidate.run, row, reviewing=candidate):
        raise ReviewConflict(reason)
    if Prospect.objects.filter(company__isnull=True, unresolved_company_name__iexact=row.name, website="").exists():
        raise ReviewConflict("Possible CRM identity conflict.")
    missing = []
    if desired == Candidate.Status.QUALIFIED:
        missing, rejected = crossover_facts(row, item.page.offer, destination)
        if rejected:
            raise ReviewConflict(rejected)
        if not row.domain or not row.organization_id:
            raise ReviewConflict("Company identity is missing.")
    records = Decisions()
    stage_decision(
        records,
        candidate.run,
        row,
        destination,
        desired,
        "Operator reviewed technology evidence",
        route.evidence,
        item.page.offer,
        {
            "decision": decision,
            "key": str(key),
            "technology_evidence": evidence,
            "technology": TECH[destination][0],
            "facts": missing,
            "proposed_offer": candidate.offer,
            "actor_id": str(actor.pk),
            "decided_at": at.isoformat(),
        },
        prior=candidate,
    )
    records.flush()
    candidate.offer = destination
    candidate.save()
    route.destination = destination
    route.decided_at = at
    route.decided_by = actor
    route.save(update_fields=["destination", "decided_at", "decided_by"])
    item.reason = candidate.reason
    item.save(update_fields=["reason"])
    return candidate


def page_allowance(run, offer):
    budget = settings.SAAS_APOLLO_DAILY_PAGES if run.scope != "simulation" else MAX_PAGES
    # enqueue allows one scheduled run per scope and day, including its retries.
    spent = run.apollo_pages
    if offer != Offer.FIT:
        return budget - spent
    prebuilt_ready = OfferRoute.objects.filter(
        verification__scope=run.scope,
        destination=Offer.PREBUILT,
        state=OfferRoute.State.READY,
    ).count()
    reserve = (
        offer == Offer.FIT
        and totals(run)[Offer.PREBUILT] + prebuilt_ready < target(run, Offer.PREBUILT)
        and not discovered(run, Offer.PREBUILT).exists()
        and (budget > 1 or not discovered(run, Offer.FIT).exists())
    )
    return budget - spent - int(reserve)


def process_offer(run, offer, apollo, verification):
    if offer == Offer.FIT and OfferRoute.objects.filter(verification__scope=run.scope,state=OfferRoute.State.PAIR).exists():
        settle_pairs(run)
    cursor = run.checkpoints.setdefault(offer, {"page": 1, "exhausted": False})
    expected = apollo.technology_uids[offer]
    ready = OfferRoute.objects.filter(verification__scope=run.scope, destination=offer, state=OfferRoute.State.READY).exclude(source__state="ownership")
    for route in ready.select_related("source__page").order_by("created_at", "pk").iterator():
        if totals(run)[offer] >= target(run, offer):
            break
        settle_saved_route(run, route.pk)
    remaining = target(run, offer) - totals(run)[offer]
    while remaining > 0:
        batch = collect_batch(run, offer, min(10, remaining), expected)
        # A reviewer may have filled the last slots while we gathered candidates.
        remaining = target(run, offer) - totals(run)[offer]
        if remaining <= 0:
            break
        if not batch:
            if cursor.get("guard_page"):
                check_page_progress(cursor.pop("guard_page"))
            if ownership.mode()=="enforced" and ApolloCompany.objects.filter(page__run__scope=run.scope,state="ownership").exists():
                raise ProviderError("Waiting for ownership review. No further discovery until manual resume.",422)
            if cursor["exhausted"]:
                return "Apollo search exhausted before reaching the qualification target."
            if cursor["page"] > MAX_PAGES:
                return "Apollo search reached the per-offer page limit."
            if run.uses_daily_budget and page_allowance(run, offer) <= 0:
                return "No Apollo search pages are available within this offer’s daily budget."
            directory = company_list_snapshot(run, apollo)["company_lists"]
            fetch_page(run, offer, apollo, tuple(directory), cursor)
            continue
        phase(run, "theirstack")
        work = batch_checks(run, batch[:remaining])
        if not work:
            raise ProviderError("Every company in the verification batch has a conflicting identity.", 422)
        if ownership.mode()=="enforced":
            ownership.refresh_gates(run)
            for item,check in work:
                for source in (item,check.source):
                    if source and (reason:=ownership.blocked(run,unpack(source))):
                        raise ProviderError(reason,422)
        pending = list({check.pk: check for _, check in work if check.result is None}.values())
        provider_error = None
        if any(c.result and c.result.get("status") == "uncertain" for _, c in work):
            provider_error = ProviderError("A prior TheirStack verification has an uncertain outcome.", 422)
        elif pending:
            try:
                verification.submit(pending)
            except ProviderError as error:
                provider_error = error
        counts = settle_batch(run, [(item, check) for item, check in work if check.result is not None])
        if counts is not None:
            remaining = target(run, offer) - counts[offer]
        if provider_error:
            raise provider_error
    return ""


def syncable_candidates(run_scope):
    # Reviews that require human identity resolution stay visible without repeated writes.
    return (
        Candidate.objects.filter(scope=run_scope, synced_at=None)
        .exclude(sync_state="not_applicable")
        .exclude(organization_id="")
        .exclude(domain="")
        .exclude(
            reason__in=["Company identity could not be verified", "Company may match an existing CRM entry"],
        )
    )


def stop_screening(run, reason):
    current(run).update(
        state=IntakeRun.State.INCOMPLETE,
        phase="",
        retry_at=None,
        problems={**run.problems, STOP_KEY: True, "provider": f"Screening stopped. {reason} Review before resuming."},
    )


def execute(run, apollo, theirstack, clock, observe):
    if not current(run).update(state=IntakeRun.State.RUNNING, retry_at=None, problems={}):
        raise RunStopped
    run.problems = {}
    ownership.prepare(run)
    verification = Verification(run, theirstack, clock, observe)
    for offer in OFFERS:
        guard(run)
        if totals(run)[offer] >= target(run, offer):
            continue
        try:
            problem = process_offer(run, offer, apollo, verification)
        except ProviderError as error:
            run.problems[offer] = str(error)
            stop_screening(run, str(error))
            return
        if problem:
            run.problems[offer] = problem
            current(run).update(problems=run.problems)
    final_counts = totals(run)
    for offer, count in final_counts.items():
        if count >= target(run, offer):
            run.problems.pop(offer, None)
    guard(run)
    if "provider" not in run.problems:
        from .sync import synchronize

        phase(run, "apollo_sync")
        apollo.request_kind = "apollo_sync"
        try:
            synchronize(run, apollo, clock())
        except ProviderError as error:
            run.problems["sync"] = str(error)
    complete = all(count >= target(run, offer) for offer, count in final_counts.items())
    if not current(run).update(
        state=IntakeRun.State.COMPLETE if complete else IntakeRun.State.INCOMPLETE,
        retry_at=None,
        problems=run.problems,
        phase="",
    ):
        raise RunStopped


def drain(at=None, *, adapters=None, clock=now):
    at = at or clock()
    enqueue(at)
    current_scope = scope()
    lock = workspace_lock(current_scope)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [lock])
        if not cursor.fetchone()[0]:
            return
    try:
        runs = IntakeRun.objects.filter(scope=current_scope)
        run = runs.filter(state__in=[IntakeRun.State.QUEUED, IntakeRun.State.RUNNING]).first()
        sync_only = False
        if not run:
            latest = runs.filter(day=run_day(at)).order_by("-number").first()
            if latest and (latest.cancelled_at or latest.problems.get(STOP_KEY)):
                return
            if latest and latest.retry_at and latest.retry_at <= at:
                run = latest
            else:
                run = runs.filter(cancelled_at=None).order_by("-day", "-number").first()
                if (
                    not run
                    or run.problems.get(STOP_KEY)
                    or not syncable_candidates(current_scope)
                    .filter(Q(next_sync__lte=at) | Q(sync_state__in=["pending", "dispatching"]))
                    .exists()
                ):
                    return
                sync_only = True
        observe = RequestObserver(run)
        try:
            if (
                not sync_only and run.uses_daily_budget
                and run.scope != "simulation" and settings.SAAS_APOLLO_DAILY_PAGES < 1
            ):
                raise ProviderError("Configure a positive Apollo page budget for scheduled screening.")
            apollo, theirstack = adapters or providers()
            apollo.observe = observe
            if sync_only:
                from .sync import synchronize

                apollo.request_kind = "apollo_sync"
                run.list_snapshot = None
                synchronize(run, apollo, at, recovery=True)
                run.problems.pop("sync", None)
                current(run).update(problems=run.problems)
            else:
                execute(run, apollo, theirstack, clock, observe)
        except ProviderError as error:
            if sync_only:
                blocked = error.status in {400, 401, 403, 422}
                syncable_candidates(run.scope).filter(sync_state__in=["pending", "dispatching"]).update(
                    sync_state="blocked" if blocked else "uncertain",
                    next_sync=None if blocked else at + (error.retry or RETRY),
                    sync_error=str(error)[:240],
                )
                current(run).update(problems={**run.problems, "sync": str(error)})
                return
            stop_screening(run, str(error))
        except RunStopped:
            pass
        except Exception:
            if not sync_only:
                stop_screening(run, "Unexpected worker error. Check the worker log.")
            raise
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [lock])
