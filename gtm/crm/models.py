from urllib.parse import urlsplit

from django.db import models
from django.db.models.functions import Lower

from gtm.models import Offer, Record


class CampaignCatalog(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(retired=False)


class Campaign(Record):
    objects = CampaignCatalog()
    retired = models.BooleanField(default=False, editable=False)

    class Status(models.TextChoices):
        PREPARATION = "in_preparation", "In preparation"
        ACTIVE = "active", "Active"
        PAUSED = "paused", "Paused"
        COMPLETED = "completed", "Completed"

    name = models.CharField(max_length=180, unique=True)
    built_in_offer = models.CharField(max_length=12, choices=Offer.choices, null=True, unique=True, editable=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PREPARATION)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(status__in=[
            "in_preparation", "active", "paused", "completed",
        ]), name="crm_campaign_valid_status")]


class Prospect(Record):
    company = models.ForeignKey("gtm.Company", on_delete=models.PROTECT, null=True, blank=True)
    from_company_intake = models.BooleanField(default=False)
    contact = models.ForeignKey("gtm.Contact", on_delete=models.PROTECT, null=True, blank=True)
    unresolved_company_name = models.CharField(max_length=240, blank=True)
    contact_name = models.CharField(max_length=240, blank=True)
    status = models.CharField(max_length=80, blank=True)
    next_action_date = models.DateField(null=True, blank=True)
    next_action = models.CharField(max_length=120, blank=True)
    linkedin = models.URLField(max_length=500, blank=True)
    linkedin_status = models.CharField(max_length=80, blank=True)
    personalization = models.TextField(blank=True)
    buyer_role = models.CharField(max_length=160, blank=True)
    email = models.EmailField(blank=True)
    website = models.URLField(max_length=500, blank=True)
    campaign_ref = models.ForeignKey(Campaign, on_delete=models.PROTECT, null=True, blank=True)
    industry = models.CharField(max_length=180, blank=True)
    employee_count = models.PositiveIntegerField(null=True, blank=True)
    country = models.CharField(max_length=100, blank=True)
    annual_spend = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    phone = models.CharField(max_length=80, blank=True)
    software = models.CharField(max_length=200, blank=True)
    spend_evidence = models.TextField(blank=True)
    disqualification_reason = models.TextField(blank=True)
    date_added = models.DateField(null=True, blank=True)
    experiment = models.ForeignKey("Experiment", on_delete=models.PROTECT, null=True, blank=True)
    test_group = models.CharField(max_length=40, blank=True)
    notes = models.TextField(blank=True)
    buyer_zone = models.CharField(max_length=100, blank=True)
    linkedin_autolog = models.BooleanField(default=False)

    @property
    def company_name(self):
        if self.company_id:
            return self.company.name
        return self.unresolved_company_name or (urlsplit(self.website).hostname or "").removeprefix("www.")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["company"], condition=models.Q(from_company_intake=True), name="crm_one_company_intake_lead",
            ),
            models.CheckConstraint(
                condition=models.Q(from_company_intake=False) | models.Q(company__isnull=False),
                name="crm_company_intake_lead_has_company",
            ),
        ]


class Deal(Record):
    company = models.ForeignKey("gtm.Company", on_delete=models.PROTECT, null=True, blank=True)
    company_label = models.CharField(max_length=240)
    legacy_slot = models.OneToOneField("gtm.Company", on_delete=models.PROTECT, null=True, blank=True, related_name="crm_deal")
    campaign_ref = models.ForeignKey(Campaign, on_delete=models.PROTECT, null=True, blank=True)
    experiment = models.ForeignKey("Experiment", on_delete=models.PROTECT, null=True, blank=True)
    variant = models.CharField(max_length=180, blank=True)
    buyer_role = models.CharField(max_length=160, blank=True)
    discovery_date = models.DateField(null=True, blank=True)
    champion = models.CharField(max_length=200, blank=True)
    economic_buyer = models.CharField(max_length=200, blank=True)
    current_spend = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    avoidable_spend = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    feasibility = models.TextField(blank=True)
    renewal_date = models.DateField(null=True, blank=True)
    users = models.PositiveIntegerField(null=True, blank=True)
    integrations = models.TextField(blank=True)
    problem = models.TextField(blank=True)
    pain = models.TextField(blank=True)
    qualified_date = models.DateField(null=True, blank=True)
    fit_offered_date = models.DateField(null=True, blank=True)
    fit_accepted_date = models.DateField(null=True, blank=True)
    fit_completed_date = models.DateField(null=True, blank=True)
    assessment_offered_date = models.DateField(null=True, blank=True)
    assessment_sold_date = models.DateField(null=True, blank=True)
    proposed_value = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    contracted_revenue = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    alternative = models.TextField(blank=True)
    proposal_date = models.DateField(null=True, blank=True)
    decision_date = models.DateField(null=True, blank=True)
    stage = models.CharField(max_length=100, blank=True)
    lost_reason = models.TextField(blank=True)
    cash_collected = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    risk_notes = models.TextField(blank=True)
    next_action = models.CharField(max_length=120, blank=True)
    next_action_date = models.DateField(null=True, blank=True)


class Activity(Record):
    prospect = models.ForeignKey(Prospect, on_delete=models.PROTECT, null=True, blank=True)
    deal = models.ForeignKey(Deal, on_delete=models.PROTECT, null=True, blank=True)
    touch = models.OneToOneField("gtm.TouchEvent", on_delete=models.PROTECT, null=True, blank=True)
    amendment_of = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    company = models.ForeignKey("gtm.Company", on_delete=models.PROTECT, null=True, blank=True)
    contact = models.ForeignKey("gtm.Contact", on_delete=models.PROTECT, null=True, blank=True)
    company_label = models.CharField(max_length=240, blank=True)
    contact_name = models.CharField(max_length=240, blank=True)
    date = models.DateField(null=True, blank=True, db_index=True)
    occurred_at = models.DateTimeField(null=True, blank=True)
    channel = models.CharField(max_length=100, blank=True)
    kind = models.CharField(max_length=100)
    response = models.CharField(max_length=100, blank=True)
    campaign_ref = models.ForeignKey(Campaign, on_delete=models.PROTECT, null=True, blank=True)
    experiment = models.ForeignKey("Experiment", on_delete=models.PROTECT, null=True, blank=True)
    test_group = models.CharField(max_length=40, blank=True)
    buyer_role = models.CharField(max_length=160, blank=True)
    buyer_zone = models.CharField(max_length=100, blank=True)
    buyer_local_time = models.CharField(max_length=100, blank=True)
    time_bucket = models.CharField(max_length=100, blank=True)
    variant = models.CharField(max_length=180, blank=True)
    message_variant = models.ForeignKey("MessageVariant", on_delete=models.PROTECT, null=True, blank=True)
    detail = models.CharField(max_length=240, blank=True)
    notes = models.TextField(blank=True)
    message_text = models.TextField(blank=True)
    round_ref = models.CharField(max_length=180, blank=True)
    email_step = models.CharField(max_length=100, blank=True)
    actor = models.CharField(max_length=150, blank=True)
    source = models.CharField(max_length=48)
    sync_status = models.CharField(max_length=48, blank=True)


class Experiment(Record):
    class Status(models.TextChoices):
        PREPARATION = "In preparation", "In preparation"
        ACTIVE = "Active", "Active"
        PAUSED = "Paused", "Paused"
        COMPLETED = "Completed", "Completed"

    code = models.CharField(max_length=180, unique=True)
    campaigns = models.ManyToManyField(Campaign, blank=True, related_name="experiments")
    historical_reference = models.BooleanField(default=False)
    dialer_only = models.BooleanField(default=False)
    hypothesis = models.TextField(blank=True)
    variant_a = models.TextField(blank=True)
    variant_b = models.TextField(blank=True)
    primary_metric = models.CharField(max_length=160, blank=True)
    classifier = models.CharField(max_length=40, blank=True)
    enrollment_start = models.DateField(null=True, blank=True)
    enrollment_stop = models.DateField(null=True, blank=True)
    window_days = models.PositiveIntegerField(null=True, blank=True)
    manual = models.JSONField(default=dict)
    downstream = models.TextField(blank=True)
    status = models.CharField(max_length=48, choices=Status.choices, default=Status.PREPARATION)
    decision = models.TextField(blank=True)
    notes = models.TextField(blank=True)


class CopyAssignment(Record):
    company = models.ForeignKey("gtm.Company", on_delete=models.PROTECT)
    experiment = models.ForeignKey(Experiment, on_delete=models.PROTECT)
    arm = models.CharField(max_length=1)
    assigned_at = models.DateTimeField(null=True, blank=True)
    frozen_window_days = models.PositiveIntegerField(null=True, blank=True)
    frozen_classifier = models.CharField(max_length=40, blank=True)
    variant = models.TextField(blank=True)
    reason = models.CharField(max_length=180)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "experiment"], name="crm_unique_copy_arm"),
            models.CheckConstraint(condition=models.Q(arm__in=["A", "B"]), name="crm_valid_copy_arm"),
        ]


class MessageVariant(Record):
    class Channel(models.TextChoices):
        EMAIL = "Email", "Email"
        LINKEDIN = "LinkedIn", "LinkedIn"

    name = models.CharField(max_length=180)
    channel = models.CharField(max_length=10, choices=Channel)
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, null=True, blank=True)
    copy = models.TextField()

    class Meta:
        constraints = [models.UniqueConstraint(Lower("name"), name="crm_unique_message_variant_name")]


class ProspectVariant(Record):
    prospect = models.ForeignKey(Prospect, on_delete=models.PROTECT, related_name="message_assignments")
    channel = models.CharField(max_length=10, choices=MessageVariant.Channel)
    assigned_at = models.DateTimeField()
    variant = models.ForeignKey(MessageVariant, on_delete=models.PROTECT, null=True, related_name="lead_assignments")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["prospect", "channel"], name="crm_one_variant_per_prospect_channel"),
        ]


class ImportBatch(Record):
    workbook = models.CharField(max_length=240)
    snapshot = models.CharField(max_length=240)
    digest = models.CharField(max_length=64)
    report = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["workbook", "snapshot"], name="crm_unique_snapshot")]


class ImportRow(Record):
    batch = models.ForeignKey(ImportBatch, related_name="rows", on_delete=models.PROTECT)
    gid = models.CharField(max_length=20)
    row_number = models.PositiveIntegerField()
    raw = models.JSONField()
    record_id = models.UUIDField(null=True, db_index=True)
    issue = models.TextField(blank=True)
    status = models.CharField(max_length=24)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["batch", "gid", "row_number"], name="crm_unique_snapshot_row")]


class ActionReceipt(Record):
    key = models.UUIDField(unique=True)
    digest = models.CharField(max_length=64)
    result = models.JSONField()


class ApolloTask(Record):
    """Simulated task-search/readback record. Bind only to a corroborated GTM message."""
    remote_id = models.CharField(max_length=120, unique=True)
    message = models.ForeignKey("gtm.Message", on_delete=models.PROTECT, null=True)
    channel = models.CharField(max_length=12)
    due_at = models.DateTimeField()
    state = models.CharField(max_length=20, default="scheduled")
    issue = models.CharField(max_length=160, blank=True)


class ApolloContactSnapshot(Record):
    remote_id = models.CharField(max_length=120, unique=True)
    email = models.EmailField(db_index=True)
    fields = models.JSONField(default=dict)


class OutboundReceipt(Record):
    external_key = models.CharField(max_length=180, unique=True)
    digest = models.CharField(max_length=64)
    received_at = models.DateTimeField()
    observed_at = models.DateTimeField(null=True)
    recipient = models.EmailField()
    provider_message_id = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=40)


class ApolloImportStage(Record):
    snapshot = models.CharField(max_length=240, unique=True)
    digest = models.CharField(max_length=64)
    payload = models.JSONField()
    actor = models.CharField(max_length=150)
    state = models.CharField(max_length=20, default="queued")
    report = models.JSONField(default=dict)
