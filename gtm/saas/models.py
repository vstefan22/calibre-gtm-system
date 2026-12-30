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
    start_key = models.UUIDField(null=True, unique=True)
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
    scheduled_pages_at_takeover = models.PositiveIntegerField(null=True)
    theirstack_slot = models.PositiveSmallIntegerField(default=1)

    @property
    def uses_daily_budget(self):
        return self.scheduled and self.scheduled_pages_at_takeover is None

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["scope", "day", "number"], name="saas_run_number_per_day"),
            models.UniqueConstraint(
                fields=["scope"], condition=Q(state__in=["queued", "running"]), name="saas_one_active_run_per_scope"
            ),
        ]


class ApolloPage(Record):
    run = models.ForeignKey(IntakeRun, models.PROTECT, related_name="discovery_pages")
    offer = models.CharField(max_length=12, choices=Offer)
    number = models.PositiveIntegerField()
    request = models.OneToOneField("ProviderRequest", models.PROTECT, null=True, related_name="discovery")
    has_more = models.BooleanField(default=False)
    filters = models.JSONField(default=dict)
    problem = models.CharField(max_length=320, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "offer", "number"], name="saas_discovery_page")]


class ApolloCompany(Record):
    class State(models.TextChoices):
        WAITING = "waiting", "Waiting"
        OWNERSHIP = "ownership", "Ownership review"
        SCREENED = "screened", "Screened"
        EXCLUDED = "excluded", "Excluded"
        HELD = "held", "Held"
        ROUTED = "routed", "Routed"

    page = models.ForeignKey(ApolloPage, models.PROTECT, related_name="companies")
    processed_run = models.ForeignKey(IntakeRun, models.PROTECT, null=True)
    decision = models.ForeignKey("Candidate", models.PROTECT, null=True)
    position = models.PositiveSmallIntegerField()
    company = models.JSONField()
    payload = models.JSONField()
    state = models.CharField(max_length=12, choices=State, default=State.WAITING)
    reason = models.CharField(max_length=320, blank=True)

    class Meta:
        indexes = [models.Index(fields=["page", "position"], condition=Q(state="waiting"), name="saas_waiting_rows")]
        constraints = [models.UniqueConstraint(fields=["page", "position"], name="saas_discovery_row_position")]


class ProviderRequest(Record):
    run = models.ForeignKey(IntakeRun, models.PROTECT, related_name="requests")
    sync_batch = models.ForeignKey("SyncBatch", models.PROTECT, null=True)
    operation = models.CharField(max_length=120, blank=True)
    outcome = models.CharField(max_length=24, default="legacy")
    reserved = models.PositiveIntegerField(default=0)
    slot = models.PositiveSmallIntegerField(null=True)
    completed_at = models.DateTimeField(null=True)
    kind = models.CharField(max_length=20)
    retry = models.BooleanField(default=False)
    provider_credits = models.PositiveIntegerField(null=True)
    estimated_credits = models.PositiveIntegerField(null=True)


class TheirStackResponse(models.Model):
    request = models.OneToOneField(ProviderRequest, models.CASCADE, primary_key=True, related_name="theirstack_response")
    captured_at = models.DateTimeField(auto_now_add=True)
    filters = models.JSONField()
    status = models.PositiveSmallIntegerField()
    body = models.BinaryField()
    truncated = models.BooleanField()
    redacted = models.BooleanField()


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
    sync_state = models.CharField(max_length=24, default="pending", db_index=True)
    sync_version = models.PositiveIntegerField(default=1)
    reconcile_key = models.UUIDField(null=True, unique=True)
    sync_attempts = models.PositiveIntegerField(default=0)
    next_sync = models.DateTimeField(null=True)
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
        PAIR = "pair", "Awaiting balanced pair"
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
    account_ref = models.CharField(max_length=80, blank=True)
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


class VerificationMember(Record):
    request = models.ForeignKey(ProviderRequest, models.PROTECT, related_name="members")
    verification = models.ForeignKey(TechnologyCheck, models.PROTECT, related_name="attempts")
    position = models.PositiveSmallIntegerField()
    outcome = models.CharField(max_length=32, default="dispatching")
    result = models.JSONField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["request", "verification"], name="saas_attempt_member"),
            models.UniqueConstraint(fields=["request", "position"], name="saas_attempt_position"),
        ]


class SyncBatch(Record):
    run = models.ForeignKey(IntakeRun, models.PROTECT)
    completed_at = models.DateTimeField(null=True)


class SyncMember(Record):
    batch = models.ForeignKey(SyncBatch, models.PROTECT, related_name="members")
    candidate = models.ForeignKey(Candidate, models.PROTECT, related_name="sync_history")
    desired = models.CharField(max_length=20)
    version = models.PositiveIntegerField()
    outcome = models.CharField(max_length=24, default="dispatching")
    reason = models.CharField(max_length=320, blank=True)
    observed = models.JSONField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["batch", "candidate"], name="saas_sync_member")]


class OwnershipCheck(Record):
    scope = models.CharField(max_length=80)
    mode = models.CharField(max_length=16)
    identity = models.CharField(max_length=64)
    claim = models.JSONField()
    rule = models.CharField(max_length=32)
    state = models.CharField(max_length=32, default="queued", db_index=True)
    version = models.PositiveIntegerField(default=1)
    cycle = models.PositiveIntegerField(default=1)
    relationship = models.CharField(max_length=48, blank=True)
    finding = models.CharField(max_length=32, blank=True)
    reason = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    lease = models.UUIDField(null=True)
    due = models.DateTimeField(null=True)
    expires = models.DateTimeField(null=True)
    candidate = models.ForeignKey(Candidate, models.PROTECT, null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope", "mode", "identity", "rule"], name="ownership_identity")]


class OwnershipObservation(Record):
    investigation = models.ForeignKey(OwnershipCheck, models.PROTECT, related_name="observations")
    source = models.ForeignKey(ApolloCompany, models.PROTECT, related_name="ownership")
    original_state = models.CharField(max_length=20)
    original_reason = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["investigation","source"], name="ownership_source")]


class OwnershipRequest(Record):
    investigation = models.ForeignKey(OwnershipCheck, models.PROTECT, related_name="requests")
    cycle = models.PositiveIntegerField()
    source = models.CharField(max_length=24)
    url = models.TextField()
    status = models.PositiveSmallIntegerField(null=True)
    duration_ms = models.PositiveIntegerField(default=0)
    digest = models.CharField(max_length=64, blank=True)
    cached = models.BooleanField(default=False)
    error = models.TextField(blank=True)


class OwnershipEvidence(Record):
    investigation = models.ForeignKey(OwnershipCheck, models.PROTECT, related_name="evidence")
    cycle = models.PositiveIntegerField()
    source = models.CharField(max_length=24)
    url = models.TextField()
    excerpt = models.TextField()
    kind = models.CharField(max_length=48)
    effective = models.CharField(max_length=64, blank=True)


class OwnershipReview(Record):
    investigation = models.ForeignKey(OwnershipCheck, models.PROTECT, related_name="reviews")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    key = models.UUIDField(unique=True)
    action = models.CharField(max_length=24)
    note = models.TextField()
    previous = models.JSONField()
    parent = models.CharField(max_length=240, blank=True)
    domain = models.CharField(max_length=253, blank=True)


class OwnershipSourceCache(models.Model):
    key = models.CharField(primary_key=True,max_length=64)
    expires = models.DateTimeField(db_index=True)
    body = models.BinaryField()
