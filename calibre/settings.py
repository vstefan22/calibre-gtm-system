import json
import os
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parent.parent
try:
    with (BASE_DIR / ".calibre-local.toml").open("rb") as config:
        local = tomllib.load(config)
except FileNotFoundError:
    local = {}

database = local.get("database", {})
CALIBRE_PREVIEW_TIME = os.getenv("CALIBRE_PREVIEW_TIME", local.get("preview_time"))
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "calibre-local-synthetic-preview-only")
DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]", "testserver"]
ROOT_URLCONF = "calibre.urls"
INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes",
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "rest_framework", "gtm", "gtm.crm", "gtm.linkedin", "gtm.dialer", "gtm.networking", "gtm.blog",
    "gtm.drupal", "gtm.rescue", "gtm.saas", "gtm.measurement", "gtm.contacts",

]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "gtm.dialer.middleware.PublicVoiceRoutes",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "NAME": os.getenv("PGDATABASE", database.get("name", "calibre")),
    "USER": os.getenv("PGUSER", database.get("user", "calibre")),
    "PASSWORD": os.getenv("PGPASSWORD", ""),
    "HOST": os.getenv("PGHOST", database.get("host", "127.0.0.1")),
    "PORT": os.getenv("PGPORT", database.get("port", "5432")),
}}
TIME_ZONE = "Europe/Amsterdam"
USE_TZ = True
STATIC_URL = "/static/"
FRONTEND_DIST_ROOT = BASE_DIR / "frontend" / "dist"
FRONTEND_ASSETS = FRONTEND_DIST_ROOT / "assets"
STATICFILES_DIRS = [("ui/assets", FRONTEND_ASSETS)] if FRONTEND_ASSETS.is_dir() else []
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
LOGIN_URL = "login"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}

# Editorial uploads are streamed through authenticated views, with no public media route.
MEDIA_ROOT = os.getenv("CALIBRE_PRIVATE_MEDIA", str(BASE_DIR / ".private-media"))
LINKEDIN_EDITORIAL_PROVIDER = "disabled"  # Only tests and the explicit demo command opt into fixtures.

CHATGPT_EDITORIAL_ORIGIN = os.getenv("CALIBRE_CHATGPT_ORIGIN", "http://127.0.0.1:8000")
CHATGPT_EDITORIAL_STORAGE = os.getenv("CALIBRE_CHATGPT_STORAGE", str(BASE_DIR / ".chatgpt-editorial"))
CHATGPT_EDITORIAL_MODELS = {
    "mine": os.getenv("CALIBRE_LINKEDIN_RESEARCH_MODEL"),
    "write": os.getenv("CALIBRE_LINKEDIN_WRITER_MODEL"),
    "review": os.getenv("CALIBRE_LINKEDIN_REVIEW_MODEL"),
}
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"chatgpt_callback": {"()": "gtm.linkedin.chatgpt.CallbackLogFilter"}},
    "formatters": {"server": {"()": "django.utils.log.ServerFormatter", "format": "[{server_time}] {message}", "style": "{"}},
    "handlers": {"server": {"class": "logging.StreamHandler", "formatter": "server", "filters": ["chatgpt_callback"]}},
    "loggers": {"django.server": {"handlers": ["server"], "level": "INFO", "propagate": False}},
}

# Outbound provider access requires explicit controlled or live configuration.
DIALER_MODE = os.getenv("CALIBRE_DIALER_MODE", "simulation")
DIALER_OPERATOR = os.getenv("CALIBRE_DIALER_OPERATOR", local.get("dialer", {}).get("operator", "preview"))
DIALER_SCOPE = os.getenv("CALIBRE_DIALER_SCOPE", "calibre")
DIALER_DESTINATIONS = tuple(os.getenv("CALIBRE_DIALER_DESTINATIONS", "US").split(","))
DIALER_TEST_NUMBERS = tuple(filter(None, os.getenv("CALIBRE_DIALER_TEST_NUMBERS", "").split(",")))
DIALER_PUBLIC_ORIGIN = os.getenv("CALIBRE_DIALER_PUBLIC_ORIGIN", "")
DIALER_REPLAY_RESPONSE = os.getenv("CALIBRE_DIALER_REPLAY_RESPONSE", "")
DIALER_ACCOUNT = os.getenv("CALIBRE_TWILIO_ACCOUNT_SID", "")
DIALER_APP = os.getenv("CALIBRE_TWILIO_APP_SID", "")
DIALER_KEY = os.getenv("CALIBRE_TWILIO_KEY_SID", "")
DIALER_KEY_SECRET = os.getenv("CALIBRE_TWILIO_KEY_SECRET", "")
DIALER_AUTH_TOKEN = os.getenv("CALIBRE_TWILIO_AUTH_TOKEN", "")
DIALER_CALLER_ID = os.getenv("CALIBRE_TWILIO_CALLER_ID", "")
DIALER_PAUSED = os.getenv("CALIBRE_DIALER_PAUSED") == "1"
DIALER_LIVE_APPROVED = os.getenv("CALIBRE_DIALER_LIVE_APPROVED") == "1"
DIALER_RECORDING_POLICY = os.getenv("CALIBRE_DIALER_RECORDING_POLICY", "")
DIALER_RETENTION_DAYS = int(os.getenv("CALIBRE_DIALER_RETENTION_DAYS", "0"))
DIALER_MEDIA_ROOT = os.getenv("CALIBRE_DIALER_MEDIA_ROOT", str(Path(MEDIA_ROOT) / "calls"))
DIALER_DELETION_ROOT = os.getenv("CALIBRE_DIALER_DELETION_ROOT", str(Path(DIALER_MEDIA_ROOT).parent / "call-deletions"))
DIALER_WHISPER_MODEL = os.getenv("CALIBRE_DIALER_WHISPER_MODEL", "")
DIALER_COACHING_MODEL = os.getenv("CALIBRE_DIALER_COACHING_MODEL", "")
DIALER_OPENAI_KEY = os.getenv("CALIBRE_DIALER_OPENAI_KEY", "")
DIALER_APOLLO_TENANT = os.getenv("CALIBRE_DIALER_APOLLO_TENANT", "")
DIALER_APOLLO_KEY = os.getenv("CALIBRE_DIALER_APOLLO_KEY", "")
DIALER_APOLLO_APPROVED = os.getenv("CALIBRE_DIALER_APOLLO_APPROVED") == "1"
DIALER_AI_APPROVED = os.getenv("CALIBRE_DIALER_AI_APPROVED") == "1"
DIALER_PUBLIC_HOST = urlsplit(DIALER_PUBLIC_ORIGIN).hostname if DIALER_PUBLIC_ORIGIN else None
if DIALER_PUBLIC_HOST:
    ALLOWED_HOSTS.append(DIALER_PUBLIC_HOST)
if DIALER_MODE in {"controlled", "live"}:
    DEBUG = False
    if SECRET_KEY == "calibre-local-synthetic-preview-only":
        raise RuntimeError("Set DJANGO_SECRET_KEY for controlled or live dialing.")

# Fixtures are the default. Live web discovery requires explicit metered configuration.
NETWORKING_PROVIDER = os.getenv("CALIBRE_NETWORKING_PROVIDER", "fixture")
NETWORKING_API_KEY = os.getenv("OPENAI_API_KEY", "")
NETWORKING_MODEL = os.getenv("CALIBRE_NETWORKING_MODEL", "gpt-5.4-mini")
NETWORKING_DAILY_PASSES = int(os.getenv("CALIBRE_NETWORKING_DAILY_PASSES", "0"))
NETWORKING_TOOL_CALLS = int(os.getenv("CALIBRE_NETWORKING_TOOL_CALLS", "6"))
NETWORKING_OUTPUT_TOKENS = int(os.getenv("CALIBRE_NETWORKING_OUTPUT_TOKENS", "6000"))
NETWORKING_SEARCH_CONTEXT = os.getenv("CALIBRE_NETWORKING_SEARCH_CONTEXT", "medium")

# Blog research is fixture-only unless the dedicated worker and spend limits are configured.
BLOG_PROVIDER = os.getenv("CALIBRE_BLOG_PROVIDER", local.get("blog", {}).get("provider", "fixture"))
BLOG_MODEL = os.getenv("CALIBRE_BLOG_MODEL", "gpt-5.4-mini")
BLOG_DAILY_MICROUSD = int(os.getenv("CALIBRE_BLOG_DAILY_MICROUSD", "0"))
BLOG_ATTEMPT_MICROUSD = int(os.getenv("CALIBRE_BLOG_ATTEMPT_MICROUSD", "0"))

# The preview is always synthetic unless an operator explicitly commissions read-only sources.
RESCUE_LIVE = os.getenv("CALIBRE_RESCUE_DISCOVERY", "fixture") == "live"
RESCUE_BRAVE_KEY = os.getenv("CALIBRE_RESCUE_BRAVE_KEY", "")
RESCUE_TAVILY_KEY = os.getenv("CALIBRE_RESCUE_TAVILY_KEY", "")
RESCUE_HISTORY_SOURCES = frozenset(filter(None, os.getenv("CALIBRE_RESCUE_HISTORY_SOURCES", "").split(",")))

# Live intake is opt-in and separate from outreach and every preview provider.
SAAS_MODE = os.getenv("CALIBRE_SAAS_MODE", "simulation")
SAAS_SCHEDULE = os.getenv("CALIBRE_SAAS_SCHEDULE") == "1"
SAAS_APOLLO_KEY = os.getenv("CALIBRE_SAAS_APOLLO_KEY", "")
SAAS_APOLLO_TENANT = os.getenv("CALIBRE_SAAS_APOLLO_TENANT", "")
SAAS_APOLLO_DAILY_PAGES = int(os.getenv("CALIBRE_SAAS_APOLLO_DAILY_PAGES", "0"))
SAAS_APOLLO_SALESFORCE_UID = os.getenv("CALIBRE_SAAS_APOLLO_SALESFORCE_UID", "")
SAAS_APOLLO_MONDAY_UID = os.getenv("CALIBRE_SAAS_APOLLO_MONDAY_UID", "")
SAAS_THEIRSTACK_KEYS = tuple(os.getenv(f"CALIBRE_SAAS_THEIRSTACK_KEY_{slot}", "") for slot in range(1, 5))
SAAS_THEIRSTACK_CREDITS = tuple(int(os.getenv(f"CALIBRE_SAAS_THEIRSTACK_CREDITS_{slot}") or "0") for slot in range(1, 5))

SAAS_OWNERSHIP_MODE = os.getenv("CALIBRE_SAAS_OWNERSHIP_MODE", "disabled")
if SAAS_OWNERSHIP_MODE not in {"disabled", "comparison", "enforced"}:
    raise ValueError("Invalid ownership mode")
SAAS_OWNERSHIP_CONTACT = os.getenv("CALIBRE_SAAS_OWNERSHIP_CONTACT", "")
SAAS_COMPANIES_HOUSE_KEY = os.getenv("CALIBRE_SAAS_COMPANIES_HOUSE_KEY", "")

# Read-only screening is opt-in and independent of every outbound adapter.
DRUPAL_MODE = os.getenv("CALIBRE_DRUPAL_MODE", "simulation")
if DRUPAL_MODE not in {"simulation", "controlled"}:
    raise ValueError("Invalid Drupal screening mode")
DRUPAL_MODELS = json.loads(os.getenv("CALIBRE_DRUPAL_MODELS", "{}"))
DRUPAL_CONTACT = os.getenv("CALIBRE_DRUPAL_CONTACT", "")
DRUPAL_KEY = os.getenv("OPENAI_API_KEY", "")
