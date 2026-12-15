from django.conf import settings
from django.db import models
from django.db.models import Q

from gtm.models import Record


class CallScript(Record):
    scope = models.SlugField()
    campaign = models.ForeignKey("crm.Campaign", models.PROTECT)
    version = models.CharField(max_length=60)
    opener = models.TextField()
    script = models.TextField()
    disclosure = models.TextField(blank=True)
    experiment = models.ForeignKey("crm.Experiment", models.PROTECT, null=True, blank=True)
    enabled = models.BooleanField(default=False)
    preview_only = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["scope", "campaign", "preview_only", "version"], name="dialer_script_version"),
            models.UniqueConstraint(fields=["scope", "campaign", "preview_only"], condition=Q(enabled=True), name="dialer_current_script"),
        ]


class Attempt(Record):
    scope = models.SlugField()
    mode = models.CharField(max_length=12)
    operator = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT)
    work = models.ForeignKey("gtm.WorkItem", models.PROTECT, related_name="dial_attempts")
    request_id = models.UUIDField()
    grant_digest = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    identity = models.CharField(max_length=121)
    account = models.CharField(max_length=64)
    destination = models.CharField(max_length=24)
    caller_id = models.CharField(max_length=24)
    context = models.JSONField(default=dict)
    binding = models.JSONField(default=dict)
    state = models.CharField(max_length=24, default="reserved")
    line_open = models.BooleanField(default=True)
    wrap_up = models.BooleanField(default=False)
    authorized_at = models.DateTimeField(null=True)
    answered_at = models.DateTimeField(null=True)
    ended_at = models.DateTimeField(null=True)
    reconciled_at = models.DateTimeField(null=True)
    issue = models.CharField(max_length=200, blank=True)
    touch = models.OneToOneField("gtm.TouchEvent", models.PROTECT, null=True)
    outcome_receipt = models.JSONField(default=dict)
    outcome_key = models.UUIDField(null=True, unique=True)
    outbox = models.OneToOneField("gtm.OutboxAction", models.PROTECT, null=True)
    sync_state = models.CharField(max_length=24, default="not_applicable")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["scope", "operator", "request_id"], name="dialer_unique_request"),
            models.UniqueConstraint(fields=["scope", "operator"], condition=Q(line_open=True), name="dialer_one_open_line"),
            models.UniqueConstraint(fields=["work"], condition=Q(line_open=True) | Q(wrap_up=True), name="dialer_one_pending_work"),
            models.UniqueConstraint(fields=["work"], condition=Q(touch__isnull=False), name="dialer_one_outcome_per_work"),
        ]


class Leg(Record):
    attempt = models.ForeignKey(Attempt, models.PROTECT, related_name="legs")
    mode = models.CharField(max_length=12)
    account = models.CharField(max_length=64)
    sid = models.CharField(max_length=64)
    kind = models.CharField(max_length=8)
    status = models.CharField(max_length=24)
    sequence = models.IntegerField(default=-1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["mode", "account", "sid"], name="dialer_unique_provider_leg"),
            models.UniqueConstraint(fields=["attempt"], condition=Q(kind="parent"), name="dialer_one_parent"),
        ]


class Observation(Record):
    attempt = models.ForeignKey(Attempt, models.PROTECT, related_name="observations")
    key = models.CharField(max_length=180)
    evidence = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["attempt", "key"], name="dialer_observation_once")]


class Recording(Record):
    attempt = models.OneToOneField(Attempt, models.PROTECT, related_name="recording")
    mode = models.CharField(max_length=12)
    account = models.CharField(max_length=64)
    sid = models.CharField(max_length=64, null=True)
    decision = models.CharField(max_length=24)
    decided_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True)
    withdrawn_at = models.DateTimeField(null=True)
    expires_at = models.DateTimeField(null=True)
    status = models.CharField(max_length=24)
    provider_status = models.CharField(max_length=24, blank=True)
    relative_path = models.CharField(max_length=160, blank=True)
    checksum = models.CharField(max_length=64, blank=True)
    size = models.PositiveIntegerField(default=0)
    segments = models.JSONField(default=list)
    coaching = models.JSONField(default=dict)
    stage = models.CharField(max_length=24, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_run = models.DateTimeField(null=True)
    lease = models.DateTimeField(null=True)
    error = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["mode", "account", "sid"], name="dialer_unique_recording")]


class SimulatedCall(Record):
    attempt = models.OneToOneField(Attempt, models.PROTECT)
    parent_sid = models.CharField(max_length=64, unique=True)
    child_sid = models.CharField(max_length=64, unique=True)
    parent_status = models.CharField(max_length=24)
    child_status = models.CharField(max_length=24)


class ApolloBinding(Record):
    work = models.OneToOneField("gtm.WorkItem", models.PROTECT, related_name="verified_dialer_binding")
    tenant = models.SlugField()
    task_id = models.CharField(max_length=120, unique=True)
    contact_id = models.CharField(max_length=120)
    verified_at = models.DateTimeField()
    evidence_ref = models.CharField(max_length=180)
