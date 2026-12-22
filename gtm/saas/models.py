from uuid import uuid4

from django.conf import settings
from django.db import models
from django.db.models import Q

from gtm.models import Company, Offer, Record


class IntakeRun(Record):
    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        COMPLETE = "complete", "Complete"
        INCOMPLETE = "incomplete", "Incomplete"

    scope = models.CharField(max_length=80)
    day = models.DateField()
    number = models.PositiveIntegerField(default=1)
    generation = models.UUIDField(default=uuid4, editable=False)
    state = models.CharField(max_length=12, choices=State, default=State.QUEUED)
    scheduled = models.BooleanField(default=False)
    targets = models.JSONField(default=dict)
    checkpoints = models.JSONField(default=dict)
    list_snapshot = models.JSONField(null=True)
    phase = models.CharField(max_length=32, blank=True)
    cancelled_at = models.DateTimeField(null=True)
    problems = models.JSONField(default=dict)
    retry_at = models.DateTimeField(null=True)
    apollo_pages = models.PositiveIntegerField(default=0)
    theirstack_slot = models.PositiveSmallIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["scope", "day", "number"], name="saas_run_number_per_day"),
            models.UniqueConstraint(fields=["scope"], condition=Q(state__in=["queued", "running"]),
                                    name="saas_one_active_run_per_scope"),
        ]


class ApolloPage(Record):
    run = models.ForeignKey(IntakeRun, models.PROTECT, related_name="discovery_pages")
    offer = models.CharField(max_length=12, choices=Offer)
    number = models.PositiveIntegerField()
    has_more = models.BooleanField(default=False)
    filters = models.JSONField(default=dict)
    problem = models.CharField(max_length=320, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "offer", "number"], name="saas_discovery_page")]


class ApolloCompany(Record):
    class State(models.TextChoices):
        WAITING = "waiting", "Waiting"
        SCREENED = "screened", "Screened"
        EXCLUDED = "excluded", "Excluded"
        HELD = "held", "Held"
        ROUTED = "routed", "Routed"

    page = models.ForeignKey(ApolloPage, models.PROTECT, related_name="companies")
    position = models.PositiveSmallIntegerField()
    company = models.JSONField()
    payload = models.JSONField()
    state = models.CharField(max_length=12, choices=State, default=State.WAITING)
    reason = models.CharField(max_length=320, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "position"], name="saas_discovery_row_position")]


class ProviderRequest(Record):
    run = models.ForeignKey(IntakeRun, models.PROTECT, related_name="requests")
    kind = models.CharField(max_length=20)
    retry = models.BooleanField(default=False)
    provider_credits = models.PositiveIntegerField(null=True)
    estimated_credits = models.PositiveIntegerField(null=True)


class TechnologyCheck(Record):
    scope = models.CharField(max_length=80)
    organization_id = models.CharField(max_length=120)
    domain = models.CharField(max_length=253)
    technology = models.CharField(max_length=60)
    source = models.ForeignKey(ApolloCompany, models.PROTECT, null=True, related_name="technology_checks")
    in_flight = models.BooleanField(default=False)
    result = models.JSONField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["scope", "organization_id", "technology"], name="saas_check_org_tech"),
            models.UniqueConstraint(fields=["scope", "domain", "technology"], name="saas_check_domain_tech"),
        ]


class Candidate(Record):
    class Status(models.TextChoices):
        QUALIFIED = "qualified", "Qualified"
        REJECTED = "rejected", "Rejected"
        REVIEW = "review", "Needs more info"

    run = models.ForeignKey(IntakeRun, models.PROTECT, related_name="candidates")
    scope = models.CharField(max_length=80)
    offer = models.CharField(max_length=12, choices=Offer)
    name = models.CharField(max_length=240)
    domain = models.CharField(max_length=253, blank=True)
    organization_id = models.CharField(max_length=120, blank=True)
    account_id = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=12, choices=Status)
    reason = models.CharField(max_length=320)
    evidence = models.JSONField(default=dict)
    manual = models.BooleanField(default=False)
    company = models.OneToOneField(Company, models.PROTECT, null=True)
    synced_at = models.DateTimeField(null=True)
    sync_error = models.CharField(max_length=240, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(status="qualified", company__isnull=False)
                | Q(status__in=["review", "rejected"], company__isnull=True),
                name="saas_only_qualified_has_crm_company",
            ),
        ]


class CandidateIdentity(models.Model):
    scope = models.CharField(max_length=80)
    key = models.CharField(max_length=270)
    candidate = models.ForeignKey(Candidate, models.PROTECT, related_name="identities")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope", "key"], name="saas_unique_candidate_alias")]


class OfferRoute(Record):
    class State(models.TextChoices):
        READY = "ready", "Ready for destination offer"
        REVIEW = "review", "Manual company review"
        CLOSED = "closed", "Closed"

    source = models.OneToOneField(ApolloCompany, models.PROTECT, related_name="offer_route")
    verification = models.OneToOneField(TechnologyCheck, models.PROTECT, related_name="offer_route")
    destination = models.CharField(max_length=12, choices=Offer)
    state = models.CharField(max_length=12, choices=State)
    evidence = models.JSONField()
    missing_facts = models.JSONField(default=list)
    candidate = models.OneToOneField(Candidate, models.PROTECT, null=True)
    decided_at = models.DateTimeField(null=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, null=True)


class Exclusion(Record):
    run = models.ForeignKey(IntakeRun, models.PROTECT, related_name="exclusions")
    identity = models.CharField(max_length=270)
    name = models.CharField(max_length=240)
    reason = models.CharField(max_length=320)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "identity", "reason"], name="saas_unique_exclusion")]


class AccountUsage(models.Model):
    scope = models.CharField(max_length=80)
    slot = models.PositiveSmallIntegerField()
    month = models.DateField()
    credits = models.PositiveIntegerField(default=0)
    cooldown_until = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope", "slot", "month"], name="saas_account_month")]


class SimulatedCompany(Record):
    organization_id = models.CharField(max_length=120, unique=True)
    domain = models.CharField(max_length=253, unique=True)
    account_id = models.CharField(max_length=120, null=True, unique=True)
    name = models.CharField(max_length=240)
    country = models.CharField(max_length=2)
    employees = models.PositiveIntegerField()
    sales = models.PositiveIntegerField()
    apollo_technologies = models.JSONField(default=list)
    theirstack_technologies = models.JSONField(null=True)
    lists = models.JSONField(default=list)
