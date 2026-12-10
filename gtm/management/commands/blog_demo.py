from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from gtm.blog import fixtures, handoff, jobs, services
from gtm.clock import now


class Command(BaseCommand):
    help = "Prepare the seven synthetic Blog briefs and approve three fixture articles."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="preview")
        parser.add_argument("--mock-publication", action="store_true")

    def handle(self, *args, **options):
        owner = get_user_model().objects.filter(username=options["username"], is_active=True).first()
        if not owner:
            raise CommandError("Create the synthetic operator with manage.py demo first.")
        at = now()
        date = timezone.localdate(at)
        config = services.configuration(owner)
        if config.site_host and not config.site_host.endswith(".test"):
            raise CommandError("Use an isolated fixture database for the Blog demo.")
        articles = fixtures.seed(owner, date)
        for candidate in articles[:3]:
            with transaction.atomic():
                item = services.locked_article(owner, candidate.pk)
                if not item.current_id:
                    jobs.queue_draft(item, owner, date)
        jobs.drain(at, limit=24)
        for candidate in articles[:3]:
            with transaction.atomic():
                item = services.locked_article(owner, candidate.pk)
                handoff.approve(item, owner, item.current_id, date)
                handoff.build_export(item, owner, item.current_id, "review", date)
        self.stdout.write("Blog fixture preview: seven proposed briefs and three approved review packages.")
        if options["mock_publication"]:
            config.refresh_from_db()
            services.save_settings(owner, {
                "version": config.version, "site_ready": True, "site_host": "blog.example.test", "scheduling": False,
                "destinations": {"fit": {"url": "https://blog.example.test/services/free-fit-check",
                                         "checked": True, "rechecked": True}},
            }, date)
            with transaction.atomic():
                item = services.locked_article(owner, articles[0].pk)
                export = handoff.build_export(item, owner, item.current_id, "production", date)
                live = handoff.confirm_publication(item, owner, {
                    "revision": item.current_id, "export": export.pk, "previous": item.live_id,
                    "url": "https://blog.example.test/blog/removable-saas-spend", "published_at": at,
                    "accessible": True, "links_work": True, "crawlability": "not_applicable",
                    "canonical": "not_applicable", "sitemap": "not_applicable",
                }, at)
                if not live.measurements.exists():
                    handoff.record_measurement(live, owner, {
                        "observed_on": date, "impressions": 28, "clicks": 3, "qualified_inquiries": 1,
                        "attribution": "buyer_reported", "evidence": "Synthetic buyer cited the cost worksheet.",
                        "notes": "Synthetic measurement snapshot for the mocked handoff.",
                    }, date)
            self.stdout.write(f"Mocked handoff recorded at {live.url}. Open /blog/{articles[0].pk}/.")
