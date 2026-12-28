from django.db import models
from django.db.models import Q

from gtm.models import Company, Record
from gtm.crm.models import Deal


class Fact(Record):
    """Append-only evidence. Corrections replace a specific revision, never its history."""

    source = models.CharField(max_length=80)
    external = models.CharField(max_length=240)
    revision = models.PositiveIntegerField(default=1)
    replaces = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, related_name="replacement"
    )
    actor = models.CharField(max_length=150)
    reason = models.TextField(blank=True)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, null=True)
    deal = models.ForeignKey(Deal, on_delete=models.PROTECT, null=True)
    kind = models.CharField(max_length=48, db_index=True)
    occurred = models.DateTimeField(db_index=True)
    due = models.DateTimeField(null=True)
    offer = models.CharField(max_length=80, blank=True)
    reference = models.CharField(max_length=240, blank=True, db_index=True)
    evidence = models.TextField()
    amount = models.DecimalField(max_digits=18, decimal_places=2, null=True)
    data = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["source", "external", "revision"], name="ri_source_revision"
            ),
            models.CheckConstraint(
                condition=Q(amount__gte=0) | Q(amount__isnull=True),
                name="ri_positive_amount",
            ),
            models.UniqueConstraint(
                fields=["kind", "reference"],
                condition=Q(
                    kind__in=[
                        "signature",
                        "payment",
                        "refund",
                        "installment",
                        "credit",
                    ],
                    revision=1,
                ),
                name="ri_unique_transaction",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Append a correction instead")
        return super().save(*args, **kwargs)


class Issue(Record):
    identity = models.CharField(max_length=500, unique=True)
    title = models.CharField(max_length=300)
    severity = models.CharField(max_length=20)
    state = models.CharField(max_length=24, default="open", db_index=True)
    owner = models.CharField(max_length=150, default="Founder")
    opened = models.DateTimeField()
    seen = models.DateTimeField()
    until = models.DateTimeField(null=True)
    details = models.JSONField(default=dict)


class Change(Record):
    issue = models.ForeignKey(Issue, on_delete=models.PROTECT, related_name="history")
    at = models.DateTimeField()
    actor = models.CharField(max_length=150)
    action = models.CharField(max_length=30)
    note = models.TextField(blank=True)
    key = models.UUIDField(unique=True, null=True)


class Checkpoint(models.Model):
    name = models.CharField(max_length=64, primary_key=True)
    evaluated = models.DateTimeField(null=True)
    dirty = models.BooleanField(default=True)
