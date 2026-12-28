from django.db import models as m

from gtm.models import Record


class Config(m.Model):
    mode = m.CharField(primary_key=True, max_length=16)
    paused = m.BooleanField(default=False)
    scheduled = m.BooleanField(default=False)
    requested = m.DateField(null=True)
    concurrency = m.PositiveSmallIntegerField(default=8)
    interval = m.PositiveIntegerField(default=2)
    pages = m.PositiveSmallIntegerField(default=6)
    model = m.CharField(max_length=120, blank=True)
    daily = m.PositiveIntegerField(default=0)
    per_import = m.PositiveIntegerField(default=0)


class Batch(Record):
    mode = m.CharField(max_length=16)
    key = m.CharField(max_length=64, unique=True)
    name = m.CharField(max_length=255)
    payload = m.BinaryField()
    column = m.PositiveIntegerField()
    total = m.PositiveIntegerField()
    processed = m.PositiveIntegerField(default=0)
    cancelled = m.BooleanField(default=False)


class Candidate(Record):
    """One independently screened property. The row also owns its single durable job."""

    batch = m.ForeignKey(Batch, m.PROTECT)
    url = m.CharField(max_length=500, unique=True)
    final = m.CharField(max_length=500, blank=True)
    name = m.CharField(max_length=160, blank=True)
    country = m.CharField(max_length=2, blank=True)
    identity = m.CharField(max_length=64, blank=True, db_index=True)
    status = m.CharField(max_length=20, default="imported", db_index=True)
    reason = m.TextField(blank=True)
    checked = m.DateTimeField(null=True)
    qualified = m.DateTimeField(null=True, db_index=True)
    due = m.DateTimeField(null=True, db_index=True)
    failures = m.PositiveSmallIntegerField(default=0)
    lease = m.UUIDField(null=True)
    version = m.PositiveIntegerField(default=0)


class ImportRow(m.Model):
    batch = m.ForeignKey(Batch, m.CASCADE, related_name="rows")
    number = m.PositiveIntegerField()
    raw = m.JSONField()
    candidate = m.ForeignKey(Candidate, m.PROTECT, null=True, related_name="entries")
    issue = m.TextField(blank=True)

    class Meta:
        unique_together = [("batch", "number")]


class Fetch(Record):
    candidate = m.ForeignKey(Candidate, m.PROTECT)
    attempt = m.UUIDField()
    url = m.TextField()
    status = m.IntegerField(null=True)
    detail = m.TextField()
    fingerprint = m.CharField(max_length=64, blank=True)


class Assessment(Record):
    candidate = m.ForeignKey(Candidate, m.PROTECT)
    key = m.CharField(max_length=64, unique=True)
    model = m.CharField(max_length=120)
    prompt = m.CharField(max_length=50)
    result = m.JSONField()
    sources = m.JSONField()


class Usage(Record):
    candidate = m.ForeignKey(Candidate, m.PROTECT)
    day = m.DateField(db_index=True)
    model = m.CharField(max_length=120)
    key = m.CharField(max_length=64)
    state = m.CharField(max_length=16, default="reserved")
    inputs = m.PositiveIntegerField(default=0)
    outputs = m.PositiveIntegerField(default=0)
    micros = m.BigIntegerField()


class Decision(Record):
    candidate = m.ForeignKey(Candidate, m.PROTECT)
    attempt = m.UUIDField(null=True)
    version = m.CharField(max_length=40, default="drupal-1")
    status = m.CharField(max_length=20)
    reason = m.TextField()
    evidence = m.JSONField()
    assessment = m.ForeignKey(Assessment, m.PROTECT, null=True)


class Review(Record):
    candidate = m.ForeignKey(Candidate, m.PROTECT)
    actor = m.CharField(max_length=160)
    action = m.CharField(max_length=20)
    reason = m.TextField()
    evidence = m.JSONField()


class Release(Record):
    candidate = m.OneToOneField(Candidate, m.PROTECT)
    company = m.OneToOneField("gtm.Company", m.PROTECT)
    identity = m.CharField(max_length=64, unique=True)
    day = m.DateField()
    slot = m.PositiveSmallIntegerField()

    class Meta:
        unique_together = [("day", "slot")]
        constraints = [
            m.CheckConstraint(
                condition=m.Q(slot__range=(1, 10)), name="drupal_ten_daily_slots"
            )
        ]
