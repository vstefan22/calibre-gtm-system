import os
import tomllib
from pathlib import Path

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
    "django.contrib.sessions", "django.contrib.messages", "django.contrib.staticfiles", "rest_framework", "gtm", "gtm.crm", "gtm.linkedin",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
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
LINKEDIN_EDITORIAL_PROVIDER = os.getenv("CALIBRE_LINKEDIN_PROVIDER", "fixture")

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
