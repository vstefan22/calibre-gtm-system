import json
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from . import chatgpt
from .jobs import advance, queue_week
from .models import Review
from .openai_editorial import ChatGPTEditorialProvider, WritingOutput, decode_output, parse_stream, result_content
from .providers import ProviderBlocked, ProviderUnavailable, ReviewerInput
from .services import next_monday

URL = "/api/linkedin/chatgpt/"
CALLBACK = URL + "callback/"
ISSUED = "oaiapp_fixture"
CATALOG = {"models": [{"slug": slug, "display_name": label, "visibility": "list"} for slug, label in [
    ("gpt-6.2-sol", "GPT-6.2 Sol"), ("gpt-6.1-terra", "GPT-6.1 Terra"), ("gpt-6.2-astra", "GPT-6.2 Astra"),
]]}


def completed(text, *, public=False, search_call=None):
    output = [{"type": "message", "content": [{"type": "output_text", "text": text}]}]
    if public:
        output.insert(0, {"type": "web_search_call", "status": "completed"})
        output[1]["content"][0]["annotations"] = [
            {"type": "url_citation", "url": "https://standards.example/reference", "title": "Public reference"}
        ]
    if search_call:
        output.insert(0, search_call)
    event = {"type": "response.completed", "response": {"output": output, "usage": {"total_tokens": 40}}}
    return BytesIO(("data: " + json.dumps(event) + "\n\n").encode())


class ChatGPTConnectionTests(TestCase):
    def setUp(self):
        storage = TemporaryDirectory()
        self.addCleanup(storage.cleanup)
        self.enterContext(self.settings(CHATGPT_EDITORIAL_STORAGE=storage.name))
        self.owner = get_user_model().objects.create_user("connection-operator")
        from gtm.styles import install
        install(self.owner, "linkedin")
        self.client = APIClient(HTTP_HOST="127.0.0.1:8000")
        self.client.force_login(self.owner)

    def start_oauth(self, surface="linkedin"):
        response = self.client.post(URL, {"action": "connect", "surface": surface}, format="json")
        self.assertEqual(response.status_code, 200)
        request = urlsplit(response.json()["authorization_url"])
        fields = {key: values[0] for key, values in parse_qs(request.query).items()}
        self.assertEqual(request.hostname, "auth.openai.com")
        self.assertEqual(fields["code_challenge_method"], "S256")
        self.assertEqual(fields["redirect_uri"], chatgpt.origin() + CALLBACK)
        return fields

    def sign_in(self, surface="linkedin"):
        auth = self.start_oauth(surface)
        self.assertEqual(auth["client_id"], "dynamic_agent_client")
        signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = jwt.encode({"iss": chatgpt.ISSUER, "aud": ISSUED, "sub": "verified-owner",
                            "nonce": auth["nonce"], "email": "operator@example.test",
                            "exp": timezone.now() + timedelta(minutes=10)}, signing_key, algorithm="RS256")
        result = {"id_token": token, "access_token": "fixture-oauth-access", "refresh_token": "fixture-oauth-refresh",
                  "scope": chatgpt.SCOPES, "expires_in": 900}
        with patch.object(chatgpt, "request_json", return_value=result) as exchange, patch.object(
            jwt.PyJWKClient, "get_signing_key_from_jwt", return_value=SimpleNamespace(key=signing_key.public_key())
        ):
            response = self.client.get(CALLBACK, {"state": auth["state"], "code": "fixture-code", "client_id": ISSUED})
        self.assertEqual(response.url, f"/{surface}/?chatgpt=connected")
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        params = parse_qs(exchange.call_args.kwargs["data"].decode())
        self.assertEqual(params["client_id"], [ISSUED])
        self.assertEqual(params["redirect_uri"], [chatgpt.origin() + CALLBACK])

    def enable(self):
        self.sign_in()
        with patch.object(chatgpt, "request_json", return_value=CATALOG) as request:
            response = self.client.post(URL, {"action": "enable", "subscription_only": True}, format="json")
        self.assertEqual(response.status_code, 204, response.content)
        request.assert_called_once_with(chatgpt.API + "/models", token="fixture-oauth-access")

    def test_oauth_state_and_loopback(self):
        with patch.object(chatgpt, "request_json") as request:
            self.assertEqual(self.client.post(URL, {"action": "connect"}, format="json",
                                              HTTP_HOST="localhost:8000").status_code, 503)
            auth = self.start_oauth()
            response = self.client.get(CALLBACK, {"state": "forged", "code": "code", "client_id": ISSUED})
            self.assertEqual(response.url, "/linkedin/?chatgpt=error")
            replay = self.client.get(CALLBACK, {"state": auth["state"], "code": "code", "client_id": ISSUED})
            self.assertEqual(replay.url, "/linkedin/?chatgpt=error")
        request.assert_not_called()
        self.assertEqual(APIClient().get(URL).status_code, 403)

    def test_only_confirmed_owner_can_use_subscription_and_disconnect(self):
        self.sign_in()
        with patch.object(chatgpt, "request_json") as request:
            self.assertEqual(self.client.post(URL, {"action": "enable"}, format="json").status_code, 400)
            with self.assertRaises(ProviderBlocked):
                chatgpt.access_token(self.owner, enabled=True)
        request.assert_not_called()
        info = self.client.get(URL).json()
        self.assertEqual(set(info), {"connected", "enabled", "email", "models", "origin"})
        self.assertFalse(info["enabled"])
        other = get_user_model().objects.create_user("other-operator")
        self.assertFalse(chatgpt.connection(other)["connected"])
        reconnect = self.start_oauth()
        self.assertEqual(reconnect["client_id"], ISSUED)
        path = Path(chatgpt.storage()) / (chatgpt.owner_key(self.owner) + ".json")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.client.post(URL, {"action": "disconnect"}, format="json").status_code, 204)
        self.assertFalse(path.exists())

    def test_blog_oauth_shares_account_and_keeps_module_authorizations_separate(self):
        self.sign_in("blog")
        self.assertTrue(self.client.get(URL).json()["connected"])
        self.assertFalse(self.client.get(URL, {"surface": "blog"}).json()["enabled"])
        with patch.object(chatgpt, "request_json", return_value=CATALOG):
            response = self.client.post(URL, {"action": "enable", "surface": "blog",
                                             "subscription_only": True}, format="json")
        self.assertEqual(response.status_code, 204, response.content)
        self.assertEqual(chatgpt.access_token(self.owner, enabled=True, surface="blog"), "fixture-oauth-access")
        self.assertFalse(self.client.get(URL).json()["enabled"])
        with self.assertRaises(ProviderBlocked):
            chatgpt.access_token(self.owner, enabled=True)

    def test_refresh_rotates_credentials_and_preserves_credit_gate(self):
        self.enable()
        with chatgpt.locked_record(chatgpt.owner_key(self.owner)) as path:
            record = chatgpt.read_record(path)
            record["expires"] = 0
            chatgpt.save_record(path, record)
        with patch.object(chatgpt, "request_json", return_value={
            "access_token": "rotated-access", "refresh_token": "rotated-refresh", "expires_in": 900,
        }) as refresh:
            self.assertEqual(chatgpt.access_token(self.owner, enabled=True), "rotated-access")
        self.assertIn(b"refresh_token=fixture-oauth-refresh", refresh.call_args.kwargs["data"])
        self.assertEqual(chatgpt.owner_record(self.owner)["refresh_token"], "rotated-refresh")

    def test_research_uses_streamed_search_and_annotation_once(self):
        self.enable()
        message = {"id": "msg", "type": "message", "content": [{"type": "output_text", "text": "Theme"}]}
        events = [
            {"type": "response.output_item.added", "item": {"id": "ws", "type": "web_search_call",
                                                             "status": "in_progress"}},
            {"type": "response.web_search_call.completed", "item_id": "ws", "output_index": 0},
            {"type": "response.output_text.annotation.added", "item_id": "msg", "content_index": 0,
             "annotation": {"type": "url_citation", "url": "https://research.example/reference"}},
            {"type": "response.output_item.done", "item": message},
            {"type": "response.completed", "response": {"output": [message]}},
        ]
        stream = BytesIO(b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events))
        with patch("gtm.linkedin.openai_editorial.request_openai", return_value=stream):
            research = ChatGPTEditorialProvider(self.owner).discover(next_monday(timezone.now()))
        self.assertEqual(research["summary"], "Theme")
        self.assertEqual(research["citations"][0]["origin"], "inline")

    def test_streamed_search_sources_survive_sparse_completion_but_not_failure(self):
        self.enable()
        call = {"type": "web_search_call", "id": "ws", "status": "completed",
                "action": {"sources": [{"url": "https://research.example/reference"}]}}
        event = {"type": "response.output_item.done", "item": call, "output_index": 0}
        prefix = b"data: " + json.dumps(event).encode() + b"\n\n"
        provider = ChatGPTEditorialProvider(self.owner)
        for status in ("completed", "failed"):
            final = completed("Theme", search_call={"type": "web_search_call", "id": "ws", "status": status})
            with patch("gtm.linkedin.openai_editorial.request_openai", return_value=BytesIO(prefix + final.read())):
                if status == "failed":
                    with self.assertRaisesRegex(ProviderBlocked, "Search calls: 1, failed: 1"):
                        provider.discover(next_monday(timezone.now()))
                else:
                    research = provider.discover(next_monday(timezone.now()))
                    self.assertEqual(research["citations"][0]["origin"], "consulted")
        with self.assertRaises(ProviderUnavailable):
            parse_stream(BytesIO(prefix), capture_search=True)

    def test_research_retries_with_consulted_sources_without_inline_annotations(self):
        self.enable()
        at = timezone.now()
        run = queue_week(self.owner, next_monday(at), manual=True)
        source = {"type": "url", "url": "https://standards.example/reference"}
        call = {"type": "web_search_call", "status": "completed",
                "action": {"type": "search", "sources": [source, source, {"url": "javascript:bad"}]}}
        responses = [
            completed("A link in prose https://invented.example/", search_call={**call, "action": {}}),
            completed("Recent maintenance changes.", search_call=call),
        ]
        with patch("gtm.linkedin.openai_editorial.request_openai", side_effect=responses) as api:
            self.assertFalse(advance(run.batch_id, at))
            run.refresh_from_db()
            self.assertIn("Web search completed", run.error)
            queue_week(self.owner, run.batch.monday, manual=True)
            self.assertTrue(advance(run.batch_id, at))
        self.assertEqual(api.call_args.kwargs["data"]["include"], ["web_search_call.action.sources"])
        step = run.steps.get(item="public-research")
        self.assertEqual(step.attempts, 2)
        self.assertEqual([row["url"] for row in step.output["citations"]], [source["url"]])
        self.assertEqual(step.output["citations"][0]["origin"], "consulted")

    def test_search_errors_distinguish_missing_search_and_empty_text(self):
        self.enable()
        provider = ChatGPTEditorialProvider(self.owner)
        for response, error in [(completed("No search."), "no completed web search"),
                                (completed("   ", public=True), "no text")]:
            with patch("gtm.linkedin.openai_editorial.request_openai", return_value=response):
                with self.assertRaisesRegex(ProviderBlocked, error):
                    provider.discover(next_monday(timezone.now()))

    def test_brief_request_error_keeps_research_and_redacts_provider_message(self):
        self.enable()
        at = timezone.now()
        run = queue_week(self.owner, next_monday(at), manual=True)
        rejected = {"type": "response.failed", "response": {"error": {
            "code": "unsupported_parameter", "message": "private input",
        }}}
        streams = [completed("A public theme.", public=True), BytesIO(f"data: {json.dumps(rejected)}\n\n".encode())]
        with patch("gtm.linkedin.openai_editorial.request_openai", side_effect=streams):
            self.assertTrue(advance(run.batch_id, at))
            self.assertFalse(advance(run.batch_id, at))
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        self.assertIn("weekly brief generation on gpt-6.2-sol (unsupported_parameter)", run.error)
        self.assertNotIn("private input", run.error)
        self.assertTrue(run.steps.get(item="public-research", status="done").output["citations"])

    def test_resume_eighth_correction_preserves_nineteen_completed_steps(self):
        self.enable()
        at = timezone.now()
        run = queue_week(self.owner, next_monday(at), manual=True)
        ideas = [dict(angle=f"Angle {i}", reader="Operator", takeaway="Explain a trade-off.",
                      tags=[f"theme-{i}"], format="text", source_ids=[], gaps=[], date_sensitive=False,
                      evergreen=True) for i in range(9)]
        writer = dict(copy="Describe the trade-off before making a decision.", format="text",
                      asset_ids=[], claim_candidates=[])
        review = dict(style_feedback="", decision="ready", rationale="Clear advice.", checks=[])
        streams = [completed("Research", public=True), completed(json.dumps({"ideas": ideas}))]
        streams.extend(completed(json.dumps(writer)) for _ in range(9))
        streams.extend(completed(json.dumps(review)) for _ in range(7))
        streams.extend([completed(json.dumps({**review, "style_feedback": "Shorten the opening."})),
                        completed('{"copy":"truncated')])
        with patch("gtm.linkedin.openai_editorial.request_openai", side_effect=streams):
            for _ in range(30):
                if not advance(run.batch_id, at):
                    break
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        self.assertFalse(advance(run.batch_id, at + timedelta(hours=1)))
        saved = run.steps.filter(status="done")
        checkpoints = list(saved.values_list("pk", "attempts", "output"))
        self.assertEqual(len(checkpoints), 19)
        failed = run.steps.get(status="failed")
        self.assertTrue(failed.item.endswith(":1"))
        self.assertIn("malformed", failed.error)
        response = self.client.post("/api/linkedin/week/", {"monday": str(run.batch.monday)}, format="json")
        self.assertEqual(response.status_code, 202)
        revised = {**writer, "copy": "Name the trade-off. Then decide what to do."}
        remaining = [completed(json.dumps(item)) for item in (revised, review, review)]
        with patch("gtm.linkedin.openai_editorial.request_openai", side_effect=remaining) as api:
            for _ in range(10):
                if not advance(run.batch_id, at):
                    break
        self.assertEqual(api.call_count, 3)
        first = json.loads(api.call_args_list[0].kwargs["data"]["input"][0]["content"])
        self.assertEqual(first["correction"]["copy"], writer["copy"])
        self.assertIn("Shorten the opening.", first["correction"]["feedback"])
        failed.refresh_from_db()
        self.assertEqual((failed.status, failed.attempts), ("done", 2))
        self.assertCountEqual(checkpoints, saved.filter(pk__in=[row[0] for row in checkpoints])
                              .values_list("pk", "attempts", "output"))
        run.refresh_from_db()
        self.assertEqual(run.status, "complete", run.error)

    def test_three_stages_use_catalog_restore_progress_and_stop_on_quota(self):
        self.enable()
        at = timezone.now()
        run = queue_week(self.owner, next_monday(at), manual=True)
        ideas = [dict(angle=f"Distinct angle {index}", reader="Operator", takeaway="Describe the trade-off.",
                      tags=[f"topic-{index}"], format="text", source_ids=[], gaps=[], date_sensitive=False,
                      evergreen=True) for index in range(7)]
        copy = "Write down the trade-off while everyone remembers why it matters."
        writer = dict(copy=copy, format="text", asset_ids=[], claim_candidates=[])
        review = dict(style_feedback="", decision="ready", rationale="Specific guidance with no material claims.", checks=[])
        calls = []

        def responses(url, **kwargs):
            body = kwargs["data"]
            calls.append(body)
            self.assertEqual(url, chatgpt.API + "/responses")
            self.assertEqual(kwargs["token"], "fixture-oauth-access")
            self.assertFalse(body["store"])
            self.assertTrue(body["stream"])
            if "tools" in body:
                self.assertEqual(body["model"], "gpt-6.2-sol")
                return completed("A useful new public theme.", public=True)
            self.assertNotIn("text", body)
            self.assertIn("single JSON object", body["instructions"])
            if '"ideas"' in body["instructions"]:
                return completed(json.dumps({"ideas": ideas}))
            if '"asset_ids"' in body["instructions"]:
                self.assertEqual(body["model"], "gpt-6.1-terra")
                return completed(json.dumps(writer))
            self.assertEqual(body["model"], "gpt-6.2-sol")
            return completed(json.dumps(review))

        with patch("gtm.linkedin.openai_editorial.request_openai", side_effect=responses):
            self.assertTrue(advance(run.batch_id, at))
        with patch("gtm.linkedin.openai_editorial.request_openai",
                   side_effect=ProviderBlocked("ChatGPT usage is limited.")) as blocked:
            self.assertFalse(advance(run.batch_id, at))
            self.assertFalse(advance(run.batch_id, at))
        blocked.assert_called_once()
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        queue_week(self.owner, run.batch.monday, manual=True)
        with patch("gtm.linkedin.openai_editorial.request_openai", side_effect=responses):
            for _ in range(30):
                advance(run.batch_id, at)
        run.refresh_from_db()
        self.assertEqual(run.status, "complete", run.error)
        self.assertEqual(run.batch.slots.filter(state="ready").count(), 7)
        self.assertEqual(Review.objects.filter(provider=chatgpt.PROVIDER).count(), 7)
        self.assertEqual(len([body for body in calls if "tools" in body]), 1)
        self.assertEqual(len(calls), 16)
        contexts = [json.loads(body["input"][0]["content"]) for body in calls[2:]]
        self.assertCountEqual([c["style"] for c in contexts[:7]], [c["style"] for c in contexts[7:]])
        self.assertTrue(all(c["style"]["instructions"] for c in contexts))
        self.assertEqual(run.steps.get(item="public-research").output["citations"][0]["status"], "suggested")


class ChatGPTContractTests(SimpleTestCase):
    def test_writer_formatting_recovery_keeps_copy_and_validates_contract(self):
        raw = '```json\n{"copy":"First paragraph.\n\nNext, }","format":"text","asset_ids":[],"claim_candidates":[],}\n```'
        result = {"output": [
            {"type": "message", "phase": "commentary", "content": [{"type": "output_text", "text": "Editing"}]},
            {"type": "message", "phase": "final_answer", "content": [{"type": "output_text", "text": raw}]},
        ]}
        self.assertEqual(decode_output(result_content(result)[0], WritingOutput)["copy"], "First paragraph.\n\nNext, }")
        for broken in ('{"copy":"partial', '{} {}', '{"copy":"missing fields"}', 'Just a draft'):
            with self.assertRaises(ProviderBlocked):
                decode_output(broken, WritingOutput)


    def test_incomplete_reason_and_transient_failure_are_safe(self):
        incomplete = {"type": "response.incomplete", "response": {
            "incomplete_details": {"reason": "max_output_tokens"},
        }}
        with self.assertRaisesRegex(ProviderBlocked, "post writing.*max_output_tokens"):
            parse_stream(BytesIO(f"data: {json.dumps(incomplete)}\n\n".encode()), operation="post writing")
        with self.assertRaises(ProviderUnavailable) as failure:
            parse_stream(BytesIO(b'data: {"type":"error","code":"private","message":"secret"}\n\n'))
        self.assertNotIsInstance(failure.exception, ProviderBlocked)
        self.assertEqual(str(failure.exception), "OpenAI stopped the editorial request (error). Retry the run.")

    def test_errors_and_incomplete_streams_fail_closed(self):
        raw = b'data: {"type":"error","code":"subscription_sharing_usage_limit_exceeded"}\n\n'
        with self.assertRaises(ProviderBlocked):
            parse_stream(BytesIO(raw))
        with self.assertRaises(ProviderUnavailable):
            parse_stream(BytesIO(b"data: [DONE]\n\n"))
        with self.assertRaises(ProviderBlocked):
            chatgpt.token_fields({"access_token": "access", "refresh_token": "refresh", "expires_in": 900})

    def test_missing_first_person_claim_remains_blocked(self):
        provider = ChatGPTEditorialProvider(None)
        with patch.object(provider, "request", return_value=(
            '{"style_feedback":"","decision":"ready","rationale":"Seems ready.","checks":[]}', {}, (),
        )):
            verdict = provider.review(ReviewerInput("Last year I built a product used by every hospital.", "text",
                                                   None, False, (), ()))
        self.assertEqual(verdict.checks[0].kind, "first_person")
        self.assertEqual(verdict.checks[0].finding, "unsupported")

    def test_writer_fallback_stays_in_subscription_catalog(self):
        self.assertEqual(chatgpt.pick_model("write", {"gpt-6.2-sol": "Sol"}), ("gpt-6.2-sol", "low"))
        with self.assertRaises(ProviderBlocked):
            chatgpt.pick_model("write", {"gpt-6.2-astra": "Astra"})
