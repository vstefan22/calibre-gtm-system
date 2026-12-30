import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class Record(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class WorkspacePreference(models.Model):
    DEFAULT_FOLLOW_UP_DAYS = 3
    MAX_FOLLOW_UP_DAYS = 365

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    follow_up_days = models.PositiveSmallIntegerField(
        default=DEFAULT_FOLLOW_UP_DAYS,
        validators=[MinValueValidator(1), MaxValueValidator(MAX_FOLLOW_UP_DAYS)],
    )

    class Meta:
        constraints = [models.CheckConstraint(
            condition=Q(follow_up_days__range=(1, 365)), name="gtm_workspace_follow_up_days_range",
        )]


class Offer(models.TextChoices):
    FIT = "fit", "Free Fit Check"
    PREBUILT = "prebuilt", "Prebuilt shortlist"
    DRUPAL = "drupal", "Drupal 7 migration"
    RESCUE = "rescue", "Software Rescue"


class Company(Record):
    identity_key = models.CharField(max_length=120, unique=True)
    name = models.CharField(max_length=160)
    domain = models.CharField(max_length=253)
    country = models.CharField(max_length=2, blank=True)
    hq_verified = models.BooleanField(default=False)


class CompanyAlias(Record):
    key = models.CharField(max_length=253, unique=True)
    company = models.ForeignKey(Company, models.PROTECT, related_name="aliases")


class SourceRun(Record):
    key = models.CharField(max_length=80, unique=True)
    source = models.CharField(max_length=80)
    content_hash = models.CharField(max_length=64)
    row_count = models.PositiveIntegerField()


class Evidence(Record):
    company = models.ForeignKey(Company, models.PROTECT, related_name="evidence")
    source_run = models.ForeignKey(SourceRun, models.PROTECT)
    url = models.URLField(max_length=500)
    observed_at = models.DateTimeField()
    facts = models.JSONField()
    excerpt = models.TextField()
    content_hash = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "content_hash"], name="unique_evidence_content"),
        ]


class Screening(Record):
    class Result(models.TextChoices):
        PASS = "pass", "Pass"
        FAIL = "fail", "Rejected"
        UNKNOWN = "unknown", "Needs evidence"
        CONFLICT = "conflict", "Conflict"

    company = models.ForeignKey(Company, models.PROTECT, related_name="screenings")
    evidence = models.ForeignKey(Evidence, models.PROTECT)
    version = models.CharField(max_length=32)
    input_hash = models.CharField(max_length=64)
    reason = models.CharField(max_length=24)
    round = models.PositiveIntegerField(default=0)
    results = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company", "version", "input_hash", "reason", "round"], name="unique_screen_input",
            ),
        ]

    @property
    def current_results(self):
        return {code: result for code, result in self.results.items() if code in Offer.values}


class ExperimentPair(Record):
    pass


class OfferAssignment(Record):
    company = models.OneToOneField(Company, models.PROTECT, related_name="assignment")
    screening = models.ForeignKey(Screening, models.PROTECT)
    offer = models.CharField(max_length=12, choices=Offer)
    pair = models.ForeignKey(ExperimentPair, models.PROTECT, null=True)
    reason = models.CharField(max_length=120)
    campaign_version = models.CharField(max_length=24, default="synthetic-v1")

    def get_offer_display(self):
        return dict(Offer.choices).get(self.offer, "Retired offer")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["pair", "offer"], name="unique_offer_in_pair"),
            models.CheckConstraint(
                condition=Q(pair__isnull=True) | Q(offer__in=[Offer.FIT, Offer.PREBUILT]),
                name="pair_contains_saas_offers",
            ),
        ]


class Contact(Record):
    person_key = models.CharField(max_length=120, unique=True)
    name = models.CharField(max_length=120)
    apollo_id = models.CharField(max_length=120, unique=True, null=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    linkedin = models.URLField(blank=True)
    timezone = models.CharField(max_length=64)


class RosterSlot(Record):
    company = models.ForeignKey(Company, models.PROTECT, related_name="roster")
    contact = models.ForeignKey(Contact, models.PROTECT)
    rank = models.PositiveSmallIntegerField()
    executive = models.BooleanField(default=False)
    role = models.CharField(max_length=120)
    verified_at = models.DateTimeField()
    source_url = models.URLField()
    ended_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "rank"], condition=Q(ended_at__isnull=True), name="current_rank"),
            models.UniqueConstraint(
                fields=["company", "contact"], condition=Q(ended_at__isnull=True), name="current_distinct_person",
            ),
            models.CheckConstraint(condition=Q(rank__range=(1, 3)), name="pilot_roster_rank"),
        ]


class Suppression(Record):
    scope = models.CharField(max_length=12, choices=[
        ("company", "Company"), ("person", "Person"), ("address", "Address"),
    ])
    key = models.CharField(max_length=254)
    channel = models.CharField(max_length=12, default="all")
    reason = models.CharField(max_length=160)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope", "key", "channel"], name="unique_suppression")]


class Hold(Record):
    company = models.ForeignKey(Company, models.PROTECT, related_name="holds")
    reason = models.CharField(max_length=160)
    until = models.DateTimeField(null=True)
    released_at = models.DateTimeField(null=True)


class Enrollment(Record):
    class State(models.TextChoices):
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Enrolled · timing pending"
        SCHEDULED = "scheduled", "Scheduled"
        STOPPING = "stopping", "Remote stop pending"
        STOPPED = "stopped", "Stopped"
        FINISHED = "finished", "Finished"

    company = models.ForeignKey(Company, models.PROTECT)
    assignment = models.ForeignKey(OfferAssignment, models.PROTECT)
    slot = models.ForeignKey(RosterSlot, models.PROTECT)
    round = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=12, choices=State, default=State.PENDING)
    remote_id = models.CharField(max_length=120, unique=True, null=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "slot", "round"], name="unique_cadence_round"),
            models.UniqueConstraint(
                fields=["company"], condition=Q(state__in=["pending", "active", "scheduled", "stopping"]),
                name="one_unresolved_enrollment",
            ),
        ]


class Message(Record):
    provider_id = models.CharField(max_length=120, unique=True)
    enrollment = models.ForeignKey(Enrollment, models.PROTECT, related_name="messages")
    step = models.PositiveSmallIntegerField()
    sent_at = models.DateTimeField(null=True)
    revision = models.PositiveIntegerField()


class TouchEvent(Record):
    key = models.CharField(max_length=190, unique=True)
    company = models.ForeignKey(Company, models.PROTECT, related_name="events")
    contact = models.ForeignKey(Contact, models.PROTECT)
    kind = models.CharField(max_length=32)
    occurred_at = models.DateTimeField()
    message = models.ForeignKey(Message, models.PROTECT, null=True)
    details = models.JSONField(default=dict)


class WorkItem(Record):
    class State(models.TextChoices):
        PENDING = "pending", "Remote task pending"
        READY = "ready", "Ready"
        STARTED = "started", "Started"
        HELD = "held", "Held"
        DONE = "done", "Outcome saved"
        REMOTE_DONE = "remote_done", "Completed in Apollo · outcome unknown"
        REMOVED = "removed", "Removed in Apollo"

    attempt = models.PositiveSmallIntegerField(default=1)
    message = models.ForeignKey(Message, models.PROTECT, related_name="work")
    channel = models.CharField(max_length=12, choices=[("call", "Call"), ("linkedin", "LinkedIn")])
    due_at = models.DateTimeField()
    state = models.CharField(max_length=12, choices=State, default=State.PENDING)
    reason = models.CharField(max_length=160, blank=True)
    remote_id = models.CharField(max_length=120, unique=True, null=True)
    outcome = models.CharField(max_length=24, blank=True)
    completed_at = models.DateTimeField(null=True)
    follow_up_at = models.DateTimeField(null=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["message", "channel", "attempt"], name="unique_message_attempt")]


class OutboxAction(Record):
    class State(models.TextChoices):
        QUEUED = "queued", "Queued"
        DISPATCHING = "dispatching", "Dispatching"
        UNCERTAIN = "uncertain", "Uncertain"
        CONFIRMED = "confirmed", "Confirmed"
        CANCELED = "canceled", "Canceled"

    key = models.CharField(max_length=190, unique=True)
    operation = models.CharField(max_length=24)
    enrollment = models.ForeignKey(Enrollment, models.PROTECT, null=True)
    scoped_company = models.ForeignKey(Company, models.PROTECT, null=True)
    contact = models.ForeignKey(Contact, models.PROTECT, null=True)
    payload = models.JSONField(default=dict)
    work = models.ForeignKey(WorkItem, models.PROTECT, null=True)
    state = models.CharField(max_length=12, choices=State, default=State.QUEUED)
    lease_until = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    remote_id = models.CharField(max_length=120, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(operation="update_contact", enrollment__isnull=True, work__isnull=True,
                      scoped_company__isnull=False, contact__isnull=False)
                    | (~Q(operation="update_contact") & Q(enrollment__isnull=False, scoped_company__isnull=True,
                                                         contact__isnull=True))
                ),
                name="outbox_scope_matches_operation",
            ),
        ]


class SimulatedApolloWrite(Record):
    operation_key = models.CharField(max_length=190, unique=True)
    operation = models.CharField(max_length=24)
    remote_id = models.CharField(max_length=120)
    visible = models.BooleanField(default=True)
    status = models.CharField(max_length=16)


class SimulatedApolloUpdate(Record):
    provider_id = models.CharField(max_length=120)
    enrollment = models.ForeignKey(Enrollment, models.PROTECT)
    revision = models.PositiveIntegerField()
    step = models.PositiveSmallIntegerField(default=1)
    kind = models.CharField(max_length=24)
    occurred_at = models.DateTimeField()
    processed_at = models.DateTimeField(null=True)
    details = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider_id", "revision"], name="unique_message_revision"),
        ]


class FeedCoverage(models.Model):
    feed = models.CharField(max_length=24, primary_key=True)
    observed_at = models.DateTimeField()


class Reentry(Record):
    enrollment = models.OneToOneField(Enrollment, models.PROTECT)
    due_at = models.DateTimeField()
    screening = models.ForeignKey(Screening, models.PROTECT, null=True)
    disposition = models.CharField(max_length=160, blank=True)
