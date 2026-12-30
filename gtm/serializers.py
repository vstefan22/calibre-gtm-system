from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rest_framework import serializers

from .eligibility import work_reason
from .intake import VERSION
from .models import Company, FeedCoverage, Offer, OutboxAction, RosterSlot, Screening, TouchEvent, WorkItem, WorkspacePreference
from .workspace import CALL_OUTCOMES, LINKEDIN_OUTCOMES, OUTCOMES, action_key


class CredentialsSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(trim_whitespace=False, write_only=True)


class StartSerializer(serializers.Serializer):
    key = serializers.CharField(max_length=190, trim_whitespace=False)


class OutcomeSerializer(StartSerializer):
    outcome = serializers.ChoiceField(choices=OUTCOMES)
    requested_at = serializers.DateTimeField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=10000)
    operator_zone = serializers.CharField(required=False, default="Europe/Amsterdam", max_length=100)

    def validate_operator_zone(self, value):
        try:
            return ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise serializers.ValidationError("Choose a valid time zone.") from exc


class WorkspacePreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = WorkspacePreference
        fields = ("follow_up_days",)
        extra_kwargs = {"follow_up_days": {"required": True}}


class CompanySummarySerializer(serializers.ModelSerializer):
    offer = serializers.CharField(source="assignment.get_offer_display", default=None, allow_null=True)
    readiness = serializers.CharField()

    class Meta:
        model = Company
        fields = ("id", "name", "domain", "country", "offer", "readiness")


class WorkItemSerializer(serializers.ModelSerializer):
    company_id = serializers.UUIDField(source="message.enrollment.company_id")
    company = serializers.CharField(source="message.enrollment.company.name")
    buyer = serializers.CharField(source="message.enrollment.slot.contact.name")
    role = serializers.CharField(source="message.enrollment.slot.role")
    offer = serializers.CharField(source="message.enrollment.assignment.get_offer_display")
    evidence = serializers.CharField(source="message.enrollment.assignment.screening.evidence.excerpt")
    email_sent_at = serializers.DateTimeField(source="message.sent_at", allow_null=True)
    local_zone = serializers.SerializerMethodField()
    state_label = serializers.CharField(source="get_state_display")
    reason = serializers.SerializerMethodField()
    start_key = serializers.SerializerMethodField()
    outcome_key = serializers.SerializerMethodField()
    outcomes = serializers.SerializerMethodField()

    class Meta:
        model = WorkItem
        fields = (
            "id", "channel", "company_id", "company", "buyer", "role", "offer", "evidence", "due_at",
            "local_zone", "email_sent_at", "state", "state_label", "reason", "start_key", "outcome_key", "follow_up_at",
            "outcomes", "outcome",
        )

    def get_local_zone(self, item):
        name = item.message.enrollment.slot.contact.timezone
        try:
            return ZoneInfo(name).key
        except (ValueError, ZoneInfoNotFoundError):
            return None

    def get_reason(self, item):
        if "reasons" in self.context:
            return self.context["reasons"][item.pk]
        if item.reason or item.state not in (WorkItem.State.PENDING, WorkItem.State.READY):
            return item.reason
        return work_reason(item, self.context["at"], require_window=True)

    def get_start_key(self, item):
        return action_key(item, "start")

    def get_outcome_key(self, item):
        return action_key(item, "outcome")

    def get_outcomes(self, item):
        allowed = CALL_OUTCOMES if item.channel == "call" else LINKEDIN_OUTCOMES
        return [{"value": key, "label": label} for key, label in OUTCOMES.items() if key in allowed]


class TouchEventSerializer(serializers.ModelSerializer):
    company = serializers.CharField(source="company.name")
    contact = serializers.CharField(source="contact.name")

    class Meta:
        model = TouchEvent
        fields = ("id", "company_id", "company", "contact", "kind", "occurred_at")


class RosterSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="contact.name")

    class Meta:
        model = RosterSlot
        fields = ("id", "name", "rank", "role", "ended_at", "verified_at")


class ScreeningSerializer(serializers.ModelSerializer):
    drupal_property = serializers.UUIDField(source="evidence.facts.property_id", default=None)
    current = serializers.SerializerMethodField()
    observed_at = serializers.DateTimeField(source="evidence.observed_at")
    excerpt = serializers.CharField(source="evidence.excerpt")
    url = serializers.URLField(source="evidence.url")
    source = serializers.CharField(source="evidence.source_run.source")
    source_key = serializers.CharField(source="evidence.source_run.key")
    offers = serializers.SerializerMethodField()

    class Meta:
        model = Screening
        fields = ("id", "reason", "version", "current", "observed_at", "excerpt", "url", "source", "source_key", "offers", "drupal_property")

    def get_current(self, screening):
        return screening.version == VERSION or screening.reason == "drupal"

    def get_offers(self, screening):
        labels = dict(Offer.choices)
        return [
            {
                "code": code, "label": labels[code], "status": result["status"],
                "checks": [
                    {"code": key, "label": check.get("label", key), "status": check["status"]}
                    for key, check in result["checks"].items()
                ],
            }
            for code, result in screening.current_results.items()
        ]


class FeedSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeedCoverage
        fields = ("feed", "observed_at")


class ActionSerializer(serializers.ModelSerializer):
    company = serializers.SerializerMethodField()

    def get_company(self, action):
        return (action.scoped_company or action.enrollment.company).name
    state_label = serializers.CharField(source="get_state_display")

    class Meta:
        model = OutboxAction
        fields = ("id", "company", "operation", "state_label")
