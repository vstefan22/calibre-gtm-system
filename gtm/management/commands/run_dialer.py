from datetime import timedelta
from time import sleep

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from gtm.clock import now
from gtm.dialer.apollo import dispatch_apollo
from gtm.dialer.media import reconcile_recording, run_media_job
from gtm.dialer.models import Attempt
from gtm.dialer.services import cancel_reservation
from gtm.dialer.voice import reconcile


def recover_one():
    at = now()
    wall = timezone.now()
    attempts = Attempt.objects.filter(line_open=True).filter(
        Q(authorized_at__isnull=False) | Q(expires_at__lte=wall),
    ).order_by("reconciled_at", "created_at")
    for attempt in attempts[:5]:
        if attempt.authorized_at is None:
            cancel_reservation(attempt.operator, attempt.pk, at)
        else:
            current = reconcile(attempt, at)
            if current.line_open:
                reconcile_recording(current, at)
    for attempt in Attempt.objects.filter(
        recording__status__in=["requested", "capturing", "stopping"], ended_at__gte=at - timedelta(days=2),
    ).order_by("-ended_at")[:5]:
        reconcile_recording(attempt, at)


class Command(BaseCommand):
    help = "Reconcile calls or process private media in separate local workers."

    def add_arguments(self, parser):
        workers = parser.add_mutually_exclusive_group()
        workers.add_argument("--media", action="store_true")
        workers.add_argument("--apollo", action="store_true")
        parser.add_argument("--loop", action="store_true")

    def handle(self, *args, **options):
        while True:
            if options["media"]:
                busy = run_media_job(mode=settings.DIALER_MODE)
            elif options["apollo"]:
                busy = dispatch_apollo()
            else:
                recover_one()
                busy = False
            if not options["loop"]:
                return
            if not busy:
                sleep(3)
