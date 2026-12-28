from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from PIL import Image, ImageDraw, ImageChops, ImageStat
from rest_framework.test import APIClient

from .fixtures import seed_material, handoff_png
from .jobs import drain
from .models import Material, QuoteCard, Slot
from .quote_cards.hooks import hook, suggestions
from .quote_cards.layout import InputError, clean, layout
from .quote_cards.renderer import avatar_png, png, render
from .quote_cards.services import process_pending
from .tests import API, SATURDAY


class RendererTests(SimpleTestCase):
    def test_reference_images(self):
        quotes = [
            "Fix the workflow first.",
            "Your website is not your brand. What people find when they search your name is.",
            "Choose one person.\n\nGive them a task they can finish.",
            "Before choosing a framework, ask which part of the current workflow is preventing customers from completing their task.",
            "“Don’t rush.” — Ask why.",
            "Decide what makes a useful report.",
        ]
        folder = Path(__file__).parent / "quote_cards" / "references"
        tile = Image.new("RGBA", (512, 512), "#DEE3EB")
        draw = ImageDraw.Draw(tile)
        draw.ellipse((156, 65, 356, 265), fill="#3F556B")
        draw.ellipse((45, 288, 467, 725), fill="#3F556B")
        avatar = png(tile)
        for i, quote in enumerate(quotes):
            name = "Taylor Example" if i != 5 else "Alexandra Example-Sampleton"
            actual = render(name, "@example", quote, avatar if i < 2 else None)
            with Image.open(folder / f"{i}.png") as expected:
                diff = ImageChops.difference(expected, Image.open(BytesIO(actual)))
                self.assertLess(max(ImageStat.Stat(diff).mean), 0.5, f"Review template sample {i}")

    def test_layout(self):
        for quote in ["Go.", "Don’t rush — ask why.\n\nThen decide.", "workflow " * 15, "Wi " * 48]:
            face, height, lines = layout(clean(quote))
            self.assertTrue(76 <= face.size <= 148)
            self.assertLessEqual(height, 1064)
            for line, x, y in lines:
                a, b, c, d = face.getbbox(line, anchor="ls")
                self.assertTrue(0 <= a + x <= c + x <= 1336 and 0 <= b + y <= d + y <= height)
            data = render("Taylor Demo", "@demo", quote)
            self.assertEqual(data, render("Taylor Demo", "@demo", quote))
            image = Image.open(BytesIO(data))
            self.assertEqual((image.format, image.size, image.getpixel((0, 0))), ("PNG", (1600, 1600), (0, 0, 0)))
        self.assertEqual(len(layout("A\n\nB")[2]), 3)
        for bad in ["", "👍", "W" * 40, "too long " * 200]:
            with self.assertRaises(InputError):
                render("Demo", "@demo", bad)
        with self.assertRaises(InputError):
            avatar_png(SimpleUploadedFile("bad.png", b"broken"))
        for bad in ["word " * 16, None, 7, "Link https://example.invalid", "hi 👋"]:
            self.assertFalse(hook(bad))


@override_settings(LINKEDIN_EDITORIAL_PROVIDER="fixture", CALIBRE_PREVIEW_TIME=SATURDAY.isoformat())
class CardTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=folder.name))
        self.owner = get_user_model().objects.create_user("cards-fixture")
        self.voice, self.alternate = seed_material(self.owner)
        self.client = APIClient(enforce_csrf_checks=True)
        self.client.force_login(self.owner)
        self.csrf = self.client.get("/api/session/").json()["csrf_token"]
        self.profile_path = API + f"voices/{self.voice.pk}/quote-profile/"
        self.profile = self.post(self.profile_path, dict(version=0, display_name="Taylor Demo", handle="demo"))
        drain(SATURDAY)
        self.slot = Slot.objects.filter(revision__format="text").first()
        self.url = API + f"slots/{self.slot.pk}/"
        self.cards = self.url + "quote-cards/"
        self.base = dict(version=self.slot.version, revision_id=str(self.slot.revision_id))
        self.data = dict(
            **self.base, profile_id=self.profile["id"], quote_source="custom", quote="Fix the workflow first."
        )

    def post(self, path, data, status=200, fmt="json"):
        response = self.client.post(path, data, format=fmt, HTTP_X_CSRFTOKEN=self.csrf)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_apply_and_history(self):
        self.assertFalse(QuoteCard.objects.exists())
        prior = self.slot.revision
        self.assertEqual(suggestions(prior), suggestions(prior))
        self.assertEqual(self.client.post(self.cards, self.data, format="json").status_code, 403)
        card = self.post(self.cards, self.data)
        self.assertEqual(card, self.post(self.cards, self.data))
        self.assertEqual(QuoteCard.objects.count(), 1)
        self.assertEqual(self.client.get(card["preview_url"])["Content-Type"], "image/png")
        self.assertIn("attachment", self.client.get(card["download_url"])["Content-Disposition"])
        path = self.cards + card["id"] + "/apply/"
        self.post(path, dict(**self.base, confirmed=False), 400)
        summary = self.post(path, dict(**self.base, confirmed=True))
        self.assertEqual(summary["state"], "in_review")
        self.assertFalse(summary["approved"])
        self.post(path, dict(**self.base, confirmed=True), 409)
        self.slot.refresh_from_db()
        current = self.slot.revision
        self.assertEqual(
            (current.copy, current.source_ids, current.claim_candidates),
            (prior.copy, prior.source_ids, prior.claim_candidates),
        )
        self.assertEqual(current.format, "image")
        self.assertEqual(self.client.get(self.cards).json()["attached"]["id"], card["id"])
        self.assertNotIn(current.asset_ids[0], [m["id"] for m in self.client.get(API + "materials/").json()])
        self.post(
            self.url + "drafts/",
            dict(version=self.slot.version, copy=current.copy, format="image", asset_ids=current.asset_ids),
            400,
        )
        summary = self.post(self.url, dict(action="review", version=self.slot.version))
        self.slot.refresh_from_db()
        self.assertEqual(self.slot.state, "ready", summary)
        QuoteCard.objects.update(created_at=timezone.now() - timedelta(days=31))
        call_command("cleanup_quote_cards", verbosity=0)
        self.assertTrue(
            Material.objects.get(pk=current.asset_ids[0]).file.storage.exists(QuoteCard.objects.get().file.name)
        )
        self.client.force_login(get_user_model().objects.create_user("other-fixture"))
        self.assertEqual(self.client.get(card["preview_url"]).status_code, 404)
        self.assertEqual(self.client.get(self.cards).status_code, 404)

    def test_auto_and_recovery(self):
        self.post(
            self.profile_path,
            dict(
                version=1,
                display_name="Taylor Demo",
                handle="@demo",
                auto_generate=True,
                avatar=SimpleUploadedFile("avatar.png", handoff_png()),
            ),
            fmt="multipart",
        )
        self.post(
            self.url + "drafts/",
            dict(
                version=self.slot.version,
                copy="Ask who needs the report.\n\nStop writing reports without a reader.",
                format="text",
            ),
            201,
        )
        card = QuoteCard.objects.get()
        self.assertEqual(card.status, "pending")
        with (
            patch("gtm.linkedin.quote_cards.services.render", side_effect=OSError),
            self.assertLogs("gtm.linkedin"),
        ):
            process_pending()
        QuoteCard.objects.update(next_attempt=timezone.now() - timedelta(minutes=3))
        process_pending()
        card.refresh_from_db()
        self.assertEqual((card.status, card.attempts), ("ready", 2))
        QuoteCard.objects.update(created_at=timezone.now() - timedelta(days=31))
        call_command("cleanup_quote_cards", dry_run=True)
        self.assertTrue(QuoteCard.objects.exists())
        call_command("cleanup_quote_cards")
        self.assertFalse(QuoteCard.objects.exists())

    def test_scheduled_replacement_and_stale_profile(self):
        summary = self.post(self.url, dict(action="approve", **self.base))
        summary = self.post(
            self.url, dict(action="schedule", version=summary["version"], revision_id=self.base["revision_id"])
        )
        self.data["version"] = self.base["version"] = summary["version"]
        card = self.post(self.cards, self.data)
        self.assertEqual(self.client.get(self.url).json()["scheduling"], "scheduled")
        self.post(self.profile_path, dict(version=1, display_name="Another Demo", handle="other"))
        self.post(self.cards + card["id"] + "/apply/", dict(**self.base, confirmed=True), 409)
        card = self.post(self.cards, self.data)
        summary = self.post(self.cards + card["id"] + "/apply/", dict(**self.base, confirmed=True))
        self.assertEqual((summary["scheduling"], summary["can_copy"]), ("update_needed", False))
        self.assertEqual(self.slot.confirmations.count(), 1)

    def test_writer_hook_is_optional(self):
        from .openai_editorial import ChatGPTEditorialProvider
        from .jobs import writer_input
        import json

        provider = ChatGPTEditorialProvider(self.owner)
        context = writer_input(self.slot.batch.run, self.slot.revision.post.brief)
        for candidate in [None, {"malformed": True}, "too many " * 12, "Keep the original meaning."]:
            raw = json.dumps(
                dict(copy="A sample post.", format="text", asset_ids=[], claim_candidates=[], quote_hook=candidate)
            )
            with patch.object(provider, "request", return_value=(raw, {}, ())) as request:
                draft = provider.draft(context)
                request.assert_called_once()
                self.assertEqual(hook(draft.quote_hook), hook(candidate))

    def test_auto_assembly_and_missing_image_repair(self):
        self.post(
            self.profile_path, dict(version=1, display_name="Taylor Demo", handle="demo", auto_generate=True)
        )
        drain(SATURDAY + timedelta(days=7))
        slots = Slot.objects.filter(
            batch__monday=self.slot.batch.monday + timedelta(days=7), revision__format="text"
        )
        self.assertGreater(slots.count(), 0)
        self.assertEqual(QuoteCard.objects.count(), slots.count())
        self.assertFalse(QuoteCard.objects.exclude(status="ready").exists())
        card = self.post(self.cards, self.data)
        self.post(self.cards + card["id"] + "/apply/", dict(**self.base, confirmed=True))
        row = QuoteCard.objects.get(pk=card["id"])
        row.file.storage.delete(row.file.name)
        self.assertEqual(self.client.get(self.cards).json()["attached"]["status"], "failed")
        restored = self.post(API + "quote-cards/" + card["id"] + "/repair/", {})
        self.assertEqual(restored["status"], "ready")
        self.assertEqual(self.client.get(card["preview_url"]).status_code, 200)


class ConcurrentPreviewTests(TransactionTestCase):
    @override_settings(LINKEDIN_EDITORIAL_PROVIDER="fixture")
    def test_same_request_during_render(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from django.db import connections
        from .quote_cards.services import generate, save_profile

        owner = get_user_model().objects.create_user("quote-race-fixture")
        voice, _ = seed_material(owner)
        drain(SATURDAY)
        slot = Slot.objects.filter(revision__format="text").first()
        profile = save_profile(owner, voice.pk, "Demo", "demo", 0)
        started, release = Event(), Event()

        def request():
            try:
                return generate(
                    owner, slot.pk, slot.version, slot.revision_id, profile.pk, "A single image.", "custom"
                )
            finally:
                connections.close_all()

        def hold(*args):
            started.set()
            self.assertTrue(release.wait(15))
            return render(*args)

        with TemporaryDirectory() as folder, override_settings(MEDIA_ROOT=folder), ThreadPoolExecutor(2) as pool:
            with patch("gtm.linkedin.quote_cards.services.render", side_effect=hold) as renderer:
                first = pool.submit(request)
                try:
                    self.assertTrue(started.wait(15))
                    second = pool.submit(request).result(timeout=10)
                    self.assertEqual(second.status, "pending")
                finally:
                    release.set()
                ready = first.result(timeout=10)
                self.assertEqual(ready.pk, second.pk)
                self.assertEqual(ready.status, "ready")
                renderer.assert_called_once()
                self.assertEqual(QuoteCard.objects.count(), 1)
