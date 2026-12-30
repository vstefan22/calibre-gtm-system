"""Discovery owns recommendations. Only verified selections enter the existing roster."""

from django.db import models
from django.db.models import Q
from gtm.models import Record, OfferAssignment, Contact, RosterSlot


class Settings(models.Model):
    # One locked row serializes reservations across all companies in this workspace.
    paused = models.BooleanField(default=False)
    email_daily = models.PositiveIntegerField(default=500)
    email_monthly = models.PositiveIntegerField(default=5000)
    phone_daily = models.PositiveIntegerField(default=900)
    phone_monthly = models.PositiveIntegerField(default=9000)
    warning_percent = models.PositiveSmallIntegerField(default=80)
    call_target = models.PositiveIntegerField(default=50)


class Strategy(Record):
    offer = models.CharField(max_length=12)
    version = models.PositiveIntegerField()
    rules = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["offer", "version"], name="buyer_strategy_version"
            )
        ]


class Discovery(Record):
    assignment = models.OneToOneField(
        OfferAssignment, models.PROTECT, related_name="discovery"
    )
    state = models.CharField(max_length=30, default="queued", db_index=True)
    reason = models.TextField(blank=True)
    context = models.JSONField(default=dict)
    workflow = models.CharField(max_length=16, default="email_first")
    ready = models.BooleanField(default=False)
    first_ready = models.DateTimeField(null=True)
    selected = models.PositiveSmallIntegerField(default=0)
    active = models.ForeignKey(Contact, models.PROTECT, null=True)
    projection = models.JSONField(default=dict)
    request = models.JSONField(default=dict)
    due = models.DateTimeField(null=True, db_index=True)
    lease = models.UUIDField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    # Discovery never releases a cadence. Legacy synthetic enrollments stay separate.
    released = models.BooleanField(default=False)
    updated = models.DateTimeField(auto_now=True)


class SimulatedPerson(Record):
    domain = models.CharField(max_length=253, db_index=True)
    person = models.CharField(max_length=120, unique=True)
    name = models.CharField(max_length=120)
    title = models.CharField(max_length=120)
    saved_id = models.CharField(max_length=120, blank=True)
    email = models.EmailField(blank=True)
    email_status = models.CharField(max_length=30, default="verified")
    phone = models.CharField(max_length=32, blank=True)
    zone = models.CharField(max_length=64, blank=True)
    profile = models.URLField(blank=True)
    masked = models.BooleanField(default=False)
    # Independent simulated website observation, kept apart from Apollo's fields.
    evidence = models.JSONField(default=dict)
    observed = models.DateTimeField(null=True)
    response = models.CharField(max_length=20, default="ok")


class Buyer(Record):
    job = models.ForeignKey(Discovery, models.PROTECT, related_name="buyers")
    person = models.ForeignKey(SimulatedPerson, models.PROTECT)
    contact = models.ForeignKey(Contact, models.PROTECT, null=True)
    slot = models.OneToOneField(
        RosterSlot, models.PROTECT, null=True, related_name="recommendation"
    )
    decision = models.JSONField(default=dict)
    manual = models.JSONField(default=dict)
    position = models.PositiveIntegerField(null=True)
    excluded = models.BooleanField(default=False)
    email_status = models.CharField(max_length=32, default="deferred")
    phone_status = models.CharField(max_length=32, default="deferred")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["job", "person"], name="unique_discovered_person"
            ),
            models.UniqueConstraint(
                fields=["job", "position"], name="unique_commercial_position"
            ),
            models.UniqueConstraint(
                fields=["job", "contact"], name="unique_canonical_buyer"
            ),
        ]


class Identity(Record):
    tenant = models.CharField(max_length=120, default="simulation")
    kind = models.CharField(max_length=20)
    value = models.CharField(max_length=254)
    contact = models.ForeignKey(Contact, models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "kind", "value"], name="buyer_alias"
            )
        ]


class Operation(Record):
    buyer = models.ForeignKey(Buyer, models.PROTECT, related_name="operations")
    kind = models.CharField(max_length=20)
    key = models.CharField(max_length=64, unique=True)
    at = models.DateTimeField()
    reserved = models.PositiveIntegerField(default=0)
    consumed = models.PositiveIntegerField(default=0)
    state = models.CharField(max_length=20)
    receipt = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(reserved=0) | Q(consumed=0),
                name="contacts_exclusive_charge",
            )
        ]


class Event(Record):
    job = models.ForeignKey(
        Discovery, models.PROTECT, related_name="history", null=True
    )
    kind = models.CharField(max_length=40, db_index=True)
    at = models.DateTimeField()
    data = models.JSONField(default=dict)
    key = models.UUIDField(null=True, unique=True)
