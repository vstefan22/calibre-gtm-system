import os
from datetime import datetime

from django.utils import timezone


def now():
    value = os.getenv("CALIBRE_PREVIEW_TIME")
    return datetime.fromisoformat(value) if value else timezone.now()
