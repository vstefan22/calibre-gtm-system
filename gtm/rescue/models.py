from django.db import models
from django.db.models import Q

from gtm.models import Company, Record


class Candidate(Record):
    key = models.CharField(max_length=255, unique=True)
    fixture = models.BooleanField(default=True, db_index=True)
    name = models.CharField(max_length=200)
    url = models.URLField(max_length=500, blank=True)
    company = models.ForeignKey(Company, null=True, on_delete=models.PROTECT, related_name="rescue_candidates")
    facts = models.JSONField(default=dict)
    status = models.CharField(max_length=20, default="needs_evidence", db_index=True)
    checked_on = models.DateField(null=True)


class CandidateAlias(models.Model):
    key = models.CharField(max_length=255, unique=True)
    candidate = models.ForeignKey(Candidate, on_delete=models.PROTECT, related_name="aliases")


class SearchRun(Record):
    key = models.CharField(max_length=120, unique=True)
    day = models.DateField()
    mode = models.CharField(max_length=12)
    provider = models.CharField(max_length=12, blank=True)
    requests = models.JSONField(default=list)
    cursor = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=14, default="queued")
    error = models.CharField(max_length=250, blank=True)
    lease_until = models.DateTimeField(null=True)
    claim_token = models.UUIDField(null=True)


class SearchHit(Record):
    run = models.ForeignKey(SearchRun, on_delete=models.PROTECT, related_name="hits")
    candidate = models.ForeignKey(Candidate, on_delete=models.PROTECT, related_name="hits")
    provider = models.CharField(max_length=12)
    url = models.URLField(max_length=500)
    promising = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["run", "candidate", "provider", "url"], name="rescue_unique_search_hit",
        )]


class Report(Record):
    candidate = models.ForeignKey(Candidate, on_delete=models.PROTECT, related_name="reports")
    source = models.CharField(max_length=100)
    external_id = models.CharField(max_length=255)
    author = models.CharField(max_length=120, blank=True)
    url = models.URLField(max_length=500)
    published = models.DateField()
    kind = models.CharField(max_length=12)
    rating = models.PositiveSmallIntegerField(null=True)
    excerpt = models.TextField(blank=True)
    vendor_response = models.TextField(blank=True)
    failure = models.CharField(max_length=200, blank=True)
    consequence = models.CharField(max_length=350, blank=True)
    technical = models.BooleanField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["candidate", "source", "external_id"], name="rescue_unique_report"),
            models.CheckConstraint(condition=Q(rating__isnull=True) | Q(rating__range=(1, 5)),
                                   name="rescue_review_rating_range"),
        ]


class Decision(Record):
    candidate = models.ForeignKey(Candidate, on_delete=models.PROTECT, related_name="decisions")
    fingerprint = models.CharField(max_length=64)
    checked_on = models.DateField()
    status = models.CharField(max_length=20)
    details = models.JSONField()

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["candidate", "fingerprint"], name="rescue_unique_decision_input",
        )]


class SearchAllowance(models.Model):
    key = models.CharField(max_length=40, primary_key=True)
    used = models.PositiveSmallIntegerField(default=0)
    last_used = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(used__lte=2000), name="rescue_search_allowance_limit")]


class SearchAttempt(Record):
    run = models.ForeignKey(SearchRun, on_delete=models.PROTECT, related_name="attempts")
    position = models.PositiveIntegerField()
    provider = models.CharField(max_length=12)
    status = models.CharField(max_length=16, default="reserved")

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["run", "position", "provider"], name="rescue_unique_search_attempt",
        )]


class CatalogCheckpoint(models.Model):
    key = models.CharField(max_length=120, primary_key=True)
    cursor = models.PositiveIntegerField(default=0)
    complete = models.BooleanField(default=False)
