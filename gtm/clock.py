from datetime import datetime

from django.conf import settings
from django.utils import timezone


def now():
    value = settings.CALIBRE_PREVIEW_TIME
    return datetime.fromisoformat(value) if value else timezone.now()
