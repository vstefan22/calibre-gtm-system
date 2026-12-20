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
    state = models.CharField(max_length=12, choices=State, default=State.QUEUED)
    checkpoints = models.JSONField(default=dict)
    problems = models.JSONField(default=dict)
    retry_at = models.DateTimeField(null=True)
    apollo_pages = models.PositiveIntegerField(default=0)
    theirstack_slot = models.PositiveSmallIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["scope", "day"], name="saas_run_per_day")]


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
