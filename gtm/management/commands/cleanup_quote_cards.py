from datetime import timedelta

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from gtm.linkedin.models import Material, QuoteCard, QuoteCardProfile


class Command(BaseCommand):
    help = "Remove unapplied previews older than 30 days and abandoned quote files older than a day."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, dry_run, **options):
        now = timezone.now()
        expired = QuoteCard.objects.filter(material=None, created_at__lt=now - timedelta(days=30))
        for pk in expired.values_list("pk", flat=True).iterator():
            with transaction.atomic():
                card = expired.select_for_update().filter(pk=pk).first()
                if card:
                    self.stdout.write(f"Expired preview {pk}")
                    if not dry_run:
                        card.delete()
        for root in ("linkedin/avatars", "linkedin/quote-cards"):
            if not default_storage.exists(root):
                continue
            for folder in default_storage.listdir(root)[0]:
                directory = f"{root}/{folder}"
                for name in default_storage.listdir(directory)[1]:
                    path = f"{directory}/{name}"
                    if not name.endswith(".png") or default_storage.get_modified_time(path) >= now - timedelta(
                        days=1
                    ):
                        continue
                    if (
                        QuoteCard.objects.filter(file=path).exists()
                        or Material.objects.filter(file=path).exists()
                        or QuoteCardProfile.objects.filter(avatar=path).exists()
                    ):
                        continue
                    self.stdout.write(f"Unreferenced {path}")
                    if not dry_run:
                        default_storage.delete(path)
