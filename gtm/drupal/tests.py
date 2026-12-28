from datetime import datetime, timedelta, timezone

from django.test import TestCase, TransactionTestCase, override_settings

from gtm.crm.models import Prospect
from gtm.intake import latest_screen
from gtm.models import OfferAssignment, Suppression

from . import ai, imports, sites
from . import services as s
from .models import Assessment, Candidate, Release

AT = datetime(2026, 12, 7, 12, tzinfo=timezone.utc)


@override_settings(DRUPAL_MODE="simulation")
class DrupalTests(TestCase):
    def setUp(self):
        from gtm.crm.models import Campaign

        Campaign.objects.get_or_create(
            built_in_offer="drupal", defaults={"name": "Drupal 7 migration"}
        )
        self.cfg = s.config()

    def load(self, urls):
        data = ("website\n" + "\n".join(urls)).encode()
        batch = imports.submit(data, "sample", imports.inspect(data))
        while imports.stage():
            pass
        return batch

    def run_jobs(self, at=AT):
        while jobs := s.claim(8):
            for c in jobs:
                s.process(c, self.cfg, at)

    def test_bulk(self):
        urls = [f"domain-{i}.example" for i in range(10000)] + [
            "domain-1.example/?utm_source=csv",
            "bad",
            "domain-1.example/archive",
        ]
        batch = self.load(urls)
        self.assertEqual(batch, self.load(urls))
        self.assertEqual(Candidate.objects.count(), 10001)
        self.assertEqual(batch.rows.exclude(issue="").count(), 2)

    def test_pilot(self):
        cases = dict(
            personal="rejected",
            minimal="rejected",
            foreign="rejected",
            modern="rejected",
            hidden="review",
            conflict="review",
            timeout="retry",
            blocked="review",
            archive="qualified",
            uk="qualified",
        )
        self.load([f"{k}-{i}.example" for k in cases for i in range(10)])
        self.run_jobs()
        for k, v in cases.items():
            self.assertEqual(
                Candidate.objects.filter(
                    url__startswith=f"https://{k}-", status=v
                ).count(),
                10,
                k,
            )
        self.assertEqual(Assessment.objects.count(), 50)
        self.assertFalse(Prospect.objects.exists())

    def test_release(self):
        self.load(
            [f"buyer-{i}.example" for i in range(14)]
            + ["buyer-1.example/archive", "modern.example/legacy"]
        )
        self.run_jobs()
        Suppression.objects.create(
            scope="company", key="buyer-0.example", reason="permanent"
        )
        self.assertEqual(s.release(AT + timedelta(days=5), True), 0)
        self.assertEqual(s.release(AT, True), 10)
        self.assertEqual(s.release(AT, True), 0)
        self.assertEqual(s.release(AT + timedelta(days=1), True), 4)
        self.assertEqual(OfferAssignment.objects.count(), 14)
        self.assertEqual(Prospect.objects.count(), 14)
        self.assertEqual(
            latest_screen(Release.objects.first().company).reason, "drupal"
        )

    def test_refresh(self):
        self.load(["archive.example"])
        self.run_jobs()
        later = AT + timedelta(days=8)
        self.assertEqual(s.release(later, True), 0)
        self.run_jobs(later)
        self.assertEqual(s.release(later, True), 1)
        self.assertEqual(Assessment.objects.count(), 1)

    def test_technical(self):
        self.assertEqual(sites.detect(["dRuPaL 7.42"]), "pass")
        self.assertEqual(sites.detect(["Drupal 70"]), "fail")
        self.assertEqual(sites.detect(["Drupal 7", "WordPress"]), "conflict")
        self.assertRaises(
            sites.Stop,
            ai.validate,
            {"quotes": [{"page": 0, "quote": "invented"}]},
            [{"text": "page"}],
        )
        self.assertRaises(ValueError, imports.normalize, "127.0.0.1")

    def test_retry(self):
        self.load(["timeout.example"])
        self.run_jobs()
        for i in range(3):
            Candidate.objects.update(due=None)
            self.run_jobs()
        self.assertEqual(Candidate.objects.get().status, "review")

    def test_operator(self):
        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile

        from gtm.clock import now

        root = "/api/drupal/"
        self.assertEqual(self.client.get(root + "dashboard/").status_code, 403)
        self.client.force_login(get_user_model().objects.create_user("operator"))
        for endpoint in ("imports/preview/", "imports/"):
            response = self.client.post(
                root + endpoint,
                {
                    "file": SimpleUploadedFile(
                        "urls.csv", b"domain\nhidden.example\nbad\n"
                    )
                },
            )
            self.assertIn(response.status_code, [200, 202])
        imports.stage()
        self.run_jobs(now())
        for endpoint in ("imports/", "dashboard/", "candidates/", "settings/"):
            self.assertEqual(self.client.get(root + endpoint).status_code, 200)
        c = Candidate.objects.get()
        path = root + f"candidates/{c.pk}/"
        self.assertEqual(self.client.get(path).json()["status"], "review")
        data = dict(
            version=c.version,
            action="correct",
            reason="Operator confirms",
            observed=now().date().isoformat(),
            source="hidden.example/notice",
            excerpt="Running Drupal 7",
            documented=True,
        )
        self.assertEqual(
            self.client.post(
                path + "review/", data, content_type="application/json"
            ).status_code,
            202,
        )
        self.assertEqual(
            self.client.post(
                path + "review/", data, content_type="application/json"
            ).status_code,
            409,
        )
        self.run_jobs(now())
        self.assertEqual(self.client.get(path).json()["status"], "qualified")
        self.assertIn(
            b"hidden.example",
            b"".join(self.client.get(root + "export/").streaming_content),
        )

    def test_crm_rollback(self):
        from unittest.mock import patch

        from gtm.models import Company

        self.load(["valid.example"])
        self.run_jobs()
        with (
            patch.object(
                Prospect.objects, "create", side_effect=RuntimeError("failure")
            ),
            self.assertRaises(RuntimeError),
        ):
            s.release(AT, True)
        self.assertFalse(Company.objects.exists())
        self.assertFalse(Release.objects.exists())
        self.assertEqual(Candidate.objects.get().status, "qualified")

    def test_paid_request_protection(self):
        from unittest.mock import patch

        from gtm.linkedin.providers import ProviderUnavailable

        from .models import Usage

        self.load(["example.example"])
        c = Candidate.objects.get()
        with override_settings(
            DRUPAL_MODE="controlled",
            DRUPAL_MODELS={"unit-test": [1, 2]},
            DRUPAL_KEY=True,
        ):
            cfg = s.config()
            cfg.model = "unit-test"
            cfg.daily = cfg.per_import = 1
            cfg.save()
            pages = [
                {
                    "url": c.url,
                    "text": "Association. Headquarters in US. Educational programs.",
                }
            ]
            with patch.object(
                ai, "request_json", side_effect=ProviderUnavailable("timeout")
            ) as call:
                self.assertRaises(sites.Stop, ai.assess, c, cfg, pages, AT)
                call.assert_not_called()
                cfg.daily = cfg.per_import = 100
                cfg.save()
                self.assertRaises(sites.Stop, ai.assess, c, cfg, pages, AT)
                self.assertRaises(sites.Stop, ai.assess, c, cfg, pages, AT)
                call.assert_called_once()
                self.assertEqual(Usage.objects.get().state, "uncertain")

    def test_redirect(self):
        self.load(["redirect.example", "hidden.example", "modern.example/legacy"])
        self.run_jobs()
        self.assertEqual(
            Candidate.objects.get(url__contains="redirect").final,
            "https://destination.example/archive/",
        )
        self.assertEqual(Assessment.objects.count(), 2)

    def test_expired_lease(self):
        self.load(["archive.example"])
        stale = s.claim(1)[0]
        Candidate.objects.update(due=AT - timedelta(days=3650))
        current = s.claim(1)[0]
        s.process(current, self.cfg, AT)
        s.process(stale, self.cfg, AT)
        self.assertEqual(current.decision_set.count(), 1)


@override_settings(DRUPAL_MODE="simulation", CALIBRE_PREVIEW_TIME=AT.isoformat())
class BackgroundTests(TransactionTestCase):
    def test_concurrent_release(self):
        from concurrent.futures import ThreadPoolExecutor

        from django.core.management import call_command
        from django.db import connections

        from gtm.crm.models import Campaign
        from gtm.models import Enrollment, WorkItem

        Campaign.objects.get_or_create(
            built_in_offer="drupal", defaults={"name": "Drupal 7 migration"}
        )
        data = (
            "website\n" + "\n".join(f"site-{i}.example" for i in range(12))
        ).encode()
        imports.submit(data, "worker", imports.inspect(data))
        call_command("runworker", "--drupal")
        self.assertEqual(Candidate.objects.filter(status="qualified").count(), 12)

        def attempt(_):
            try:
                return s.release(AT, True)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(sum(pool.map(attempt, range(3))), 10)
        self.assertEqual(Release.objects.count(), 10)
        self.assertFalse(Enrollment.objects.exists())
        self.assertFalse(WorkItem.objects.exists())
