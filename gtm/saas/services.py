import re
from collections import defaultdict
from dataclasses import asdict
from datetime import time, timedelta, timezone
from hashlib import sha256

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils.timezone import now

from gtm.crm.intake import register_company_lead
from gtm.crm.models import Campaign, Prospect
from gtm.intake import digest, serialize_intake
from gtm.models import Company, CompanyAlias, Evidence, Offer, OfferAssignment, Screening, SourceRun, Suppression

from .models import AccountUsage, Candidate, CandidateIdentity, Exclusion, IntakeRun
from .providers import LISTS, RANGES, TECH, CompanyRow, ProviderError, providers, scope

CET = timezone(timedelta(hours=1))
OFFERS = (Offer.FIT, Offer.PREBUILT)
TARGET = 10
RETRY = timedelta(minutes=5)
LOOKUP_COST = 3
MAX_PAGES = 500
SCREEN_VERSION = "apollo-saas-1"


def run_day(at):
    return at.astimezone(CET).date()


@transaction.atomic
def enqueue(at, *, manual=False):
    local = at.astimezone(CET)
    if not manual and (not settings.SAAS_SCHEDULE or local.weekday() > 4 or local.time() < time(10)):
        return None
    current_scope = scope()
    last_slot = (IntakeRun.objects.filter(scope=current_scope, day__lt=local.date()).order_by("-day")
                 .values_list("theirstack_slot", flat=True).first() or 1)
    run, created = IntakeRun.objects.select_for_update().get_or_create(
        scope=current_scope, day=local.date(), defaults={"theirstack_slot": last_slot},
    )
    if manual and not created and run.state == IntakeRun.State.INCOMPLETE:
        # A new request can pick up results newly available in an exhausted search.
        for cursor in run.checkpoints.values():
            if cursor["exhausted"] and not cursor["rows"]:
                cursor["page"] = 1
                cursor["exhausted"] = False
                cursor.pop("domains", None)
        run.state = IntakeRun.State.QUEUED
        run.retry_at = None
        run.save(update_fields=["checkpoints", "state", "retry_at"])
    return run


def totals(run):
    return {offer: run.candidates.filter(offer=offer, status=Candidate.Status.QUALIFIED).count() for offer in OFFERS}


def exclusion(run, row, reason):
    return Exclusion(run=run, identity=identity(row), reason=reason[:320],
                     name=row.name or row.domain or "Unknown company")


def log_exclusion(run, row, reason):
    Exclusion.objects.bulk_create([exclusion(run, row, reason)], ignore_conflicts=True)


def identity(row):
    return next(iter(row.identities), "row:" + digest(asdict(row)))


def provider_exclusions(run, apollo):
    reasons = defaultdict(set)
    managed_memberships = defaultdict(set)
    logs = []

    def add_log(row, reason):
        logs.append(exclusion(run, row, reason))
        if len(logs) >= 500:
            Exclusion.objects.bulk_create(logs, ignore_conflicts=True)
            logs.clear()

    for name, row in apollo.all_list_members():
        # Contacts without an identifiable employer cannot be resolved from a People list.
        if not row.identities:
            continue
        if name in LISTS.values() and row.account_id:
            managed_memberships[row.account_id].add(name)
        reason = f"On Apollo list {name}"
        for key in row.identities:
            reasons[key].add(reason)
        add_log(row, reason)
    previously = Candidate.objects.filter(scope=run.scope)
    stale = [pk for pk, account_id, status in previously.exclude(synced_at=None).values_list(
        "pk", "account_id", "status",
    ) if managed_memberships[account_id] != {LISTS[status]}]
    if stale:
        previously.filter(pk__in=stale).update(synced_at=None)
    for key, status, name in CandidateIdentity.objects.filter(scope=run.scope).values_list(
        "key", "candidate__status", "candidate__name",
    ).iterator():
        reason = f"Previously screened · {Candidate.Status(status).label}"
        reasons[key].add(reason)
        if key.startswith("domain:"):
            add_log(CompanyRow(name, key.split(":", 1)[1]), reason)
    Exclusion.objects.bulk_create(logs, ignore_conflicts=True)
    return reasons


def remote_reasons(row, exclusions):
    return sorted({reason for key in row.identities for reason in exclusions.get(key, ())})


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
def record_decision(run, row, offer, status, reason, technology=None):
    serialize_intake()
    existing = local_exclusion(run, row)
    if existing:
        log_exclusion(run, row, existing)
        return
    evidence = {"apollo": asdict(row), "technology": technology,
                "apollo_filter": TECH[offer][0], "sales_department_minimum": 50 if offer == Offer.FIT else None}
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
            excerpt=f"Apollo search and TheirStack verified {row.name} for {Offer(offer).label}.",
        )
        checks = {
            "apollo": "Company passed the Apollo search filters",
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
            campaign_ref=campaign, date_added=run.day,
            employee_count=row.employees if type(row.employees) is int else None,
            software=TECH[offer][0],
        )
    candidate = Candidate.objects.create(
        run=run, scope=run.scope, offer=offer, name=row.name or row.domain or "Unknown company",
        domain=row.domain, organization_id=row.organization_id, account_id=row.account_id,
        status=status, reason=reason, evidence=evidence, company=company,
    )
    keys = row.identities or (identity(row),)
    CandidateIdentity.objects.bulk_create([CandidateIdentity(scope=run.scope, key=key, candidate=candidate) for key in keys])


def next_month(at):
    return (at.replace(day=28) + timedelta(days=4)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def reserve_usage(usage):
    with transaction.atomic():
        locked = AccountUsage.objects.select_for_update().get(pk=usage.pk)
        locked.credits += LOOKUP_COST
        locked.save(update_fields=["credits"])


class Verification:
    def __init__(self, run, provider, clock):
        self.run = run
        self.provider = provider
        self.clock = clock
        self.slot = run.theirstack_slot - 1

    def lookup(self, domain, technology):
        at = self.clock()
        month = at.date().replace(day=1)
        retry_dates = []
        for step in range(len(self.provider.credits)):
            index = (self.slot + step) % len(self.provider.credits)
            usage, _ = AccountUsage.objects.get_or_create(scope=self.run.scope, slot=index + 1, month=month)
            if usage.credits + LOOKUP_COST > self.provider.credits[index]:
                retry_dates.append(next_month(at))
                continue
            if usage.cooldown_until and usage.cooldown_until > at:
                retry_dates.append(usage.cooldown_until)
                continue
            reserve_usage(usage)
            try:
                result = self.provider.lookup(index + 1, domain, technology)
            except ProviderError as error:
                if error.status not in {402, 429}:
                    raise
                usage.cooldown_until = next_month(at) if error.status == 402 else at + (error.retry or RETRY)
                usage.save(update_fields=["cooldown_until"])
                AccountUsage.objects.filter(pk=usage.pk).update(credits=usage.credits)
                retry_dates.append(usage.cooldown_until)
                continue
            self.slot = index
            if self.run.theirstack_slot != index + 1:
                self.run.theirstack_slot = index + 1
                self.run.save(update_fields=["theirstack_slot"])
            if result is None:
                AccountUsage.objects.filter(pk=usage.pk).update(credits=usage.credits)
            return result
        raise ProviderError("All four TheirStack accounts are temporarily unavailable or out of credits.",
                            retry=min(retry_dates) - at)


def screen_row(run, row, offer, exclusions, verification):
    existing = local_exclusion(run, row)
    excluded = remote_reasons(row, exclusions)
    if existing or excluded:
        for reason in ([existing] if existing else []) + excluded:
            log_exclusion(run, row, reason)
        return
    problem = screening_problem(run, row, offer)
    if problem:
        record_decision(run, row, offer, *problem)
        return
    technology = verification.lookup(row.domain, TECH[offer][1])
    if technology:
        record_decision(run, row, offer, Candidate.Status.QUALIFIED, "Apollo and TheirStack matched", technology)
    else:
        exists = verification.lookup(row.domain, None)
        record_decision(run, row, offer, Candidate.Status.REVIEW,
                        "Technology not found in TheirStack" if exists else "Company not found in TheirStack")


def process_offer(run, offer, apollo, verification, exclusions):
    cursor = run.checkpoints.setdefault(offer, {"page": 1, "rows": [], "exhausted": False})
    if "domains" not in cursor:
        cursor["domains"] = sorted(key.split(":", 1)[1] for key in exclusions if key.startswith("domain:"))
    while run.candidates.filter(offer=offer, status=Candidate.Status.QUALIFIED).count() < TARGET:
        if not cursor["rows"]:
            if cursor["exhausted"]:
                return "Apollo search exhausted before reaching 10 qualifications."
            budget = settings.SAAS_APOLLO_DAILY_PAGES if run.scope != "simulation" else MAX_PAGES
            if cursor["page"] > MAX_PAGES or run.apollo_pages >= budget:
                return "Apollo search page budget exhausted for the day."
            run.apollo_pages += 1
            run.save(update_fields=["apollo_pages", "checkpoints"])
            rows, more = apollo.search(offer, cursor["domains"], cursor["page"])
            cursor["page"] += 1
            cursor["rows"] = [asdict(row) for row in rows]
            cursor["exhausted"] = not more
            run.save(update_fields=["checkpoints"])
            continue
        screen_row(run, CompanyRow(**cursor["rows"][0]), offer, exclusions, verification)
        cursor["rows"].pop(0)
        run.save(update_fields=["checkpoints"])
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


def execute(run, apollo, theirstack, clock):
    run.state = IntakeRun.State.RUNNING
    run.retry_at = None
    run.problems = {}
    run.save(update_fields=["state", "retry_at", "problems"])
    verification = Verification(run, theirstack, clock)
    retries = []
    for offer in OFFERS:
        if totals(run)[offer] == TARGET:
            continue
        try:
            exclusions = provider_exclusions(run, apollo)
            problem = process_offer(run, offer, apollo, verification, exclusions)
        except ProviderError as error:
            problem = str(error)
            if error.status not in {400, 401, 403, 422}:
                retries.append(clock() + (error.retry or RETRY))
        if problem:
            run.problems[offer] = problem
            run.save(update_fields=["problems"])
    if retries:
        restart = min(retries)
        if run_day(restart) == run.day:
            run.retry_at = restart
    run.state = IntakeRun.State.COMPLETE if all(count == TARGET for count in totals(run).values()) else IntakeRun.State.INCOMPLETE
    run.save(update_fields=["state", "retry_at", "problems"])


def drain(at=None, *, adapters=None, clock=now):
    at = at or clock()
    enqueue(at)
    current_scope = scope()
    lock = int.from_bytes(sha256(f"saas-intake:{current_scope}".encode()).digest()[:8], "big", signed=True)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [lock])
        if not cursor.fetchone()[0]:
            return
    try:
        run = IntakeRun.objects.filter(scope=current_scope, day=run_day(at)).filter(
            Q(state__in=[IntakeRun.State.QUEUED, IntakeRun.State.RUNNING])
            | Q(state=IntakeRun.State.INCOMPLETE, retry_at__lte=at),
        ).first()
        pending = syncable_candidates(current_scope).exists()
        if not run and not pending:
            return
        try:
            apollo, theirstack = adapters or providers()
            if run:
                execute(run, apollo, theirstack, clock)
            sync_pending(apollo, current_scope, clock())
            today = run or IntakeRun.objects.filter(scope=current_scope, day=run_day(at)).first()
            if today and "sync" in today.problems:
                today.problems.pop("sync")
                today.save(update_fields=["problems"])
        except ProviderError as error:
            today = run or IntakeRun.objects.filter(scope=current_scope, day=run_day(at)).first()
            if today:
                if run and run.state in {IntakeRun.State.QUEUED, IntakeRun.State.RUNNING}:
                    today.state = IntakeRun.State.INCOMPLETE
                    today.problems["provider"] = str(error)
                    today.save(update_fields=["state", "problems"])
                else:
                    today.problems["sync"] = str(error)
                    today.save(update_fields=["problems"])
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_unlock(%s)", [lock])
