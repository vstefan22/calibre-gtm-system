"""Exercise provider boundaries without making network calls or configuring keys."""

import json
from unittest.mock import patch

from django.test import TestCase, override_settings

from . import ai, imports, services, sites
from .models import Candidate, Usage
from .tests import AT


@override_settings(DRUPAL_MODE="simulation")
class ProviderTests(TestCase):
    def setUp(self):
        data = b"website\narchive.example\n"
        imports.submit(data, "fixture.csv", imports.inspect(data))
        imports.stage()
        self.c = Candidate.objects.get()

    @override_settings(
        DRUPAL_MODE="controlled", DRUPAL_MODELS={"stub": [1, 2]}, DRUPAL_KEY=True
    )
    def test_mocked_assessment_and_cache(self):
        cfg = services.config()
        cfg.model = "stub"
        cfg.daily = cfg.per_import = 100
        cfg.save()
        pages = [
            dict(
                url=self.c.url,
                text="Archive Association. Headquarters in US. Educational programs.",
            )
        ]
        result = ai.simulate(pages)
        response = {
            "output": [
                {"content": [{"type": "output_text", "text": json.dumps(result)}]}
            ],
            "usage": {"input_tokens": 1000, "output_tokens": 200},
        }
        with patch.object(ai, "request_json", return_value=response) as request:
            first = ai.assess(self.c, cfg, pages, AT)
            second = ai.assess(self.c, cfg, pages, AT)
            request.assert_called_once()
            self.assertEqual(first, second)
            self.assertFalse(request.call_args.kwargs["data"]["store"])
            self.assertNotIn("tools", request.call_args.kwargs["data"])
            self.assertEqual(Usage.objects.get().micros, 1400)
        result["quotes"][0]["quote"] = "fabricated"
        self.assertRaisesMessage(
            sites.Stop, "quote does not match", ai.validate, result, pages
        )

    def test_blocked_crawler_does_not_fetch_property(self):
        cfg = services.config()
        cfg.mode = "controlled"
        self.c.lease = self.c.pk
        with (
            override_settings(DRUPAL_CONTACT="operator.example"),
            patch.object(sites.time, "sleep"),
            patch.object(
                sites, "retrieve", return_value=(200, {}, b"User-agent: *\nDisallow: /")
            ) as read,
        ):
            self.assertRaisesMessage(
                sites.Stop, "robots policy", sites.Reader(self.c, cfg).read, self.c.url
            )
            read.assert_called_once()
            self.assertTrue(read.call_args.args[0].endswith("/robots.txt"))

    def test_follow_only_relevant_pages_and_validate_header(self):
        cfg = services.config()
        self.c.lease = self.c.pk
        document = b'<p>Public resources</p><a href="/about">About</a><a href="https://other.example/services">Partners</a><script>ignored</script>'
        with patch.object(
            sites,
            "fixture",
            side_effect=[
                (200, {"X-Generator": "Drupal 7 (https://drupal.org)"}, document),
                (200, {}, b"<h1>Archive Association</h1>"),
            ],
        ) as read:
            evidence = {}
            pages = sites.Reader(self.c, cfg).collect(evidence, None)
        self.assertEqual(read.call_count, 2)
        self.assertEqual(evidence["version"], "pass")
        self.assertNotIn("ignored", pages[0]["text"])
        self.assertEqual(pages[1]["url"], "https://archive.example/about")

    def test_operator_cannot_override_conflicting_version(self):
        cfg = services.config()
        self.c.lease = self.c.pk
        with patch.object(
            sites,
            "fixture",
            return_value=(200, {"X-Generator": "Drupal 10"}, b"Archive"),
        ):
            self.assertRaisesMessage(
                sites.Stop,
                "Conflicting",
                sites.Reader(self.c, cfg).collect,
                {},
                self.c.url,
            )

    def test_cancel_and_restart_keep_original_row(self):
        from django.contrib.auth import get_user_model

        self.client.force_login(get_user_model().objects.create_user("operator"))
        for action, expected in [("cancel", "cancelled"), ("restart", "imported")]:
            response = self.client.post(
                "/api/drupal/controls/",
                {"action": action, "batch": str(self.c.batch_id)},
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 202)
            self.c.refresh_from_db()
            self.assertEqual(self.c.status, expected)
        self.assertEqual(self.c.entries.count(), 1)

    def test_matching_name_at_different_domain_needs_review(self):
        from gtm.models import Company

        Company.objects.create(
            identity_key="other",
            domain="other.example",
            name="Archive Association",
            country="US",
        )
        services.config()
        services.process(services.claim(1)[0], services.config(), AT)
        self.c.refresh_from_db()
        self.assertEqual(self.c.status, "review")
        self.assertIn("another domain", self.c.reason)
