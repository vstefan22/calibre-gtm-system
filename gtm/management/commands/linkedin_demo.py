from datetime import date
from secrets import token_urlsafe

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.test import override_settings

from gtm.clock import now
from gtm.linkedin.chatgpt import PROVIDER, selected_provider
from gtm.linkedin.fixtures import seed_material
from gtm.linkedin.jobs import advance, queue_week
from gtm.linkedin.models import Run
from gtm.linkedin.services import next_monday


class Command(BaseCommand):
    help = "Prepare a synthetic LinkedIn weekly batch with the offline editorial provider."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="preview")
        parser.add_argument("--monday", type=date.fromisoformat)

    @override_settings(LINKEDIN_EDITORIAL_PROVIDER="fixture")
    def handle(self, *args, **options):
        at = now()
        monday = options["monday"] or next_monday(at)
        if monday.weekday() != 0:
            raise CommandError("--monday must be a Monday.")
        owner, created = get_user_model().objects.get_or_create(username=options["username"])
        if created:
            password = token_urlsafe(16)
            owner.set_password(password)
            owner.save(update_fields=["password"])
            self.stdout.write(f"Local fixture credentials: {owner.username} / {password}")
        if (selected_provider(owner) == PROVIDER
                or Run.objects.filter(batch__owner=owner, batch__monday=monday, provider=PROVIDER).exists()):
            raise CommandError("Choose a separate fixture user for the offline demo.")
        voice, _ = seed_material(owner)
        run = queue_week(owner, monday, voice_id=voice.pk, manual=True)
        for _ in range(30):
            if not advance(run.batch_id, at):
                break
        run.refresh_from_db()
        count = run.batch.slots.filter(state="ready").count()
        self.stdout.write(f"{monday}: {count}/7 ready; run {run.status}. Open /linkedin/?week={monday}")
