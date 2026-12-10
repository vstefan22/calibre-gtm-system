import re
from urllib.parse import urlsplit

from rest_framework import serializers

from gtm.models import Offer
from gtm.networking.evidence import public_url

from .models import Brief, Source, Suitability

LINK_KEYS = [*Offer.values, "contact", "resources"]
MARKDOWN_LINK = re.compile(r"<|\]\s*[([]|^\s*\[[^\]]+\]:|(?:https?://|www\.|mailto:)|[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.I | re.M)


def link_url(value):
    canonical = public_url(value)
    if not canonical.startswith("https://") or any(char in canonical for char in "<>"):
        raise serializers.ValidationError("Provide a public HTTPS URL.")
    return canonical


def host_name(value):
    if not value:
        return ""
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", value):
        raise serializers.ValidationError("Enter a hostname without a scheme, port or path.")
    return urlsplit(link_url(f"https://{value}/")).hostname


def publication_text(value):
    if MARKDOWN_LINK.search(value):
        raise serializers.ValidationError("Add URLs under sources or destination mappings. Use plain Markdown for copy.")
    return value


class Text(serializers.CharField):
    def __init__(self, maximum, **kwargs):
        super().__init__(max_length=maximum, **kwargs)


class BriefInput(serializers.ModelSerializer):
    founder_inputs = serializers.ListField(child=Text(400), max_length=6, default=list)
    research_leads = serializers.ListField(child=Text(1000), max_length=12, default=list)
    source_ids = serializers.ListField(child=serializers.UUIDField(), max_length=12, default=list)
    question = Text(500)
    artifact = Text(1200)
    takeaway = Text(1200)

    class Meta:
        model = Brief
        fields = ("title", "reader", "question", "takeaway", "category", "offer", "artifact",
                  "research_leads", "founder_inputs", "suitability", "source_ids")


class SourceInput(serializers.ModelSerializer):
    url = Text(1000, allow_blank=True, required=False, validators=[link_url])
    excerpt = Text(6000, allow_blank=True, required=False)
    previous = serializers.UUIDField(required=False)
    file = serializers.FileField(required=False)

    class Meta:
        model = Source
        fields = ("kind", "title", "url", "excerpt", "locator", "provenance", "suitability", "access",
                  "permission", "checked_on", "expires_on", "file", "alt", "previous")


class DestinationInput(serializers.Serializer):
    url = Text(1000, validators=[link_url])
    checked = serializers.BooleanField(default=False)
    rechecked = serializers.BooleanField(default=False)


class SettingsInput(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    site_ready = serializers.BooleanField(required=False)
    site_host = Text(253, allow_blank=True, required=False)
    scheduling = serializers.BooleanField(required=False)
    cadence_days = serializers.IntegerField(min_value=1, max_value=90, required=False)
    launch_batch = serializers.IntegerField(min_value=1, max_value=12, required=False)
    destinations = serializers.DictField(child=DestinationInput(), required=False)
    source_ids = serializers.ListField(child=serializers.UUIDField(), max_length=12, required=False)
    samples = serializers.ListField(child=Text(5000), max_length=4, required=False)
    guidance = Text(5000, required=False, allow_blank=True)

    def validate_site_host(self, value):
        return host_name(value)

    def validate_destinations(self, value):
        if set(value) - set(LINK_KEYS):
            raise serializers.ValidationError("Choose known offer or resource destinations.")
        return {key: {**item, "url": link_url(item["url"])} for key, item in value.items()}


class CopyInput(serializers.Serializer):
    title = Text(220, validators=[publication_text])
    summary = Text(600, validators=[publication_text])
    description = Text(320, validators=[publication_text])
    slug = serializers.RegexField(r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=125)
    body = Text(50_000, validators=[publication_text])
    byline = Text(150, allow_blank=True, validators=[publication_text])
    reviewer = Text(150, allow_blank=True, validators=[publication_text])
    cta = Text(260, validators=[publication_text])
    cta_key = serializers.ChoiceField(choices=LINK_KEYS)
    links = serializers.ListField(child=serializers.ChoiceField(choices=LINK_KEYS), max_length=6)
    assets = serializers.ListField(child=serializers.UUIDField(), max_length=12)
    claim_candidates = serializers.ListField(child=Text(800), max_length=80)


class VersionInput(serializers.Serializer):
    revision = serializers.UUIDField(allow_null=True)


class EditInput(VersionInput):
    copy = CopyInput()
    instruction = Text(2500, allow_blank=True, default="")
    source_ids = serializers.ListField(child=serializers.UUIDField(), max_length=12, required=False)


class FeedbackInput(VersionInput):
    kind = serializers.ChoiceField(choices=["comment", "hold", "revision", "topic", "voice", "recheck"])
    text = Text(2500)


class PublicationInput(VersionInput):
    export = serializers.UUIDField()
    previous = serializers.UUIDField(allow_null=True)
    url = Text(1000, validators=[link_url])
    published_at = serializers.DateTimeField()
    accessible = serializers.BooleanField()
    links_work = serializers.BooleanField()
    crawlability = serializers.ChoiceField(choices=["checked", "pending", "not_applicable"])
    canonical = serializers.ChoiceField(choices=["checked", "pending", "not_applicable"])
    sitemap = serializers.ChoiceField(choices=["checked", "pending", "not_applicable"])


class MeasurementInput(serializers.Serializer):
    observed_on = serializers.DateField()
    impressions = serializers.IntegerField(min_value=0, required=False)
    clicks = serializers.IntegerField(min_value=0, required=False)
    offer_clicks = serializers.IntegerField(min_value=0, required=False)
    contact_clicks = serializers.IntegerField(min_value=0, required=False)
    qualified_inquiries = serializers.IntegerField(min_value=0, required=False)
    attribution = serializers.ChoiceField(choices=["unknown", "direct", "buyer_reported"])
    evidence = Text(2500, allow_blank=True, default="")
    notes = Text(3500, allow_blank=True, default="")
