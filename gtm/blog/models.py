from django.conf import settings
from django.db import models
from django.db.models import Q

from gtm.models import Offer, Record


class Suitability(models.TextChoices):
    PROFESSIONAL = "professional", "Professional"
    PERSONAL = "personal", "Personal"
    UNKNOWN = "unknown", "Needs suitability review"


class Access(models.TextChoices):
    PUBLIC = "public", "Public"
    PRIVATE = "private", "Private"
    CLEARED = "cleared", "Approved for public use"


class BlogSettings(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    version = models.PositiveIntegerField(default=1)
    site_ready = models.BooleanField(default=False)
    site_host = models.CharField(max_length=253, blank=True)
    scheduling = models.BooleanField(default=True)
    cadence_days = models.PositiveSmallIntegerField(default=7)
    launch_batch = models.PositiveSmallIntegerField(default=3)
    destinations = models.JSONField(default=dict)
    source_ids = models.JSONField(default=list)


class VoiceVersion(Record):
    settings = models.ForeignKey(BlogSettings, on_delete=models.PROTECT, related_name="voices")
    number = models.PositiveIntegerField()
    samples = models.JSONField(default=list)
    guidance = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["settings", "number"], name="blog_voice_version")]


class LibrarySources(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(retired=False)


class Source(Record):
    objects = LibrarySources()
    retired = models.BooleanField(default=False, editable=False)

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    previous = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    kind = models.CharField(max_length=20, choices=[
        ("note", "Note"), ("primary", "Primary public source"), ("case", "Project material"),
        ("offer", "Approved offer facts"), ("asset", "Asset"), ("lead", "Research lead"),
    ])
    title = models.CharField(max_length=200)
    url = models.URLField(max_length=1000, blank=True)
    excerpt = models.TextField(blank=True)
    locator = models.CharField(max_length=300, blank=True)
    provenance = models.CharField(max_length=300)
    suitability = models.CharField(max_length=16, choices=Suitability, default=Suitability.UNKNOWN)
    access = models.CharField(max_length=12, choices=Access, default=Access.PRIVATE)
    permission = models.CharField(max_length=300, blank=True)
    checked_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True)
    file = models.FileField(upload_to="blog/assets/%Y/%m/", blank=True)
    filename = models.CharField(max_length=200, blank=True)
    alt = models.CharField(max_length=250, blank=True)
    fixture = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["previous"], name="blog_source_single_successor")]


class Brief(Record):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    key = models.CharField(max_length=250)
    version = models.PositiveIntegerField(default=1)
    title = models.CharField(max_length=220)
    reader = models.CharField(max_length=200)
    question = models.TextField()
    takeaway = models.TextField()
    category = models.CharField(max_length=24, choices=[
        ("decision", "Decision guide"), ("engineering", "Engineering guide"), ("industry", "Industry guide"),
    ])
    offer = models.CharField(max_length=16, choices=Offer, blank=True)
    offer_stage = models.CharField(max_length=24, blank=True)
    artifact = models.TextField()
    research_leads = models.JSONField(default=list)
    founder_inputs = models.JSONField(default=list)
    suitability = models.CharField(max_length=16, choices=Suitability, default=Suitability.UNKNOWN)
    overlap = models.ForeignKey("Article", on_delete=models.PROTECT, null=True, blank=True, related_name="update_suggestions")
    sources = models.ManyToManyField(Source, blank=True)
    linkedin = models.OneToOneField("linkedin.Brief", on_delete=models.PROTECT, null=True, blank=True)
    fixture = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "key"], name="blog_brief_identity")]


class CurrentArticles(models.Manager):
    def get_queryset(self):
        return super().get_queryset().filter(brief__offer__in=["", *Offer.values])


class Article(Record):
    objects = CurrentArticles()

    class State(models.TextChoices):
        BRIEF = "brief", "Brief"
        DRAFTING = "drafting", "Drafting"
        CHECKING = "checking", "Fact-checking"
        NEEDS_INPUT = "needs_input", "Needs input"
        REVIEW = "review", "Ready for review"
        APPROVED = "approved", "Approved"

    brief = models.OneToOneField(Brief, on_delete=models.PROTECT, related_name="article")
    state = models.CharField(max_length=16, choices=State, default=State.BRIEF)
    current = models.ForeignKey("Revision", on_delete=models.PROTECT, null=True, related_name="+")
    active_run = models.ForeignKey("Run", on_delete=models.PROTECT, null=True, related_name="+")
    live = models.ForeignKey("Publication", on_delete=models.PROTECT, null=True, related_name="+")
    reason = models.TextField(blank=True)


class Revision(Record):
    article = models.ForeignKey(Article, on_delete=models.PROTECT, related_name="revisions")
    previous = models.ForeignKey("self", on_delete=models.PROTECT, null=True)
    number = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    voice = models.ForeignKey(VoiceVersion, on_delete=models.PROTECT)
    copy = models.JSONField()
    inputs = models.JSONField(default=dict)
    fixture = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["article", "number"], name="blog_revision_number")]


class RunQuerySet(models.QuerySet):
    def current(self):
        return self.filter(Q(article=None) | Q(article__in=Article.objects.all()))


class Run(Record):
    objects = RunQuerySet.as_manager()

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    article = models.ForeignKey(Article, on_delete=models.PROTECT, null=True, related_name="runs")
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT, null=True, related_name="runs")
    key = models.CharField(max_length=150)
    stage = models.CharField(max_length=12)
    status = models.CharField(max_length=16, default="queued")
    provider = models.CharField(max_length=16)
    model = models.CharField(max_length=100, blank=True)
    inputs = models.JSONField()
    output = models.JSONField(default=dict)
    error = models.TextField(blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    lease = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "key"], name="blog_run_operation")]


class Attempt(Record):
    run = models.ForeignKey(Run, on_delete=models.PROTECT, related_name="history")
    number = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=16, default="running")
    evidence = models.JSONField(default=dict)
    usage = models.JSONField(default=dict)
    error = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["run", "number"], name="blog_attempt_number")]


class DailyBudget(models.Model):
    day = models.DateField(unique=True)
    reserved_microusd = models.PositiveBigIntegerField(default=0)


class Review(Record):
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT, related_name="reviews")
    run = models.OneToOneField(Run, on_delete=models.PROTECT)
    cleared = models.BooleanField(default=False)
    checked_on = models.DateField(null=True)
    reasons = models.JSONField(default=list)


class Claim(Record):
    review = models.ForeignKey(Review, on_delete=models.PROTECT, related_name="claims")
    wording = models.TextField()
    locator = models.CharField(max_length=100)
    kind = models.CharField(max_length=24)
    finding = models.CharField(max_length=30)
    rationale = models.TextField()
    source = models.ForeignKey(Source, on_delete=models.PROTECT, null=True)
    context = models.TextField(blank=True)
    evidence_excerpt = models.TextField(blank=True)
    calculation = models.JSONField(null=True)
    recheck_on = models.DateField(null=True)


class Approval(Record):
    revision = models.OneToOneField(Revision, on_delete=models.PROTECT, related_name="approval")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    review = models.ForeignKey(Review, on_delete=models.PROTECT)


class Feedback(Record):
    article = models.ForeignKey(Article, on_delete=models.PROTECT, related_name="feedback")
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT, null=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=20)
    text = models.TextField()


class Export(Record):
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT, related_name="exports")
    fingerprint = models.CharField(max_length=64)
    mode = models.CharField(max_length=12)
    contents = models.TextField()
    destinations = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["revision", "fingerprint"], name="blog_export_identity")]


class Publication(Record):
    export = models.ForeignKey(Export, on_delete=models.PROTECT)
    article = models.ForeignKey(Article, on_delete=models.PROTECT, related_name="publications")
    previous = models.ForeignKey("self", on_delete=models.PROTECT, null=True)
    url = models.URLField(max_length=1000)
    published_at = models.DateTimeField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    checklist = models.JSONField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["article"], condition=Q(previous__isnull=True), name="blog_publication_root"),
            models.UniqueConstraint(fields=["previous"], name="blog_publication_single_successor"),
        ]


class Measurement(Record):
    publication = models.ForeignKey(Publication, on_delete=models.PROTECT, related_name="measurements")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    observed_on = models.DateField()
    metrics = models.JSONField()
    attribution = models.CharField(max_length=20, default="unknown")
    evidence = models.TextField(blank=True)
    notes = models.TextField(blank=True)


class LinkedInShare(Record):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    key = models.CharField(max_length=100)
    material = models.OneToOneField("linkedin.Material", on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "key"], name="blog_linkedin_share")]
