import json

from django.core.management.base import BaseCommand

from gtm.dialer.media import asset_path, fingerprint, hidden
from gtm.dialer.models import Recording


class Command(BaseCommand):
    help = "Print a private manifest of dialer audio and verify the current files by checksum."

    def handle(self, *args, **options):
        for recording in Recording.objects.order_by("attempt_id").iterator():
            path = asset_path(recording)
            condition = "hidden" if hidden(recording) or recording.status in {"deleting", "deleted", "quarantined"} else "no_file_expected"
            if condition != "hidden" and recording.checksum:
                condition = "verified" if path.is_file() and fingerprint(path) == recording.checksum else "missing_or_corrupt"
            self.stdout.write(json.dumps({
                "attempt": str(recording.attempt_id), "asset": recording.relative_path,
                "checksum": recording.checksum, "condition": condition,
            }))
