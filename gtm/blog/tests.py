import json
from datetime import datetime, timedelta
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from gtm.linkedin import chatgpt
from gtm.linkedin.models import Batch, Brief as LinkedInBrief, Material
from gtm.linkedin.providers import ProviderUnavailable

from . import fixtures, handoff, jobs, services
from .models import Approval, Article, DailyBudget, Publication, Run, Source
from .providers import parse_response

AT = datetime.fromisoformat("2026-12-10T12:00:00+01:00")
DATE = AT.date()
CONFIG = dict(CALIBRE_PREVIEW_TIME=AT.isoformat(), BLOG_PROVIDER="fixture")
BASE = "/api/blog/"


@override_settings(**CONFIG)
class BlogTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user("blog-preview")
        self.other = get_user_model().objects.create_user("other-blog-operator")
        self.client = APIClient()
        self.client.force_login(self.owner)

    def post(self, url, data, status=200):
        response = self.client.post(BASE + url, data, format="json")
        self.assertEqual(response.status_code, status, getattr(response, "data", None))
        return response.json()

    def action(self, article, action, data=None, status=200):
        article.refresh_from_db()
        return self.post(f"articles/{article.pk}/{action}/", {"revision": article.current_id, **(data or {})}, status)

    def detail(self, article):
        response = self.client.get(BASE + f"articles/{article.pk}/")
        self.assertEqual(response.status_code, 200, getattr(response, "data", None))
        return response.json()

    def settings(self, **data):
        version = self.client.get(BASE + "settings/").json()["version"]
        return self.post("settings/", {"version": version, **data})

    def draft(self, index=0, approve=False):
        article = fixtures.seed(self.owner, DATE)[index]
        self.action(article, "draft", status=202)
        jobs.drain(AT)
        article.refresh_from_db()
        self.assertEqual(article.state, Article.State.REVIEW, self.detail(article))
        if approve:
            self.action(article, "approval")
        return article

    def handoff(self, article):
        self.settings(site_ready=True, site_host="blog.example.test", scheduling=False, destinations={
            "fit": {"url": "https://blog.example.test/fit", "checked": True},
        })
        export = self.action(article, "export", {"mode": "production"})
        params = {
            "export": export["id"], "url": "https://blog.example.test/blog/worksheet", "previous": None,
            "published_at": AT.isoformat(), "accessible": True, "links_work": True,
            "crawlability": "pending", "canonical": "checked", "sitemap": "not_applicable",
        }
        live = self.action(article, "publication", params)
        self.assertEqual(self.action(article, "publication", params)["id"], live["id"])
        return live, export

    def test_retirement_clears_fixture_sources_and_settings(self):
        from importlib import import_module
        from django.apps import apps
        from django.db import connection
        from .models import Brief

        brief = Brief.objects.create(owner=self.owner, key="launch-4", offer="adobe", fixture=True)
        source = Source.objects.create(owner=self.owner, kind="offer", fixture=True)
        brief.sources.add(source)
        config = services.configuration(self.owner)
        config.destinations = {"adobe": {}, "fit": {}}
        config.source_ids = [str(source.pk)]
        config.save()
        migration = import_module("gtm.blog.migrations.0005_retire_commerce_offer")
        migration.retire_blog_content(apps, connection.schema_editor())
        config.refresh_from_db()
        self.assertEqual(config.destinations, {"fit": {}})
        self.assertFalse(config.source_ids)
        self.assertFalse(Source.objects.filter(pk=source.pk).exists())
        self.assertTrue(Source._base_manager.filter(pk=source.pk).exists())

    def test_retired_launch_slot_is_skipped_on_reseed(self):
        from .models import Brief

        old = Brief.objects.create(owner=self.owner, key="launch-4", offer="adobe", fixture=True)
        article = Article.objects.create(brief=old)
        first = fixtures.seed(self.owner, DATE)
        self.assertEqual(first, fixtures.seed(self.owner, DATE))
        self.assertEqual([item.brief.key for item in first], [f"launch-{n}" for n in (1, 2, 3, 5, 6, 7)])
        self.assertEqual(first[3].brief.offer, "rescue")
        self.assertEqual(len(self.client.get(BASE).json()["articles"]), 6)
        self.assertEqual(self.client.get(BASE + f"articles/{article.pk}/").status_code, 404)

    def test_seed_draft_approval_and_mock_publication_with_edit(self):
        article = self.draft(approve=True)
        self.assertEqual(len(fixtures.seed(self.owner, DATE)), 6)
        queue = self.client.get(BASE).json()
        self.assertEqual({item["brief"]["offer"] for item in queue["articles"]}, {"fit", "prebuilt", "drupal", "rescue", ""})
        self.assertFalse(queue["settings"]["site_ready"])
        self.assertEqual(queue["settings"]["launch_batch"], 3)
        self.action(article, "approval")
        self.assertEqual(Approval.objects.count(), 1)
        review = self.action(article, "export", {"mode": "review"})
        self.assertEqual(self.action(article, "export", {"mode": "review"})["id"], review["id"])
        contents = self.client.get(review["download"]).content.decode()
        self.assertIn("Fixture-generated", contents)
        self.assertIn("pending fit destination", contents)
        self.action(article, "export", {"mode": "production"}, status=400)
        live, export = self.handoff(article)
        self.assertIn("https://blog.example.test/fit", self.client.get(export["download"]).content.decode())
        original = article.current_id
        self.action(article, "edit", {"copy": {**article.current.copy, "body": article.current.copy["body"] +
                    "\n\nThe retailer guarantees annual savings."}, "instruction": "One-off wording"}, status=201)
        with self.assertRaises(services.StaleEdit):
            services.guard(Article.objects.get(pk=article.pk), original)
        jobs.drain(AT)
        detail = self.detail(article)
        self.assertEqual(detail["live"]["id"], live["id"])
        self.assertEqual(detail["publications"][0]["revision"], str(original))
        self.assertEqual(detail["state"], "needs_input")
        self.assertTrue(any(claim["finding"] == "unsupported" for claim in detail["revision"]["checks"][0]["claims"]))
        self.action(article, "approval", status=400)
        self.assertEqual(Publication.objects.count(), 1)
        changed = self.action(article, "publication", {
            "revision": original, "export": export["id"], "previous": live["id"],
            "url": "https://blog.example.test/blog/worksheet-renamed", "published_at": AT.isoformat(),
            "accessible": True, "links_work": True, "crawlability": "checked", "canonical": "checked",
            "sitemap": "checked",
        })
        self.assertEqual(changed["revision"], str(original))
        self.assertEqual(Publication.objects.count(), 2)
        self.assertNotEqual(self.detail(article)["current_id"], str(original))

    def test_independent_check_rejects_bad_calculation_and_irrelevant_primary_source(self):
        article = self.draft()
        old = article.current.copy
        wording = "In this hypothetical worksheet, €120 plus €80 equals €220 per month."
        body = old["body"].replace(fixtures.EXAMPLE, wording)
        source = self.post("sources/", {
            "kind": "primary", "title": "Synthetic vendor notice", "url": "https://vendor.example.test/notice",
            "excerpt": "A test vendor updated its branding.", "provenance": "Synthetic",
            "permission": "Blog evidence", "checked_on": DATE, "access": "public", "suitability": "professional",
        }, 201)
        self.action(article, "edit", {"copy": {**old, "body": body, "claim_candidates": []}, "source_ids": [source["id"]]}, 201)
        jobs.drain(AT)
        claims = self.detail(article)["revision"]["checks"][0]["claims"]
        self.assertTrue(any(item["kind"] == "calculation" and item["finding"] == "unsupported" for item in claims))
        self.assertTrue(any(item["kind"] == "fact" and item["finding"] == "unsupported" for item in claims))

    def test_prebuilt_stage_and_expired_check(self):
        article = self.draft(index=1, approve=True)
        self.assertEqual(article.brief.offer_stage, "interest_only")
        copy = self.detail(article)["revision"]["copy"]
        self.assertIn("interest-validation stage", copy["body"])
        self.assertIn("Register interest", copy["cta"])
        review = handoff.latest_review(article.current)
        self.assertTrue(review.claims.filter(kind="offer", recheck_on=DATE + timedelta(days=14)).exists())
        self.settings(site_ready=True, site_host="blog.example.test", scheduling=False, destinations={
            "prebuilt": {"url": "https://blog.example.test/interest", "checked": True},
        })
        export = self.action(article, "export", {"mode": "production"})
        publication = self.action(article, "publication", {
            "export": export["id"], "previous": None, "url": "https://blog.example.test/blog/shortlist",
            "published_at": AT.isoformat(), "accessible": True, "links_work": True,
            "crawlability": "pending", "canonical": "pending", "sitemap": "pending",
        })
        with override_settings(CALIBRE_PREVIEW_TIME=(AT + timedelta(days=15)).isoformat()):
            self.action(article, "export", {"mode": "production"}, status=400)
            self.assertTrue(self.detail(article)["rechecks"])
        jobs.drain(AT + timedelta(days=15))
        self.assertEqual(article.current.reviews.count(), 2)
        self.assertTrue(Publication.objects.filter(pk=publication["id"]).exists())

    def test_due_private_source_and_stale_check_do_not_clear_new_revision(self):
        article = self.draft()
        private = self.post("sources/", {"kind": "case", "title": "Private record", "excerpt": "Private synthetic notes",
                           "provenance": "Internal", "suitability": "professional"}, 201)
        first = self.action(article, "edit", {"copy": article.current.copy, "source_ids": [private["id"]]}, 201)
        run, attempt = jobs.claim(AT, "fixture")
        self.assertEqual(str(run.revision_id), first["revision"])
        second = self.action(article, "edit", {"copy": article.current.copy, "source_ids": []}, 201)
        jobs.process(run, attempt, DATE)
        run.refresh_from_db()
        self.assertEqual(run.status, "stale")
        self.assertEqual(self.detail(article)["revision"]["id"], second["revision"])
        jobs.drain(AT)
        self.action(article, "approval")
        export = self.action(article, "export", {"mode": "review"})
        content = self.client.get(export["download"]).content.decode()
        self.assertNotIn("Private synthetic notes", content)
        self.assertNotIn(private["id"], content)

    def test_expired_evidence_and_unapproved_asset_are_unavailable(self):
        article = self.draft()
        row = Source.objects.create(owner=self.owner, title="Stale bundle", kind="primary", access="public",
                                    suitability="professional", permission="Blog approved",
                                    url="https://vendor.example.test/source", checked_on=DATE - timedelta(days=10),
                                    expires_on=DATE, provenance="Fixture")
        self.action(article, "edit", {"copy": article.current.copy, "source_ids": [row.pk]}, 201)
        jobs.drain(AT)
        self.action(article, "approval", status=400)
        self.assertIn("excluded source permissions", " ".join(self.detail(article)["revision"]["checks"][0]["reasons"]))

    def test_scoped_resources_publication_and_private_file(self):
        article = self.draft(approve=True)
        with self.settings_override_media():
            asset = self.client.post(BASE + "sources/", {
                "title": "Private asset", "kind": "asset", "provenance": "Fixture storage",
                "file": SimpleUploadedFile("sample.pdf", b"private sample"),
            })
            self.assertEqual(asset.status_code, 201, asset.data)
            source = asset.json()
            self.assertEqual(self.client.get(source["download"]).status_code, 200)
            self.action(article, "edit", {"copy": {**article.current.copy, "assets": [source["id"]]},
                       "source_ids": [source["id"]]}, 400)
            live, export = self.handoff(article)
            self.client.force_login(self.other)
            self.assertEqual(self.client.get(source["download"]).status_code, 404)
            self.assertEqual(self.client.get(export["download"]).status_code, 404)
            self.assertEqual(self.client.get(BASE + f"articles/{article.pk}/").status_code, 404)
            self.action(article, "edit", {"copy": article.current.copy}, 404)
            self.action(article, "publication", {"export": export["id"]}, 404)
            self.post(f"publications/{live['id']}/measurements/", {}, 404)

    def settings_override_media(self):
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory
        stack = ExitStack()
        directory = stack.enter_context(TemporaryDirectory())
        stack.enter_context(override_settings(MEDIA_ROOT=directory))
        return stack

    def test_cross_channel_import_shares_angle_without_permissions(self):
        batch = Batch.objects.create(owner=self.owner, monday=DATE)
        linkedin = LinkedInBrief.objects.create(batch=batch, angle="Preserve refund events", reader="Commerce leaders",
                                              takeaway="Test refund handlers", proposed_format="text", status="approved")
        self.post("linkedin/", {"brief": linkedin.pk, "suitability": "personal"}, 400)
        self.post("linkedin/", {"brief": linkedin.pk, "suitability": "unknown"}, 400)
        response = self.post("linkedin/", {"brief": linkedin.pk, "suitability": "professional"}, 201)
        article = Article.objects.get(pk=response["id"])
        self.assertEqual(self.post("linkedin/", {"brief": linkedin.pk, "suitability": "professional"}, 201), response)
        self.action(article, "draft", status=400)
        updated = {**self.detail(article)["brief"], "founder_inputs": []}
        self.post(f"articles/{article.pk}/", updated)
        self.post(f"articles/{article.pk}/", updated, status=409)
        share = self.post(f"articles/{article.pk}/linkedin/", {"confirmed": True}, 201)
        self.assertEqual(share, self.post(f"articles/{article.pk}/linkedin/", {"confirmed": True}, 201))
        material = Material.objects.get(pk=share["material"])
        self.assertFalse(material.permitted)
        self.assertFalse(material.author_confirmed)
        linkedin.refresh_from_db()
        self.assertEqual(linkedin.status, "approved")
        self.assertEqual(article.brief.sources.count(), 0)

    def test_correct_style_twice_then_hold(self):
        article = fixtures.seed(self.owner, DATE)[0]
        self.action(article, "draft", {"style": "waitbutwhy"}, status=202)
        original = fixtures.review
        with patch("gtm.blog.fixtures.review", side_effect=lambda inputs: {
            **original(inputs), "style_feedback": "Explain the analogy."
        }):
            jobs.drain(AT)
        article.refresh_from_db()
        self.assertEqual(article.current.number, 3)
        self.assertEqual(article.state, Article.State.NEEDS_INPUT)
        for revision in article.revisions.all():
            self.assertEqual(revision.inputs["style"]["name"], "Wait But Why")
            self.assertFalse(revision.reviews.get().cleared)

    def test_blog_guidance_is_editable_and_frozen_per_draft(self):
        article = self.draft()
        guidance = article.current.inputs["voice"]["guidance"]
        self.assertEqual(guidance, "")
        self.assertTrue(article.current.inputs["style"]["instructions"])
        self.settings(guidance="Use a technical walkthrough.")
        second = self.draft(index=2)
        self.assertEqual(second.current.inputs["voice"]["guidance"], "Use a technical walkthrough.")
        article.refresh_from_db()
        self.assertEqual(article.current.voice.guidance, guidance)

    def test_feedback_and_measurement(self):
        article = self.draft(approve=True)
        self.action(article, "feedback", {"kind": "voice", "text": "End with an acceptance criterion."}, 201)
        self.action(article, "feedback", {"kind": "comment", "text": "Local edit only"}, 201)
        second = self.draft(index=2)
        self.assertIn("End with an acceptance criterion.", second.current.inputs["voice"]["guidance"])
        self.assertNotIn("Local edit only", json.dumps(second.current.inputs))
        live, _ = self.handoff(article)
        endpoint = f"publications/{live['id']}/measurements/"
        self.post(endpoint, {"observed_on": DATE, "attribution": "direct", "qualified_inquiries": 1}, 400)
        self.post(endpoint, {"observed_on": DATE, "attribution": "unknown", "qualified_inquiries": 1}, 201)
        self.post(endpoint, {"observed_on": DATE, "attribution": "buyer_reported", "qualified_inquiries": 1,
                             "impressions": 28, "clicks": 3, "evidence": "Synthetic buyer referenced the worksheet."}, 201)
        self.assertEqual(len(self.detail(article)["publications"][0]["measurements"]), 2)

    def test_discovery_duplicate_and_one_scheduled_operation_per_window(self):
        fixtures.seed(self.owner, DATE)
        note = {"note": fixtures.SLATE[0][3], "urls": ["https://example.test/worksheet"]}
        first = self.post("topics/", note, 202)
        self.assertEqual(first["id"], self.post("topics/", note, 202)["id"])
        jobs.drain(AT)
        run = self.client.get(BASE + f"runs/{first['id']}/").json()
        proposal = Article.objects.get(pk=run["result_article"])
        self.assertIsNotNone(proposal.brief.overlap_id)
        self.assertEqual(proposal.brief.suitability, "unknown")
        self.settings(site_ready=True, site_host="blog.example.test")
        jobs.drain(AT)
        jobs.drain(AT + timedelta(hours=2))
        self.assertEqual(Run.objects.filter(key__startswith="cadence-").count(), 1)

    @override_settings(BLOG_PROVIDER="openai", NETWORKING_API_KEY="fixture-only", BLOG_ATTEMPT_MICROUSD=10,
                       BLOG_DAILY_MICROUSD=0)
    def test_budget_and_retry_reuse_completed_search_and_bill_attempts(self):
        run = jobs.queue_mine(self.owner, DATE, "Evaluate the sample")
        jobs.drain(AT, provider="openai")
        run.refresh_from_db()
        self.assertEqual(run.status, "blocked")
        self.assertIn("budgets", run.error)
        self.assertEqual(run.attempts, 0)
        provider = Mock()
        provider.research.return_value = ({"opened": ["https://example.test/source"]}, {"search_calls": 1}, True)
        provider.generate.side_effect = [ProviderUnavailable("Timed out."), (fixtures.mine(run.inputs), {"output_tokens": 70})]
        with override_settings(BLOG_DAILY_MICROUSD=20):
            for _ in range(2):
                jobs.retry(self.owner, run.pk)
                claimed, attempt = jobs.claim(AT, "openai")
                jobs.process(claimed, attempt, DATE, provider)
            blocked = jobs.queue_mine(self.owner, DATE, "A distinct question")
            jobs.drain(AT, provider="openai")
            blocked.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual(run.status, "complete")
        self.assertEqual(provider.research.call_count, 1)
        self.assertTrue(run.history.get(number=2).usage["reused_research"])
        self.assertEqual(DailyBudget.objects.get(day=DATE).reserved_microusd, 20)
        self.assertEqual(blocked.status, "blocked")
        self.assertIn("exhausted", blocked.error)
        self.assertEqual(Article.objects.count(), 1)

    @override_settings(BLOG_PROVIDER="openai", NETWORKING_API_KEY="fixture-only", BLOG_ATTEMPT_MICROUSD=10,
                       BLOG_DAILY_MICROUSD=40)
    def test_responses_transport_pipeline_for_nonsynthetic_brief(self):
        wording = "The internal fixture team rehearsed restoration twice."
        source = self.post("sources/", {
            "kind": "case", "title": "Synthetic internal record", "excerpt": f"{wording} Internal record marker 014.",
            "provenance": "Synthetic records", "locator": "Confidential worksheet location", "permission": "Blog quote approved",
            "access": "cleared", "suitability": "professional", "checked_on": DATE,
        }, 201)
        private = self.post("sources/", {"kind": "note", "title": "Private note",
                            "excerpt": "Private source marker 995", "provenance": "Synthetic"}, 201)
        proposal = self.post("", {
            "title": "How to rehearse a handover", "reader": "Technical leads", "question": "Can the next team restore the app?",
            "takeaway": "Use a restore test to check operational handover.", "artifact": "A test plan with clear completion criteria.",
            "category": "engineering", "suitability": "professional", "source_ids": [source["id"]],
        }, 201)
        article = Article.objects.get(pk=proposal["id"])
        copy = {**fixtures.draft(services.snapshot_brief(article.brief)), "body": (
            "Rehearse restoration in an isolated environment before signing off a handover.\n\n"
            f"## Example\n\n{wording} Record an owner, the backup age and the expected verification steps.\n\n"
            "## Acceptance criteria\n\nCompare data counts and ask the receiving team to document dependencies."),
            "claim_candidates": [wording]}
        from gtm.styles import install
        install(self.owner, "blog")
        check = {"style_feedback": "", "reasons": [], "claims": [fixtures.claim(
            wording, kind="fact", source_id=source["id"], evidence_excerpt=wording,
        )]}
        research = {"status": "completed", "output": [{"type": "web_search_call", "status": "completed",
                    "action": {"type": "open_page", "url": "https://primary.example.test/restore"}}]}

        def text(value):
            return {"status": "completed", "output": [{"type": "message", "content": [
                {"type": "output_text", "text": json.dumps(value)},
            ]}]}

        self.action(article, "draft", status=202)
        with patch("gtm.blog.providers.request_json", side_effect=[research, text(copy), research, text(check)]) as call:
            jobs.drain(AT, provider="openai")
        self.assertEqual(call.call_count, 4)
        contexts = [json.loads(c.kwargs["data"]["input"]) for c in call.call_args_list]
        self.assertEqual(contexts[1]["style"], contexts[3]["style"])
        self.assertNotIn("style", contexts[0])
        self.assertNotIn("style", contexts[2])
        for index, entry in enumerate(call.call_args_list):
            payload = entry.kwargs["data"]
            self.assertNotIn(private["id"], payload["input"])
            self.assertNotIn("Private source marker 995", payload["input"])
            self.assertFalse(payload["store"])
            if index % 2:
                self.assertEqual(payload["text"]["format"]["type"], "json_schema")
            else:
                self.assertEqual(payload["tools"], [{"type": "web_search"}])
        self.assertFalse(self.detail(article)["fixture"])
        self.assertEqual(self.detail(article)["state"], "review")
        self.action(article, "approval")
        export = self.action(article, "export", {"mode": "review"})
        markdown = self.client.get(export["download"]).content.decode()
        self.assertIn(wording, markdown)
        self.assertNotIn("Internal record marker 014", markdown)
        self.assertNotIn("Confidential worksheet location", markdown)
        article.refresh_from_db()
        self.action(article, "edit", {"copy": {**article.current.copy, "body": "[Private](https://bad.example.test/)" }}, 400)

    @override_settings(BLOG_PROVIDER="openai_chatgpt", NETWORKING_API_KEY="",
                       BLOG_ATTEMPT_MICROUSD=0, BLOG_DAILY_MICROUSD=0)
    def test_subscription_adopts_pending_run_and_audits_account_usage(self):
        storage = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(CHATGPT_EDITORIAL_STORAGE=storage))
        owner_key = chatgpt.owner_key(self.owner)
        account = {
            "access_token": "fixture-plan-access", "expires": timezone.now().timestamp() + 600,
            "enabled": True, "blog_enabled": False, "models": {"gpt-6.2-sol": "Sol"},
        }
        with chatgpt.locked_record(owner_key) as path:
            chatgpt.save_record(path, account)
        with override_settings(BLOG_PROVIDER="openai"):
            run = jobs.queue_mine(self.owner, DATE, note="Synthetic topic for a commissioning review")

        jobs.drain(AT, provider="openai_chatgpt")
        run.refresh_from_db()
        self.assertEqual((run.provider, run.status, run.attempts), ("openai_chatgpt", "blocked", 0))
        self.assertIn("enable subscription usage in Blog", run.error)
        with chatgpt.locked_record(owner_key) as path:
            chatgpt.save_record(path, {**account, "blog_enabled": True})
        jobs.retry(self.owner, run.pk)

        url = "https://primary.example.test/commissioning"
        proposal = {**fixtures.mine(run.inputs), "research_leads": [url, "https://unseen.example.test/"]}

        def stream(output):
            event = {"type": "response.completed", "response": {
                "status": "completed", "output": output, "usage": {"total_tokens": 40},
            }}
            return BytesIO(("data: " + json.dumps(event) + "\n\n").encode())

        evidence = [
            {"type": "web_search_call", "status": "completed"},
            {"type": "message", "content": [{"type": "output_text", "text": "Reviewed the commissioning checklist.",
                                           "annotations": [{"type": "url_citation", "url": url,
                                                            "start_index": 0, "end_index": 8}]}]},
        ]
        extraction = [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(proposal)}]}]
        with patch("gtm.blog.providers.request_json") as api_key_transport, patch(
            "gtm.blog.providers.request_openai", side_effect=[stream(evidence), stream(extraction)],
        ) as plan_transport:
            jobs.drain(AT, provider="openai_chatgpt")

        api_key_transport.assert_not_called()
        self.assertEqual(plan_transport.call_count, 2)
        for entry in plan_transport.call_args_list:
            self.assertEqual(entry.kwargs["token"], "fixture-plan-access")
            payload = entry.kwargs["data"]
            self.assertFalse(payload["store"])
            self.assertTrue(payload["stream"])
            self.assertIsInstance(payload["input"], list)
            self.assertNotIn("max_output_tokens", payload)
            self.assertNotIn("max_tool_calls", payload)
        run.refresh_from_db()
        self.assertEqual((run.status, run.model), ("complete", "gpt-6.2-sol"), run.error)
        self.assertEqual(run.output["research_leads"], [url])
        self.assertEqual(run.history.get().usage["extraction"]["total_tokens"], 40)
        self.assertFalse(DailyBudget.objects.exists())

    def test_expired_lease_late_worker_cannot_duplicate(self):
        article = fixtures.seed(self.owner, DATE)[0]
        self.action(article, "draft", status=202)
        old, old_attempt = jobs.claim(AT, "fixture")
        new, new_attempt = jobs.claim(AT + jobs.LEASE, "fixture")
        self.assertEqual(old.pk, new.pk)
        jobs.process(new, new_attempt, DATE)
        jobs.process(old, old_attempt, DATE)
        self.assertEqual(article.revisions.count(), 1)
        self.assertEqual(old.history.get(number=1).status, "interrupted")
        self.assertEqual(old.history.get(number=2).status, "complete")

    def test_search_annotation_offsets_and_source_provenance(self):
        evidence, usage = parse_response({"id": "test", "usage": {"input_tokens": 14}, "output": [
            {"type": "web_search_call", "status": "completed", "action": {"type": "open_page",
             "url": "https://vendor.example.test/notice", "sources": [{"url": "https://vendor.example.test/notice"}]}},
            {"type": "message", "content": [{"type": "output_text", "text": "Exact sentence", "annotations": [
                {"type": "url_citation", "url": "https://vendor.example.test/notice", "start_index": 0, "end_index": 5},
                {"type": "url_citation", "url": "https://other.example.test/notice", "start_index": 0, "end_index": 50},
            ]}]},
        ]})
        self.assertEqual(evidence["opened"], ["https://vendor.example.test/notice"])
        self.assertEqual(len(evidence["annotations"]), 1)
        self.assertEqual(usage, {"input_tokens": 14, "search_calls": 1})
