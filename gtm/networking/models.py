import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q


COUNTRIES = {"NL": "Netherlands", "BA": "Bosnia and Herzegovina"}
ZONES = {"NL": "Europe/Amsterdam", "BA": "Europe/Sarajevo"}


def default_markets():
    return ["US", "UK", "Canada", "Australia", "Netherlands", "Bosnia and Herzegovina", "Serbia", "Croatia"]


class NetworkingSettings(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    country = models.CharField(max_length=2, choices=COUNTRIES, default="NL")
    city = models.CharField(max_length=100, blank=True)
    zone = models.CharField(max_length=100, default=ZONES["NL"])
    terms = models.JSONField(default=list)
    markets = models.JSONField(default=default_markets)
    organizers = models.JSONField(default=list)
    city_filter = models.CharField(max_length=100, blank=True)
    region_filter = models.CharField(max_length=100, blank=True)
    format_filter = models.CharField(max_length=10, default="all")
    refresh_hour = models.PositiveSmallIntegerField(default=9)
    auto_refresh = models.BooleanField(default=True)


class TravelPeriod(models.Model):
    settings = models.ForeignKey(NetworkingSettings, on_delete=models.CASCADE, related_name="travel")
    start = models.DateField()
    end = models.DateField()
    country = models.CharField(max_length=2, choices=COUNTRIES)
    city = models.CharField(max_length=100, blank=True)
    zone = models.CharField(max_length=100)
    uncertain = models.BooleanField(default=False)

    class Meta:
        ordering = ["start", "end", "pk"]
        constraints = [models.CheckConstraint(condition=Q(end__gte=models.F("start")), name="network_travel_dates")]


class DiscoveryRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    settings = models.ForeignKey(NetworkingSettings, on_delete=models.CASCADE)
    week = models.DateField()
    fingerprint = models.CharField(max_length=64)
    snapshot = models.JSONField()
    automatic = models.BooleanField(default=False)
    provider = models.CharField(max_length=20)
    status = models.CharField(max_length=15, default="queued")
    created_at = models.DateTimeField()
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    lease_until = models.DateTimeField(null=True)
    claim_token = models.UUIDField(null=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["settings", "week"], condition=Q(automatic=True), name="network_auto_week"),
            models.UniqueConstraint(fields=["settings", "week"],
                                    condition=Q(status__in=["queued", "running"]), name="network_active_week"),
        ]


class SearchPass(models.Model):
    run = models.ForeignKey(DiscoveryRun, on_delete=models.CASCADE, related_name="passes")
    key = models.CharField(max_length=64)
    scope = models.JSONField()
    status = models.CharField(max_length=12, default="queued")
    checked_at = models.DateTimeField(null=True)
    error = models.CharField(max_length=200, blank=True)
    reused_from = models.ForeignKey("self", on_delete=models.RESTRICT, null=True)
    summary = models.JSONField(default=dict)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["run", "key"], name="network_pass_key")]


class ProviderAttempt(models.Model):
    search_pass = models.ForeignKey(SearchPass, on_delete=models.CASCADE, related_name="attempts")
    started_at = models.DateTimeField()
    usage = models.JSONField(default=dict)
    error = models.CharField(max_length=200, blank=True)


class EventOccurrence(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    settings = models.ForeignKey(NetworkingSettings, on_delete=models.CASCADE)
    date = models.DateField()


class EventIdentity(models.Model):
    settings = models.ForeignKey(NetworkingSettings, on_delete=models.CASCADE)
    event = models.ForeignKey(EventOccurrence, on_delete=models.CASCADE)
    key = models.CharField(max_length=64)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["settings", "key"], name="network_event_identity")]


class RunResult(models.Model):
    search_pass = models.ForeignKey(SearchPass, on_delete=models.CASCADE, related_name="results")
    event = models.ForeignKey(EventOccurrence, on_delete=models.CASCADE)
    # Immutable observations let prior runs retain the original sources and times.
    facts = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["search_pass", "event"], name="network_pass_event")]
