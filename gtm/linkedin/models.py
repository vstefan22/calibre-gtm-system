from django.conf import settings
from django.db import models
from django.db.models import Q

from gtm.models import Record


class Voice(Record):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    label = models.CharField(max_length=100)
    default = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "label"], name="linkedin_voice_owner_label"),
            models.UniqueConstraint(fields=["owner"], condition=Q(default=True), name="linkedin_one_default_voice"),
        ]


class VoiceVersion(Record):
    voice = models.ForeignKey(Voice, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    reference_url = models.URLField(max_length=500, blank=True)
    samples = models.JSONField(default=list)
    preferences = models.JSONField(default=list)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["voice", "number"], name="linkedin_voice_version")]


class EditorialSettings(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    cutoff = models.TimeField(null=True, blank=True)


class Material(Record):
    class Kind(models.TextChoices):
        NOTE = "note", "Founder note"
        TRANSCRIPT = "transcript", "Transcript"
        CASE = "case", "Case material"
        PUBLIC = "public", "Public source"
        ASSET = "asset", "Asset"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    title = models.CharField(max_length=200)
    excerpt = models.TextField(blank=True)
    url = models.URLField(max_length=600, blank=True)
    provenance = models.CharField(max_length=300)
    retrieved_on = models.DateField(null=True, blank=True)
    access = models.CharField(max_length=16, default="available")
    permitted = models.BooleanField(default=False)
    author_confirmed = models.BooleanField(default=False)
    file = models.FileField(upload_to="linkedin/assets/%Y/%m/", blank=True)


class Batch(Record):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    monday = models.DateField()
    released_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "monday"], name="linkedin_one_batch_per_week")]


class Run(Record):
    batch = models.OneToOneField(Batch, on_delete=models.PROTECT, related_name="run")
    voice = models.ForeignKey(VoiceVersion, on_delete=models.PROTECT)
    provider = models.CharField(max_length=40)
    inputs = models.JSONField()
    stage = models.CharField(max_length=16, default="mine")
    status = models.CharField(max_length=16, default="queued")
    manual = models.BooleanField(default=False)
    error = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class RunStep(Record):
    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name="steps")
    stage = models.CharField(max_length=16)
    item = models.CharField(max_length=80)
    attempts = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, default="pending")
    output = models.JSONField(default=dict)
    error = models.TextField(blank=True)
    finished_at = models.DateTimeField(null=True)
    attempted_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "stage", "item"], name="linkedin_one_run_step")]


class Brief(Record):
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="briefs")
    angle = models.CharField(max_length=220)
    reader = models.CharField(max_length=160)
    takeaway = models.TextField()
    tags = models.JSONField(default=list)
    proposed_format = models.CharField(max_length=16)
    source_ids = models.JSONField(default=list)
    gaps = models.JSONField(default=list)
    date_sensitive = models.BooleanField(default=False)
    evergreen = models.BooleanField(default=False)
    position = models.PositiveSmallIntegerField(null=True)
    status = models.CharField(max_length=16, default="draft")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["batch", "angle"], name="linkedin_distinct_batch_angles")]


class Post(Record):
    brief = models.OneToOneField(Brief, on_delete=models.PROTECT, related_name="post")


class Revision(Record):
    style = models.JSONField(default=dict)
    post = models.ForeignKey(Post, on_delete=models.PROTECT, related_name="revisions")
    voice = models.ForeignKey(VoiceVersion, on_delete=models.PROTECT)
    previous = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    number = models.PositiveIntegerField()
    copy = models.TextField()
    quote_hook = models.TextField(blank=True)
    format = models.CharField(max_length=16)
    source_ids = models.JSONField(default=list)
    asset_ids = models.JSONField(default=list)
    claim_candidates = models.JSONField(default=list)
    date_sensitive = models.BooleanField(default=False)
    target_date = models.DateField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["post", "number"], name="linkedin_revision_number")]


class Review(Record):
    revision = models.OneToOneField(Revision, on_delete=models.PROTECT, related_name="review")
    decision = models.CharField(max_length=20)
    rationale = models.TextField()
    provider = models.CharField(max_length=40)


class Claim(Record):
    review = models.ForeignKey(Review, on_delete=models.PROTECT, related_name="claims")
    text = models.TextField()
    start = models.PositiveIntegerField()
    end = models.PositiveIntegerField()
    kind = models.CharField(max_length=16)
    source = models.ForeignKey(Material, on_delete=models.PROTECT, null=True)
    finding = models.CharField(max_length=16)
    rationale = models.TextField()


class Slot(Record):
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="slots")
    day = models.DateField()
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT, null=True, related_name="selected_slots")
    approved = models.ForeignKey(Revision, on_delete=models.PROTECT, null=True, related_name="+")
    version = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=20, default="empty")
    reason = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "day"], name="linkedin_unique_slot_day"),
            models.UniqueConstraint(fields=["revision"], condition=Q(revision__isnull=False), name="linkedin_unique_selected_revision"),
        ]


class ScheduleConfirmation(Record):
    slot = models.ForeignKey(Slot, on_delete=models.PROTECT, related_name="confirmations")
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT)
    day = models.DateField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)


class Feedback(Record):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, null=True)
    slot = models.ForeignKey(Slot, on_delete=models.PROTECT, null=True)
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT, null=True)
    voice = models.ForeignKey(Voice, on_delete=models.PROTECT, null=True)
    kind = models.CharField(max_length=20)
    text = models.TextField(blank=True)
    decision = models.CharField(max_length=16, default="recorded")


class QuoteCardProfile(Record):
    voice = models.OneToOneField(Voice, on_delete=models.PROTECT)
    display_name = models.CharField(max_length=100)
    handle = models.CharField(max_length=64)
    avatar = models.FileField(blank=True, max_length=180)
    avatar_digest = models.CharField(max_length=64, blank=True)
    auto_generate = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)


class QuoteCard(Record):
    source_revision = models.ForeignKey(Revision, on_delete=models.PROTECT, related_name="cards")
    profile = models.ForeignKey(QuoteCardProfile, on_delete=models.PROTECT)
    profile_snapshot = models.JSONField()
    quote = models.TextField(blank=True)
    quote_source = models.CharField(max_length=16)
    template_key = models.CharField(max_length=32)
    template_version = models.PositiveIntegerField()
    render_key = models.CharField(max_length=64)
    status = models.CharField(max_length=16, db_index=True)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt = models.DateTimeField(null=True)
    file = models.FileField(blank=True, max_length=180)
    digest = models.CharField(max_length=64, blank=True)
    error_code = models.CharField(max_length=32, blank=True)
    material = models.OneToOneField(Material, null=True, on_delete=models.PROTECT)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    confirmed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source_revision", "render_key"], name="linkedin_card_once"),
        ]


class WritingStyle(Record):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    channel = models.CharField(max_length=12)
    slug = models.SlugField()
    version = models.PositiveIntegerField()
    profile = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "channel", "slug", "version"], name="writing_style_version")
        ]
