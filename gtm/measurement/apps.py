from django.apps import AppConfig
from django.db import transaction
from django.db.models.signals import post_save


def mark_pending():
    from .models import Checkpoint

    Checkpoint.objects.filter(name="worker", dirty=False).update(dirty=True)


def evidence_changed(sender, raw=False, **kwargs):
    if not raw:
        transaction.on_commit(mark_pending, robust=True)


class MeasurementConfig(AppConfig):
    name = "gtm.measurement"

    def ready(self):
        for model in (
            "crm.Activity",
            "crm.Deal",
            "gtm.TouchEvent",
            "gtm.WorkItem",
            "dialer.Attempt",
        ):
            post_save.connect(
                evidence_changed, sender=model, dispatch_uid="measurement." + model
            )
