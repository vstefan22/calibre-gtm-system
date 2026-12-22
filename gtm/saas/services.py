import re
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, time, timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q, Sum
from django.utils.timezone import now

from gtm.crm.intake import register_company_lead
from gtm.crm.models import Campaign, Prospect
from gtm.intake import digest, serialize_intake
from gtm.models import Company, CompanyAlias, Evidence, Offer, OfferAssignment, Screening, SourceRun, Suppression

from .models import (
    AccountUsage, ApolloCompany, ApolloPage, Candidate, CandidateIdentity, Exclusion, IntakeRun, OfferRoute,
    ProviderRequest, TechnologyCheck,
)
from .providers import (
    DUAL_CHECK, LISTS, RANGES, TECH, TECH_SLUGS, CompanyRow, ProviderError, account_labels, providers, scope,
    signal_result, technology_uid,
)

CET = timezone(timedelta(hours=1))
OFFERS = (Offer.FIT, Offer.PREBUILT)
TARGET = 10
RETRY = timedelta(minutes=5)
LOOKUP_COST = 3
MAX_PAGES = 500
SCREEN_VERSION = "apollo-saas-3"


def run_day(at):
    return at.astimezone(CET).date()


def workspace_lock(current_scope):
    return int.from_bytes(sha256(f"saas-intake:{current_scope}".encode()).digest()[:8], "big", signed=True)


@transaction.atomic
def enqueue(at, *, manual=False):
    local = at.astimezone(CET)
    if not manual and (not settings.SAAS_SCHEDULE or local.weekday() > 4 or local.time() < time(10)):
        return None
    current_scope = scope()
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [~workspace_lock(current_scope)])
    runs = IntakeRun.objects.filter(scope=current_scope)
    active = runs.filter(state__in=[IntakeRun.State.QUEUED, IntakeRun.State.RUNNING]).first()
    if active:
        return active
    today = runs.filter(day=local.date()).order_by("-number")
    last = today.first()
    if manual and last and last.state == IntakeRun.State.INCOMPLETE:
        last.generation = uuid4()
        last.state = IntakeRun.State.QUEUED
        last.retry_at = None
        last.cancelled_at = None
        last.list_snapshot = None
        last.problems = {}
        for checkpoint in last.checkpoints.values():
            if checkpoint.get("exhausted"):
                checkpoint.update(page=1, exhausted=False, restart=True)
        last.save(update_fields=["generation", "state", "retry_at", "cancelled_at", "list_snapshot", "problems", "checkpoints"])
        return last

    targets = dict.fromkeys(OFFERS, TARGET)
    if not manual:
        if (last and last.cancelled_at) or today.filter(scheduled=True).exists():
            return last
        qualified = Candidate.objects.filter(run__in=today, status=Candidate.Status.QUALIFIED, manual=False)
        targets = {offer: max(0, TARGET - qualified.filter(offer=offer).count()) for offer in OFFERS}
        if not any(targets.values()):
            return last
    previous = last or runs.order_by("-day", "-number").first()
    return IntakeRun.objects.create(
        scope=current_scope, day=local.date(), number=last.number + 1 if last else 1, scheduled=not manual,
        targets=targets, theirstack_slot=previous.theirstack_slot if previous else 1,
    )


@transaction.atomic
def cancel(run_id, generation, at):
    run = IntakeRun.objects.select_for_update().filter(
        pk=run_id, scope=scope(), generation=generation, state__in=[IntakeRun.State.QUEUED, IntakeRun.State.RUNNING],
    ).first()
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
    if not current(run).update(phase=name):
        raise RunStopped


class RequestObserver:
    def __init__(self, run):
        self.run = run

    @transaction.atomic
    def __call__(self, kind, *, retry=False):
        guard(self.run, lock=True)
        if kind == "apollo_search":
            self.run.apollo_pages += 1
            self.run.save(update_fields=["apollo_pages"])
        resuming = kind in {"apollo_lists", "apollo_search"} and self.run.retry_at is not None
        return ProviderRequest.objects.create(
            run=self.run, kind=kind, retry=retry or resuming,
            estimated_credits=1 if kind == "apollo_search" else None,
        )

    @staticmethod
    def credit(event, credits):
        ProviderRequest.objects.filter(pk=event.pk).update(provider_credits=credits)


def totals(run):
    return {offer: run.candidates.filter(offer=offer, status=Candidate.Status.QUALIFIED, manual=False).count() for offer in OFFERS}


def exclusion(run, row, reason):
    return Exclusion(run=run, identity=identity(row), reason=reason[:320],
                     name=row.name or row.domain or "Unknown company")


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


class SavedCandidateExclusions:
    """Refresh membership only when processing a previously fetched candidate."""

    def __init__(self, run, apollo, snapshot):
        self.run = run
        self.apollo = apollo
        self.snapshot = snapshot
        self.checked_at = datetime.fromisoformat(snapshot["checked_at"])

    def reasons(self, item, row):
        if not self.snapshot["company_lists"] or item.page.created_at > self.checked_at:
            return []
        if "carryover" not in self.snapshot:
            self.load()
        membership = self.snapshot["carryover"]
        return sorted({reason for key in row.identities for reason in membership.get(key, [])})

    def unidentifiable_member(self, item, row):
        return (
            item.page.created_at <= self.checked_at
            and self.snapshot.get("unidentified", False)
            and not row.account_id
        )

    def load(self):
        phase(self.run, "apollo_lists")
        self.apollo.request_kind = "apollo_lists"
        reasons = defaultdict(set)
        managed_memberships = defaultdict(set)
        unknown_memberships = set()
        unidentified = False
        for name, row in self.apollo.list_members(self.snapshot["company_lists"]):
            guard(self.run)
            # A saved company with only an account ID cannot be matched to archived
            # discovery rows that have no account ID. Those rows need a fresh search.
            unidentified |= not (row.domain or row.organization_id)
            if name in LISTS.values() and row.account_id:
                managed_memberships[row.account_id].add(name)
            elif name == "Company lists" and row.account_id:
                unknown_memberships.add(row.account_id)
            for key in row.identities:
                reasons[key].add(f"On Apollo list {name}")
        stale = [pk for pk, account_id, status in Candidate.objects.filter(scope=self.run.scope).exclude(
            synced_at=None,
        ).values_list("pk", "account_id", "status")
            if account_id not in unknown_memberships and managed_memberships[account_id] != {LISTS[status]}]
        if stale:
            Candidate.objects.filter(pk__in=stale).update(synced_at=None)
        self.snapshot["carryover"] = {key: sorted(names) for key, names in reasons.items()}
        self.snapshot["unidentified"] = unidentified
        save_list_snapshot(self.run, self.snapshot)


def alias_keys(run, row):
    keys = [row.domain] if row.domain else []
    if row.domain and len(row.domain) <= 246:
        keys.append(f"domain:{row.domain}")
    keys.extend(f"apollo:{digest([run.scope, key])}" for key in row.identities if not key.startswith("domain:"))
    return keys


def local_exclusion(run, row):
    keys = alias_keys(run, row)
    matching_domain = ([row.domain, "www." + row.domain, row.domain + ".", "www." + row.domain + "."]
                       if row.domain else [])
    by_domain = Q(pk__in=[])
    for domain in matching_domain:
        by_domain |= Q(domain__iexact=domain)
    company_ids = CompanyAlias.objects.filter(key__in=keys).values("company_id")
    companies = Company.objects.filter(
        by_domain | Q(identity_key__in=keys) | Q(pk__in=company_ids),
    ).select_related("assignment").order_by("pk")
    suppression_keys = {*keys, *row.identities, *matching_domain, row.organization_id, row.account_id}
    if Suppression.objects.filter(scope="company", key__in=suppression_keys - {""}).exists():
        return "Permanently suppressed"
    if CandidateIdentity.objects.filter(scope=run.scope, key__in=row.identities or (identity(row),)).exists():
        return "Previously screened"
    matched = list(companies)
    if Suppression.objects.filter(scope="company", key__in=[company.identity_key for company in matched]).exists():
        return "Permanently suppressed"
    if len(matched) > 1:
        return "Multiple existing Calibre companies match this identity"
    if matched:
        company = matched[0]
        if hasattr(company, "assignment"):
            return f"Already assigned to {Offer(company.assignment.offer).label}"
        if company.screenings.exists():
            return "Existing Calibre company with screening history"
        return "Existing Calibre company"
    if row.domain and Prospect.objects.filter(
        website__iregex=rf"^(https?://)?(www\.)?{re.escape(row.domain)}\.?(:[0-9]+)?([/?#]|$)",
    ).exists():
        return "Existing CRM company"
    return ""


def screening_problem(run, row, offer):
    if (not row.organization_id or not row.domain or not row.name
            or (run.scope == "simulation" and not row.domain.endswith(".example"))):
        return Candidate.Status.REVIEW, "Company identity could not be verified"
    if Prospect.objects.filter(company__isnull=True, unresolved_company_name__iexact=row.name, website="").exists():
        return Candidate.Status.REVIEW, "Company may match an existing CRM entry"
    minimum, maximum = RANGES[offer]
    if type(row.employees) is int and not minimum <= row.employees <= maximum:
        return Candidate.Status.REJECTED, "Company headcount is outside the offer range"
    return None


@transaction.atomic
def record_decision(run, row, offer, status, reason, technology=None, *, source_offer=None, manual_review=None):
    if not manual_review:
        guard(run, lock=True)
    serialize_intake()
    existing = local_exclusion(run, row)
    if existing:
        log_exclusion(run, row, existing)
        return
    source_offer = source_offer or offer
    evidence = {
        "apollo": asdict(row), "technology": technology, "source_offer": source_offer, "assigned_offer": offer
        if status == Candidate.Status.QUALIFIED else None,
        "apollo_filter": TECH[source_offer][0], "sales_department_minimum": 50 if offer == Offer.FIT else None,
    }
    if manual_review:
        evidence["manual_review"] = manual_review
    company = None
    if status == Candidate.Status.QUALIFIED:
        company = Company.objects.create(
            identity_key=f"apollo:{digest([run.scope, row.organization_id])}", name=row.name[:160],
            domain=row.domain, country=row.country, hq_verified=bool(row.country),
        )
        CompanyAlias.objects.bulk_create([CompanyAlias(key=key, company=company) for key in alias_keys(run, row)])
        source = SourceRun.objects.create(
            key=f"saas:{company.pk}", source="Simulated Apollo Companies" if run.scope == "simulation" else "Apollo Companies",
            content_hash=digest(evidence), row_count=1,
        )
        observed = now()
        entry = Evidence.objects.create(
            company=company, source_run=source, url=f"https://{row.domain}", observed_at=observed,
            facts={"country": row.country, "offers": {}, **evidence}, content_hash=source.content_hash,
            excerpt=f"{row.name} qualified for {Offer(offer).label}. {reason}.",
        )
        checks = {
            "apollo": "Company was sourced by Apollo",
            "offer_criteria": "The operator verified the missing criteria" if manual_review else "Destination offer criteria verified",
            "technology": "TheirStack confirmed the target technology",
        }
        screening = Screening.objects.create(
            company=company, evidence=entry, version=SCREEN_VERSION, input_hash=entry.content_hash,
            reason="apollo_saas", results={offer: {"status": Screening.Result.PASS, "checks": {
                key: {"status": Screening.Result.PASS, "label": label, "evidence": str(entry.pk)}
                for key, label in checks.items()
            }}},
        )
        OfferAssignment.objects.create(
            company=company, screening=screening, offer=offer, reason="Qualified by Apollo company screening",
            campaign_version=SCREEN_VERSION,
        )
        register_company_lead(company, observed)
        campaign = Campaign.objects.get(built_in_offer=offer)
        Prospect.objects.filter(company=company, from_company_intake=True).update(
            campaign_ref=campaign, date_added=run_day(observed) if manual_review else run.day,
            employee_count=row.employees if type(row.employees) is int else None,
            software=TECH[offer][0],
        )
    candidate = Candidate.objects.create(
        run=run, scope=run.scope, offer=offer, name=row.name or row.domain or "Unknown company",
        domain=row.domain, organization_id=row.organization_id, account_id=row.account_id,
        status=status, reason=reason, evidence=evidence, company=company, manual=bool(manual_review),
    )
    keys = row.identities or (identity(row),)
    CandidateIdentity.objects.bulk_create([CandidateIdentity(scope=run.scope, key=key, candidate=candidate) for key in keys])
    return candidate


def next_month(at):
    return (at.replace(day=28) + timedelta(days=4)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


RESULT_REASONS = {
    "matched": "Apollo and TheirStack matched",
    "missing_company": "Company not found in TheirStack",
    "missing_technology": "Technology not found in TheirStack",
    "uncertain": "TheirStack request outcome is uncertain",
}


class Verification:
    def __init__(self, run, provider, clock, observe):
        self.run = run
        self.provider = provider
        self.clock = clock
        self.observe = observe

    def submit(self, checks):
        pending = list(checks)
        retry = False
        while pending:
            at = self.clock()
            month = at.date().replace(day=1)
            retry_dates = []
            slots = sorted(self.provider.credits, key=lambda slot: (slot < self.run.theirstack_slot, slot))
            for slot in slots:
                budget = self.provider.credits[slot]
                usage, _ = AccountUsage.objects.get_or_create(scope=self.run.scope, slot=slot, month=month)
                size = len(pending) if budget is None else min(len(pending), (budget - usage.credits) // LOOKUP_COST)
                if size <= 0:
                    retry_dates.append(next_month(at))
                    continue
                if usage.cooldown_until and usage.cooldown_until > at:
                    retry_dates.append(usage.cooldown_until)
                    continue
                batch = pending[:size]
                with transaction.atomic():
                    event = self.observe("theirstack", retry=retry)
                    TechnologyCheck.objects.filter(pk__in=[check.pk for check in batch]).update(in_flight=True)
                    reserve = LOOKUP_COST * size
                    usage.credits += reserve
                    usage.save(update_fields=["credits"])
                try:
                    raw = self.provider.lookup_batch(
                        slot, [check.domain for check in batch],
                        receipt=lambda credits: self.observe.credit(event, credits),
                    )
                    results = {check.pk: raw[check.domain] for check in batch}
                    estimate = LOOKUP_COST * sum(data["status"] != "missing_company" for data in results.values())
                except ProviderError as error:
                    if error.status in {402, 429}:
                        usage.cooldown_until = next_month(at) if error.status == 402 else at + (error.retry or RETRY)
                        with transaction.atomic():
                            usage.credits -= reserve
                            usage.save(update_fields=["credits", "cooldown_until"])
                            TechnologyCheck.objects.filter(pk__in=[check.pk for check in batch]).update(in_flight=False)
                            ProviderRequest.objects.filter(pk=event.pk).update(estimated_credits=0)
                        retry_dates.append(usage.cooldown_until)
                        retry = True
                        continue
                    if error.status in {400, 401, 403, 422}:
                        with transaction.atomic():
                            usage.credits -= reserve
                            usage.save(update_fields=["credits"])
                            TechnologyCheck.objects.filter(pk__in=[check.pk for check in batch]).update(in_flight=False)
                            ProviderRequest.objects.filter(pk=event.pk).update(estimated_credits=0)
                        raise
                    results = {check.pk: signal_result("uncertain", reason=str(error)[:320]) for check in batch}
                    estimate = reserve
                with transaction.atomic():
                    event.refresh_from_db(fields=["provider_credits"])
                    used = event.provider_credits if event.provider_credits is not None else estimate
                    usage.credits += used - reserve
                    usage.save(update_fields=["credits"])
                    ProviderRequest.objects.filter(pk=event.pk).update(estimated_credits=estimate)
                    for check in batch:
                        TechnologyCheck.objects.filter(pk=check.pk).update(result=results[check.pk], in_flight=False)
                    current(self.run).update(theirstack_slot=slot)
                    self.run.theirstack_slot = slot
                pending = pending[size:]
                retry = False
                break
            else:
                raise ProviderError("All configured TheirStack accounts are temporarily unavailable or out of credits.",
                                    retry=min(retry_dates) - at)


def unpack(item):
    return CompanyRow(**item.company, payload=item.payload)


def discovered(run, offer):
    return ApolloCompany.objects.filter(page__run__scope=run.scope, page__offer=offer,
                                        state=ApolloCompany.State.WAITING).select_related("page").order_by(
        "page__created_at", "position",
    )


def save_discovery(run, offer, cursor, filters, rows, more, problem):
    with transaction.atomic():
        number = run.discovery_pages.filter(offer=offer).count() + 1
        page = ApolloPage.objects.create(run=run, offer=offer, number=number, filters=filters, problem=problem, has_more=more)
        entries = []
        for position, row in enumerate(rows):
            company = asdict(row)
            payload = company.pop("payload")
            entries.append(ApolloCompany(page=page, position=position, company=company, payload=payload,
                                         state=ApolloCompany.State.HELD if problem else ApolloCompany.State.WAITING,
                                         reason=problem))
        ApolloCompany.objects.bulk_create(entries)
        cursor["page"] += 1
        cursor["exhausted"] = not more
        IntakeRun.objects.filter(pk=run.pk, generation=run.generation).update(checkpoints=run.checkpoints)


def apollo_filter_error(rows, excluded_list_ids, expected, offer):
    if any(account_labels(row).intersection(excluded_list_ids) for row in rows):
        return "Apollo returned a company covered by the server-side exclusion filter."
    for row in rows:
        payload = row.payload
        org = payload.get("organization") or {}
        reported = {**org, **payload}
        listed = reported.get("technology_uids", reported.get("current_technologies", reported.get("technology_names")))
        uids = [
            item.get("uid") or item.get("name") if isinstance(item, dict) else item for item in listed
        ] if isinstance(listed, list) else None
        if uids is not None and all(isinstance(uid, str) for uid in uids) and expected not in {
            technology_uid(uid) for uid in uids
        }:
            return "Apollo returned a company whose technology data contradicts the search filter."
        departments = reported.get("departmental_head_count")
        if offer == Offer.FIT and isinstance(departments, dict):
            sales = departments.get("master_sales", departments.get("sales"))
            if type(sales) is int and sales < 50:
                return "Apollo returned a company below the requested Sales department headcount."
    return ""


def fetch_page(run, offer, apollo, list_ids, cursor):
    phase(run, "apollo_search")
    apollo.request_kind = "apollo_search"
    query = apollo.search_request(offer, list_ids, cursor["page"])
    previous = run.discovery_pages.filter(offer=offer).order_by("-number").first()
    if previous and not cursor.pop("restart", False):
        if {key: value for key, value in query.items() if key != "page"} != {
            key: value for key, value in previous.filters.items() if key != "page"
        }:
            cursor["page"] = 1
        elif previous.filters.get("page") == cursor["page"] and not previous.problem:
            # A response completed while a cancelled generation was being replaced.
            cursor["page"] += 1
            cursor["exhausted"] = not previous.has_more
            current(run).update(checkpoints=run.checkpoints)
            return
        query = apollo.search_request(offer, list_ids, cursor["page"])
    guard(run)
    rows, more = apollo.search(offer, list_ids, cursor["page"])
    expected = query["currently_using_any_of_technology_uids[]"][0]
    problem = apollo_filter_error(rows, list_ids, expected, offer)
    save_discovery(run, offer, cursor, query, rows, more, problem)
    if problem:
        raise ProviderError(problem, status=422)
    guard(run)


def collect_batch(run, offer, count, exclusions, expected):
    batch = []
    identities = set()
    for item in discovered(run, offer).iterator(chunk_size=100):
        guard(run)
        row = unpack(item)
        technologies = item.page.filters.get("currently_using_any_of_technology_uids[]")
        existing = local_exclusion(run, row)
        if technologies != [expected]:
            item.state = ApolloCompany.State.HELD
            item.reason = "Saved candidate was fetched with a different Apollo technology filter."
        elif reasons := ([existing] if existing else exclusions.reasons(item, row)):
            item.state = ApolloCompany.State.EXCLUDED
            item.reason = reasons[0]
            for reason in reasons:
                log_exclusion(run, row, reason)
        elif exclusions.unidentifiable_member(item, row):
            item.state = ApolloCompany.State.HELD
            item.reason = "An Apollo list member has no company identity for this saved candidate. A new search is required."
        elif pending_routes(run.scope, row).exists():
            item.state = ApolloCompany.State.EXCLUDED
            item.reason = "Company already has a saved offer route."
        elif problem := screening_problem(run, row, offer):
            record_decision(run, row, offer, *problem)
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
        item.save(update_fields=["state", "reason"])
    return batch


def check_identity(row):
    return Q(domain=row.domain) | Q(organization_id=row.organization_id)


def pending_routes(current_scope, row):
    return OfferRoute.objects.filter(verification__scope=current_scope).exclude(state=OfferRoute.State.CLOSED).filter(
        Q(verification__domain=row.domain) | Q(verification__organization_id=row.organization_id),
    )


def recover_check(check):
    if check.in_flight:
        check.in_flight = False
        check.result = signal_result("uncertain", reason="The prior TheirStack request ended without a stored response.")
        check.save(update_fields=["in_flight", "result"])
    return check.result


def check_for(run, item):
    row = unpack(item)
    checks = TechnologyCheck.objects.filter(scope=run.scope).filter(check_identity(row))
    dual = list(checks.filter(technology=DUAL_CHECK).select_related("source__page"))
    if len(dual) > 1:
        return TechnologyCheck(result=signal_result("uncertain", reason="Multiple prior checks match this identity."))
    if dual:
        recover_check(dual[0])
        return dual[0]

    legacy = list(checks.filter(technology__in=TECH_SLUGS).filter(Q(in_flight=True) | Q(result__isnull=False)))
    if legacy:
        if len({prior.organization_id for prior in legacy}) > 1:
            return TechnologyCheck(result=signal_result("uncertain", reason="Legacy checks identify different companies."))
        signals = {}
        matched_company = False
        missing_company = False
        for prior in legacy:
            result = recover_check(prior)
            status = result["status"]
            if status == "missing_company":
                missing_company = True
            if status in {"matched", "missing_technology"}:
                matched_company = True
                value = {"status": "detected", "source": result} if status == "matched" else {"status": "not_detected"}
                signals[prior.technology] = value if prior.technology not in signals else {"status": "unknown"}
        outcome = "found" if matched_company else "missing_company" if missing_company else "uncertain"
        return TechnologyCheck.objects.create(
            scope=run.scope, technology=DUAL_CHECK, domain=row.domain, organization_id=row.organization_id,
            source=item, result=signal_result(outcome, signals=signals),
        )
    return TechnologyCheck.objects.create(scope=run.scope, technology=DUAL_CHECK,
                                          domain=row.domain, organization_id=row.organization_id, source=item)


def destination_offer(source, result):
    signals = result.get("signals", {})
    other = Offer.PREBUILT if source == Offer.FIT else Offer.FIT
    source_state = signals.get(TECH[source][1], {}).get("status")
    if source_state == "detected":
        return source
    if source_state == "not_detected" and signals.get(TECH[other][1], {}).get("status") == "detected":
        return other
    return None


def crossover_facts(row, source, destination):
    if source == destination:
        return [], ""
    low, high = RANGES[destination]
    missing = []
    if type(row.employees) is not int:
        missing.append(f"Verify total company headcount is {low}–{high}.")
    elif not low <= row.employees <= high:
        return [], "Company headcount is outside the destination offer range"
    if destination == Offer.FIT:
        organization = row.payload.get("organization") or {}
        departments = row.payload.get("departmental_head_count") or organization.get("departmental_head_count")
        sales = departments.get("master_sales", departments.get("sales")) if isinstance(departments, dict) else None
        if type(sales) is not int:
            missing.append("Verify the entire Sales department has at least 50 people.")
        elif sales < 50:
            return [], "Sales department headcount is below 50"
    return missing, ""


def review_reason(result):
    status = result["status"]
    if status in {"uncertain", "missing_company"}:
        return result.get("reason") or RESULT_REASONS[status]
    if any(signal["status"] == "unknown" for signal in result.get("signals", {}).values()):
        return "Technology evidence is incomplete for offer routing"
    return RESULT_REASONS["missing_technology"]


def mark_item(item, state, reason):
    item.state = state
    item.reason = reason
    item.save(update_fields=["state", "reason"])


@transaction.atomic
def settle(run, item, check):
    guard(run, lock=True)
    serialize_intake()
    original = check.source or item
    source = original.page.offer
    row = unpack(original)

    def mark(state, reason):
        mark_item(original, state, reason)
        if original.pk != item.pk:
            mark_item(item, state, reason)

    if reason := local_exclusion(run, row):
        log_exclusion(run, row, reason)
        mark(state=ApolloCompany.State.EXCLUDED, reason=reason)
        return
    if pending_routes(run.scope, row).exists():
        mark(ApolloCompany.State.EXCLUDED, "Company already has a saved offer route.")
        return
    if check.pk and OfferRoute.objects.filter(verification=check).exists():
        mark(ApolloCompany.State.EXCLUDED, "TheirStack evidence already belongs to a screened company.")
        return
    result = check.result
    destination = destination_offer(source, result)
    missing, rejected = crossover_facts(row, source, destination) if destination else ([], "")
    if not destination:
        status, reason = Candidate.Status.REVIEW, review_reason(result)
    elif rejected:
        status, reason = Candidate.Status.REJECTED, rejected
    elif missing or totals(run)[destination] >= target(run, destination):
        state = OfferRoute.State.REVIEW if missing else OfferRoute.State.READY
        OfferRoute.objects.create(source=original, verification=check, destination=destination, state=state,
                                  evidence=result, missing_facts=missing)
        mark(ApolloCompany.State.ROUTED,
             "Awaiting manual company review." if missing else f"Saved for {Offer(destination).label}.")
        return
    else:
        status, reason = Candidate.Status.QUALIFIED, RESULT_REASONS["matched"]
    candidate = record_decision(run, row, destination or source, status, reason, result, source_offer=source)
    if check.pk and candidate:
        OfferRoute.objects.create(source=original, verification=check, destination=destination or source,
                                  state=OfferRoute.State.CLOSED, evidence=result, candidate=candidate)
    mark(ApolloCompany.State.SCREENED, reason)


@transaction.atomic
def settle_saved_route(run, route_id, listed, unidentified):
    guard(run, lock=True)
    serialize_intake()
    route = OfferRoute.objects.select_for_update(of=("self",)).select_related("source__page").get(pk=route_id)
    if route.state != OfferRoute.State.READY or totals(run)[route.destination] >= target(run, route.destination):
        return
    item = route.source
    row = unpack(item)
    existing = local_exclusion(run, row)
    if existing or listed or unidentified:
        reason = existing or (listed[0] if listed else "Could not confirm this saved company is outside Apollo company lists.")
        log_exclusion(run, row, reason)
        mark_item(item, ApolloCompany.State.EXCLUDED, reason)
    else:
        route.candidate = record_decision(
            run, row, route.destination, Candidate.Status.QUALIFIED, RESULT_REASONS["matched"],
            route.evidence, source_offer=item.page.offer,
        )
        mark_item(item, ApolloCompany.State.SCREENED, RESULT_REASONS["matched"])
    route.state = OfferRoute.State.CLOSED
    route.save(update_fields=["candidate", "state"])


class ReviewConflict(Exception):
    pass


@transaction.atomic
def decide_route(current_scope, route_id, decision, actor, at):
    serialize_intake()
    route = OfferRoute.objects.select_for_update(of=("self",)).select_related("source__page__run", "candidate").get(
        pk=route_id, verification__scope=current_scope,
    )
    status = Candidate.Status.QUALIFIED if decision == "qualify" else Candidate.Status.REJECTED
    if route.decided_at and route.candidate and route.candidate.status == status:
        return route
    if route.state != OfferRoute.State.REVIEW:
        raise ReviewConflict("This company is no longer pending manual review.")
    item = route.source
    row = unpack(item)
    run = item.page.run
    if reason := local_exclusion(run, row):
        raise ReviewConflict(reason)
    reason = "Qualified by manual company review" if decision == "qualify" else "Disqualified by manual company review"
    route.candidate = record_decision(
        run, row, route.destination, status, reason, route.evidence, source_offer=item.page.offer,
        manual_review={"decision": decision, "actor_id": str(actor.pk), "decided_at": at.isoformat(),
                       "facts": route.missing_facts},
    )
    route.state = OfferRoute.State.CLOSED
    route.decided_at = at
    route.decided_by = actor
    route.save(update_fields=["candidate", "state", "decided_at", "decided_by"])
    mark_item(item, ApolloCompany.State.SCREENED, reason)
    return route


def page_allowance(run, offer):
    budget = settings.SAAS_APOLLO_DAILY_PAGES if run.scope != "simulation" else MAX_PAGES
    spent = IntakeRun.objects.filter(scope=run.scope, day=run.day).aggregate(sum=Sum("apollo_pages"))["sum"] or 0
    prebuilt_ready = OfferRoute.objects.filter(
        verification__scope=run.scope, destination=Offer.PREBUILT, state=OfferRoute.State.READY,
    ).count()
    reserve = (offer == Offer.FIT and totals(run)[Offer.PREBUILT] + prebuilt_ready < target(run, Offer.PREBUILT)
               and not discovered(run, Offer.PREBUILT).exists()
               and (budget > 1 or not discovered(run, Offer.FIT).exists()))
    return budget - spent - int(reserve)


def process_offer(run, offer, apollo, verification, exclusions, list_ids):
    cursor = run.checkpoints.setdefault(offer, {"page": 1, "exhausted": False})
    expected = apollo.technology_uids[offer]
    ready = OfferRoute.objects.filter(verification__scope=run.scope, destination=offer, state=OfferRoute.State.READY)
    for route in ready.select_related("source__page").order_by("created_at", "pk").iterator():
        if totals(run)[offer] >= target(run, offer):
            break
        row = unpack(route.source)
        listed = exclusions.reasons(route.source, row)
        settle_saved_route(run, route.pk, listed, exclusions.unidentifiable_member(route.source, row))
    while (remaining := target(run, offer) - totals(run)[offer]) > 0:
        batch = collect_batch(run, offer, min(10, remaining), exclusions, expected)
        if not batch:
            if cursor["exhausted"]:
                return "Apollo search exhausted before reaching the qualification target."
            if cursor["page"] > MAX_PAGES or page_allowance(run, offer) <= 0:
                return "No Apollo search pages are available within this offer’s daily budget."
            fetch_page(run, offer, apollo, list_ids, cursor)
            continue
        phase(run, "theirstack")
        work = [(item, check_for(run, item)) for item in batch]
        pending = list({check.pk: check for _, check in work if check.result is None}.values())
        provider_error = None
        if pending:
            try:
                verification.submit(pending)
            except ProviderError as error:
                provider_error = error
            for _, check in work:
                if check.result is None:
                    check.refresh_from_db(fields=["result"])
        for item, check in work:
            if check.result is not None:
                settle(run, item, check)
        if provider_error:
            raise provider_error
    return ""


def sync_candidate(apollo, lists, candidate, at):
    if not candidate.organization_id or not candidate.domain:
        return "Company identity required before Apollo sync."
    if candidate.reason == "Company may match an existing CRM entry":
        return "Review the company identity before syncing to Apollo."
    account_id = apollo.account_id(candidate)
    if CandidateIdentity.objects.filter(scope=candidate.scope, key=f"account:{account_id}").exclude(
        candidate=candidate,
    ).exists():
        raise ProviderError("Apollo account is associated with another screened company.")
    if candidate.account_id != account_id:
        candidate.account_id = account_id
        candidate.save(update_fields=["account_id"])
    target = LISTS[candidate.status]
    memberships = apollo.memberships(account_id, lists)
    if target not in memberships:
        apollo.change_memberships(account_id, {target}, add=True)
        memberships = apollo.memberships(account_id, lists)
        if target not in memberships:
            raise ProviderError("Apollo has not confirmed the status list addition.")
    old = memberships - {target}
    if old:
        apollo.change_memberships(account_id, old, add=False)
        if apollo.memberships(account_id, lists) != {target}:
            raise ProviderError("Apollo has not confirmed the status list removal.")
    with transaction.atomic():
        CandidateIdentity.objects.get_or_create(
            scope=candidate.scope, key=f"account:{account_id}", defaults={"candidate": candidate},
        )
        candidate.synced_at = at
        candidate.sync_error = ""
        candidate.save(update_fields=["synced_at", "sync_error"])
    return ""


def syncable_candidates(run_scope):
    # Reviews that require human identity resolution stay visible without repeated writes.
    return Candidate.objects.filter(scope=run_scope, synced_at=None).exclude(organization_id="").exclude(domain="").exclude(
        reason__in=["Company identity could not be verified", "Company may match an existing CRM entry"],
    )


def sync_pending(apollo, run_scope, at):
    pending = syncable_candidates(run_scope).order_by("created_at")
    if not pending.exists():
        return
    lists = apollo.managed_lists()
    for candidate in pending.iterator(chunk_size=50):
        try:
            sync_candidate(apollo, lists, candidate, at)
        except ProviderError as error:
            candidate.sync_error = str(error)[:240]
            candidate.save(update_fields=["sync_error"])
            if error.status in {401, 403, 429}:
                raise


def execute(run, apollo, theirstack, clock, observe):
    if not current(run).update(state=IntakeRun.State.RUNNING, retry_at=None, problems={}):
        raise RunStopped
    run.problems = {}
    verification = Verification(run, theirstack, clock, observe)
    retries = []
    try:
        snapshot = company_list_snapshot(run, apollo)
    except ProviderError as error:
        snapshot = None
        run.problems["provider"] = str(error)
        if error.status not in {400, 401, 403, 422}:
            retries.append(clock() + (error.retry or RETRY))
    if snapshot is not None:
        exclusions = SavedCandidateExclusions(run, apollo, snapshot)
        list_ids = tuple(snapshot["company_lists"])
        for offer in OFFERS:
            guard(run)
            if totals(run)[offer] >= target(run, offer):
                continue
            try:
                problem = process_offer(run, offer, apollo, verification, exclusions, list_ids)
            except ProviderError as error:
                problem = str(error)
                if error.status not in {400, 401, 403, 422}:
                    retries.append(clock() + (error.retry or RETRY))
            if problem:
                run.problems[offer] = problem
                current(run).update(problems=run.problems)
        for offer, count in totals(run).items():
            if count >= target(run, offer):
                run.problems.pop(offer, None)
        guard(run)
        phase(run, "apollo_sync")
        apollo.request_kind = "apollo_sync"
        try:
            sync_pending(apollo, run.scope, clock())
        except ProviderError as error:
            run.problems["sync"] = str(error)
    restart = min(retries, default=None)
    complete = all(count >= target(run, offer) for offer, count in totals(run).items())
    if not current(run).update(
        state=IntakeRun.State.COMPLETE if complete else IntakeRun.State.INCOMPLETE,
        retry_at=restart if restart and run_day(restart) == run.day else None, problems=run.problems, phase="",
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
        if not run:
            latest = runs.filter(day=run_day(at)).order_by("-number").first()
            if not latest or latest.cancelled_at or not latest.retry_at or latest.retry_at > at:
                return
            run = latest
        observe = RequestObserver(run)
        try:
            apollo, theirstack = adapters or providers()
            apollo.observe = observe
            execute(run, apollo, theirstack, clock, observe)
        except ProviderError as error:
            current(run).update(state=IntakeRun.State.INCOMPLETE, phase="", retry_at=None,
                                problems={**run.problems, "provider": str(error)})
        except RunStopped:
            pass
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [lock])
