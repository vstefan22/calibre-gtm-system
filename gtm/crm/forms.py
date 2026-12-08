from rest_framework import serializers

from .actions import MILESTONES, NEXT_ACTIONS, STATES
from .countries import country_option, normalize_country
from .experiments import CLASSIFIERS
from .models import Activity, Campaign, Deal, Experiment, Prospect
from .roles import role_option


class CampaignForm(serializers.ModelSerializer):
    class Meta:
        model = Campaign
        fields = ("id", "name", "status")
        read_only_fields = ("id",)

    def validate_name(self, value):
        if Campaign.objects.filter(name__iexact=value).exists():
            raise serializers.ValidationError("A campaign with this name already exists.")
        return value


class ActionForm(serializers.Serializer):
    key = serializers.UUIDField()
    action = serializers.ChoiceField(choices=["initialize", "status", "outbound", "phone", "reply", "opt_out", "meeting", "linkedin"])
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
    campaign = serializers.SlugRelatedField(
        source="campaign_ref", slug_field="name", queryset=Campaign.objects.all(), required=False, allow_null=True,
    )
    test = serializers.SlugRelatedField(source="experiment", slug_field="code", read_only=True)
    country_option = serializers.SerializerMethodField()
    role_option = serializers.SerializerMethodField()

    class Meta:
        model = Prospect
        exclude = ("created_at", "campaign_ref", "experiment")
        read_only_fields = ("id", "company", "contact", "test", "test_group", "date_added")

    def validate_status(self, value):
        if value and value not in STATES:
            raise serializers.ValidationError("Choose a supported prospect status.")
        return value

    def get_country_option(self, prospect):
        return country_option(prospect.country)

    def validate_country(self, value):
        return normalize_country(value)

    def get_role_option(self, prospect):
        return role_option(prospect.buyer_role)

    def validate_buyer_role(self, value):
        return role_option(value) or value

    def validate_next_action(self, value):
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
        if value not in {"", "Not Sent", "Pending", "Connected", "Withdrawn"}:
            raise serializers.ValidationError("Choose a supported LinkedIn state.")
        return value


class ActivityForm(serializers.ModelSerializer):
    campaign = serializers.SlugRelatedField(source="campaign_ref", slug_field="name", read_only=True)
    test = serializers.SlugRelatedField(source="experiment", slug_field="code", read_only=True)

    class Meta:
        model = Activity
        exclude = ("campaign_ref", "experiment")


class DealForm(serializers.ModelSerializer):
    campaign = serializers.SlugRelatedField(
        source="campaign_ref", slug_field="name", queryset=Campaign.objects.all(), required=False, allow_null=True,
    )
    test = serializers.SlugRelatedField(source="experiment", slug_field="code", read_only=True)

    class Meta:
        model = Deal
        exclude = ("campaign_ref", "experiment")
        read_only_fields = ("id", "company", "legacy_slot", "variant", "buyer_role", "created_at", "stage",
                            "qualified_date", "fit_offered_date", "fit_accepted_date", "fit_completed_date",
                            "assessment_offered_date", "assessment_sold_date", "proposal_date", "decision_date", "lost_reason")


class ExperimentForm(serializers.ModelSerializer):
    eligible_campaigns = serializers.SlugRelatedField(
        source="campaigns", slug_field="name", queryset=Campaign.objects.all(), required=False, many=True,
    )
    classifier = serializers.ChoiceField(choices=sorted(CLASSIFIERS), required=False, allow_blank=True)

    class Meta:
        model = Experiment
        exclude = ("campaigns",)
        read_only_fields = ("created_at", "id", "manual", "historical_reference")

    def validate_eligible_campaigns(self, campaigns):
        if len(campaigns) > 100:
            raise serializers.ValidationError("Choose at most 100 campaigns.")
        existing = set(self.instance.campaigns.values_list("pk", flat=True)) if self.instance else set()
        if any(campaign.pk not in existing and campaign.status != Campaign.Status.ACTIVE for campaign in campaigns):
            raise serializers.ValidationError("Newly linked campaigns must be Active.")
        return campaigns

    def validate(self, data):
        start = data.get("enrollment_start", getattr(self.instance, "enrollment_start", None))
        stop = data.get("enrollment_stop", getattr(self.instance, "enrollment_stop", None))
        if start and stop and start > stop:
            raise serializers.ValidationError("Enrollment stop must be on or after start.")
        if data.get("window_days") == 0:
            raise serializers.ValidationError("Outcome window must be positive.")
        if self.instance and "code" in data and data["code"] != self.instance.code:
            raise serializers.ValidationError("Experiment ID is stable.")
        return data


class ReceiptForm(serializers.Serializer):
    key = serializers.CharField(max_length=180)
    event_type = serializers.CharField(max_length=40)
    recipients = serializers.ListField(child=serializers.EmailField(), min_length=1, max_length=1)
    observed_at = serializers.DateTimeField(required=False, allow_null=True)
    message_id = serializers.CharField(required=False, allow_blank=True, max_length=120)
    capture = serializers.BooleanField(default=True)
