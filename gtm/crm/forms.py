from rest_framework import serializers

from .actions import MILESTONES, STATES, valid_linkedin
from .choices import LINKEDIN_STATUSES, NEXT_ACTIONS, normalize_next_action, visible_linkedin_status
from .countries import country_option, normalize_country
from .experiments import DEFAULT_OUTCOME_WINDOW_DAYS, PRIMARY_METRICS
from .models import Activity, Campaign, Deal, Experiment, Prospect
from .roles import role_option


class CampaignForm(serializers.ModelSerializer):
    class Meta:
        model = Campaign
        fields = ("id", "name", "status")
        read_only_fields = ("id",)

    def validate_name(self, value):
        if Campaign.objects.filter(name__iexact=value).exists():
            raise serializers.ValidationError("An offer with this name already exists.")
        return value


class ActionForm(serializers.Serializer):
    key = serializers.UUIDField()
    action = serializers.ChoiceField(choices=["initialize", "status", "outbound", "phone", "reply", "opt_out", "meeting", "linkedin", "note"])
    value = serializers.CharField(required=False, allow_blank=True, max_length=120)
    channel = serializers.CharField(required=False, allow_blank=True, max_length=60)
    text = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False, max_length=20000)
    notes = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False, max_length=10000)
    date = serializers.DateField(required=False, allow_null=True)
    occurred_at = serializers.DateTimeField(required=False, allow_null=True)
    next_action = serializers.ChoiceField(choices=NEXT_ACTIONS, required=False, allow_blank=True)
    variant = serializers.CharField(required=False, allow_blank=True, max_length=180)


class OperationForm(serializers.Serializer):
    key = serializers.UUIDField()
    notes = serializers.CharField(required=False, allow_blank=True, max_length=10000)


class DealActionForm(OperationForm):
    action = serializers.ChoiceField(choices=list(MILESTONES))


class ProspectForm(serializers.ModelSerializer):
    company_name = serializers.CharField(read_only=True)
    campaign = serializers.SlugRelatedField(
        source="campaign_ref", slug_field="name", queryset=Campaign.objects.all(), required=False, allow_null=True,
    )
    test = serializers.SlugRelatedField(
        source="experiment", slug_field="code", queryset=Experiment.objects.all(), required=False, allow_null=True,
    )
    latest_note = serializers.CharField(read_only=True, allow_null=True, default=None)
    latest_note_at = serializers.DateTimeField(read_only=True, allow_null=True, default=None)
    country_option = serializers.SerializerMethodField()
    role_option = serializers.SerializerMethodField()

    class Meta:
        model = Prospect
        exclude = ("created_at", "campaign_ref", "experiment", "unresolved_company_name")
        read_only_fields = ("id", "company", "contact", "test_group", "date_added", "from_company_intake")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        job = getattr(getattr(instance.company,"assignment",None),"discovery",None) if instance.from_company_intake else None
        if job and instance.company.domain.endswith(".example"):
            data["discovery"] = f"{job.selected}/3 · " + ("Ready" if job.ready else job.state)
        data["linkedin_status"] = visible_linkedin_status(data["linkedin_status"])
        data["next_action"] = normalize_next_action(data["next_action"])
        return data

    def validate_status(self, value):
        if value and value not in STATES:
            raise serializers.ValidationError("Choose a supported prospect status.")
        return value

    def get_country_option(self, prospect):
        return country_option(prospect.country)

    def validate_country(self, value):
        return normalize_country(value)

    def get_role_option(self, prospect):
        return role_option(prospect.buyer_role) or "Other"

    def validate_buyer_role(self, value):
        role = role_option(value) if value else "Other"
        if not role:
            raise serializers.ValidationError("Choose a supported role.")
        return role

    def validate_linkedin(self, value):
        if value and not valid_linkedin(value):
            raise serializers.ValidationError("Enter a LinkedIn profile URL starting with https://.")
        return value

    def validate_next_action(self, value):
        value = normalize_next_action(value)
        if value and value not in NEXT_ACTIONS:
            raise serializers.ValidationError("Choose a supported next action.")
        return value

    def validate_buyer_zone(self, value):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        if value:
            try:
                ZoneInfo(value)
            except (ZoneInfoNotFoundError, ValueError) as exc:
                raise serializers.ValidationError("Enter an IANA time zone, such as America/New_York.") from exc
        return value

    def validate_linkedin_status(self, value):
        if value and value not in LINKEDIN_STATUSES:
            raise serializers.ValidationError("Choose a supported LinkedIn state.")
        return value


class ActivityForm(serializers.ModelSerializer):
    dial_attempt = serializers.SerializerMethodField()

    def get_dial_attempt(self, event):
        request = self.context.get("request")
        from django.conf import settings
        if request and request.user.get_username() == settings.DIALER_OPERATOR:
            attempt = getattr(event.touch, "attempt", None)
            if attempt and attempt.operator_id == request.user.pk and attempt.scope == settings.DIALER_SCOPE:
                return str(attempt.pk)
        return None

    campaign = serializers.SlugRelatedField(source="campaign_ref", slug_field="name", read_only=True)
    test = serializers.SlugRelatedField(
        source="experiment", slug_field="code", queryset=Experiment.objects.all(), required=False, allow_null=True,
    )

    class Meta:
        model = Activity
        exclude = ("campaign_ref", "experiment")


class DealForm(serializers.ModelSerializer):
    campaign = serializers.SlugRelatedField(
        source="campaign_ref", slug_field="name", queryset=Campaign.objects.all(), required=False, allow_null=True,
    )
    test = serializers.SlugRelatedField(
        source="experiment", slug_field="code", queryset=Experiment.objects.all(), required=False, allow_null=True,
    )

    class Meta:
        model = Deal
        exclude = ("campaign_ref", "experiment")
        read_only_fields = ("id", "company", "legacy_slot", "created_at")

    def validate_stage(self, value):
        if value == "Qualified" and (not self.instance or self.instance.stage != value):
            raise serializers.ValidationError("Complete a qualification assessment first.")
        stages = {"Discovery","Qualified", *(stage for stage, _ in MILESTONES.values())}
        if value and value not in stages:
            raise serializers.ValidationError("Choose a supported opportunity stage.")
        return value

    def validate_next_action(self, value):
        value = normalize_next_action(value)
        if value and value not in NEXT_ACTIONS:
            raise serializers.ValidationError("Choose a supported next action.")
        return value


class ExperimentForm(serializers.ModelSerializer):
    eligible_campaigns = serializers.SlugRelatedField(
        source="campaigns", slug_field="name", queryset=Campaign.objects.all(), required=False, many=True,
    )
    primary_metric = serializers.ChoiceField(choices=tuple(PRIMARY_METRICS))
    status = serializers.ChoiceField(choices=Experiment.Status.choices)

    class Meta:
        model = Experiment
        exclude = ("campaigns", "classifier", "window_days", "downstream")
        read_only_fields = ("created_at", "id", "code", "manual", "historical_reference")

    def validate_eligible_campaigns(self, campaigns):
        if len(campaigns) > 100:
            raise serializers.ValidationError("Choose at most 100 offers.")
        return campaigns

    def validate(self, data):
        required = ("hypothesis", "variant_a", "variant_b", "enrollment_start", "enrollment_stop", "status", "primary_metric")
        missing = {
            field: "This field is required." for field in required if not data.get(field, getattr(self.instance, field, None))
        }
        if data.get("primary_metric", getattr(self.instance, "primary_metric", None)) not in PRIMARY_METRICS:
            missing["primary_metric"] = "Choose a primary metric."
        campaigns = data.get("campaigns")
        if campaigns is None and self.instance:
            campaigns = self.instance.campaigns.all()
        if self.instance and ("dialer_only" in data or "campaigns" in data):
            from gtm.dialer.models import CallScript

            script_campaigns = set(CallScript.objects.filter(experiment=self.instance, enabled=True)
                                   .values_list("campaign_id", flat=True))
            if data.get("dialer_only", self.instance.dialer_only) != self.instance.dialer_only and (
                script_campaigns or self.instance.copyassignment_set.exists()
            ):
                raise serializers.ValidationError("Create a new test to change the type of an assigned experiment.")
            if script_campaigns - {campaign.pk for campaign in campaigns}:
                raise serializers.ValidationError("Remove this test from the offer opener before unlinking its offer.")
        if not campaigns:
            missing["eligible_campaigns"] = "Choose at least one offer."
        if missing:
            raise serializers.ValidationError(missing)
        start = data.get("enrollment_start", getattr(self.instance, "enrollment_start", None))
        stop = data.get("enrollment_stop", getattr(self.instance, "enrollment_stop", None))
        if start and stop and start > stop:
            raise serializers.ValidationError("Enrollment stop must be on or after start.")
        if "primary_metric" in data:
            data["classifier"] = PRIMARY_METRICS[data["primary_metric"]]
            if not self.instance or not self.instance.window_days:
                data["window_days"] = 90 if data["classifier"] in ("first_paid", "qualified_opportunities") else DEFAULT_OUTCOME_WINDOW_DAYS
        return data


class ReceiptForm(serializers.Serializer):
    key = serializers.CharField(max_length=180)
    event_type = serializers.CharField(max_length=40)
    recipients = serializers.ListField(child=serializers.EmailField(), min_length=1, max_length=1)
    observed_at = serializers.DateTimeField(required=False, allow_null=True)
    message_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    capture = serializers.BooleanField(default=True)
