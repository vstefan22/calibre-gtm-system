import re
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.http import Http404
from django.http import HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import serializers
from rest_framework.response import Response
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import Dial, VoiceResponse

from gtm.api import WorkspaceAPI
from gtm.clock import now
from gtm.crm.models import Campaign
from gtm.models import OutboxAction, WorkItem
from gtm.workspace import CALL_OUTCOMES, OUTCOMES
from gtm.workspace_queries import TASKS

from .config import DialerError, profile
from .context import dial_context, opener_counts
from .media import (asset_path, fingerprint, hidden, maybe_queue_coaching, media_action, observe_recording,
                    reconcile_recording, start_recording, stop_recording)
from .models import Attempt, Recording
from .openers import opener_settings, preview_access, update_opener
from .services import cancel_reservation, claim_grant, disposition, eligible, grant_value, next_prospect, observe, owned_attempts, reserve
from .voice import clear_empty_call, hang_up, reconcile, simulate_start, token


OUTCOME_NAMES = OUTCOMES | {"crm_gatekeeper": "Gatekeeper"}
CALL_SID = re.compile(r"CA[a-fA-F0-9]{32}")
RECORDING_SID = re.compile(r"RE[a-fA-F0-9]{32}")


class AttemptForm(serializers.Serializer):
    key = serializers.UUIDField()
    override = serializers.CharField(required=False, default="", allow_blank=True, max_length=200)


class WrapUpForm(serializers.Serializer):
    key = serializers.UUIDField()
    value = serializers.ChoiceField(choices=sorted(CALL_OUTCOMES))
    notes = serializers.CharField(default="", allow_blank=True, max_length=10000)
    operator_zone = serializers.CharField(default="Europe/Amsterdam", max_length=100)
    callback_zone = serializers.CharField(default="", allow_blank=True, max_length=100)
    callback_local = serializers.CharField(default="", allow_blank=True, max_length=30)
    callback_occurrence = serializers.ChoiceField(choices=["first", "second"], default="", allow_blank=True)
    meeting_date = serializers.CharField(default="", allow_blank=True, max_length=10)
    target = serializers.BooleanField(default=None, allow_null=True)
    heard = serializers.BooleanField(default=None, allow_null=True)
    continued = serializers.BooleanField(default=None, allow_null=True)
    ask = serializers.ChoiceField(choices=["unknown", "not asked", "accepted", "declined", "postponed"], required=False)
    objection = serializers.CharField(max_length=100, required=False, allow_blank=True)
    line_type = serializers.ChoiceField(choices=["unknown", "direct", "switchboard"], required=False)
    opener_capture = serializers.ChoiceField(choices=["captured", "absent", "unknown"], default="unknown")

    def validate_operator_zone(self, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise serializers.ValidationError("Choose a valid operator time zone.") from None
        return value


def sync_status(attempt):
    if not attempt.outbox_id:
        return attempt.sync_state
    outbox = attempt.outbox
    if outbox.state != OutboxAction.State.CONFIRMED:
        return outbox.state
    status = outbox.payload.get("dialer_result")
    return status or "confirmed"


def recording_data(attempt):
    recording = Recording.objects.filter(attempt=attempt).first()
    if not recording:
        return None
    status = recording.status
    if hidden(recording) and status != "deleted":
        status = "deleting"
    playable = bool(recording.relative_path and status not in {"deleting", "deleted", "quarantined"})
    if playable and not asset_path(recording).is_file():
        status, playable = "unavailable", False
    return {
        "status": status, "decision": recording.decision, "started_at": recording.started_at,
        "error": recording.error, "stage": recording.stage,
        "audio": f"/api/dialer/attempts/{attempt.pk}/audio/" if playable else None,
        "segments": recording.segments if playable else [], "coaching": recording.coaching if playable else {},
    }


def attempt_data(attempt):
    context = attempt.context
    item = attempt.work
    return {
        "id": str(attempt.pk), "mode": attempt.mode, "work": str(attempt.work_id), "state": attempt.state,
        "line_open": attempt.line_open, "wrap_up": attempt.wrap_up, "issue": attempt.issue,
        "answered_at": attempt.answered_at, "ended_at": attempt.ended_at, "destination": attempt.destination,
        "caller_id": attempt.caller_id, "context": context, "receipt": attempt.outcome_receipt,
        "sync": sync_status(attempt), "recording": recording_data(attempt),
        "follow_up_at": item.follow_up_at if attempt.touch_id else None,
    }


def validate(form_type, request):
    form = form_type(data=request.data)
    form.is_valid(raise_exception=True)
    return dict(form.validated_data)


class DialerAPI(WorkspaceAPI):
    def handle_exception(self, exc):
        if isinstance(exc, (WorkItem.DoesNotExist, Attempt.DoesNotExist, Recording.DoesNotExist)):
            exc = Http404()
        if isinstance(exc, DialerError):
            return Response({"detail": str(exc)}, status=409)
        return super().handle_exception(exc)


class DeskAPI(DialerAPI):
    def get(self, request):
        if request.user.get_username() != settings.DIALER_OPERATOR:
            return Response({"enabled": False})
        try:
            mode, _, _ = profile(request.user)
            enabled, issue = True, ""
        except DialerError as exc:
            mode, enabled, issue = settings.DIALER_MODE, False, str(exc)
        attempts = owned_attempts(request.user).select_related("work", "outbox")
        pending = attempts.filter(line_open=True) | attempts.filter(wrap_up=True)
        return Response({
            "enabled": enabled, "mode": mode, "issue": issue,
            "pending": [{"id": str(item.pk), "work": str(item.work_id), "state": item.state,
                         "company": item.context["company"]} for item in pending.order_by("created_at")],
            "callbacks": [{"id": str(item.pk), "company": item.context["company"], "at": item.work.follow_up_at,
                           "zone": item.outcome_receipt["callback_zone"]}
                          for item in attempts.filter(outcome_receipt__value="crm_callback",
                                                      work__follow_up_at__isnull=False).order_by("work__follow_up_at")],
            "experiments": opener_counts(attempts),
        })


class OpenerForm(serializers.Serializer):
    version = serializers.CharField(allow_null=True, max_length=60)
    opener = serializers.CharField(max_length=4000)
    script = serializers.CharField(max_length=12000, allow_blank=True)
    experiment = serializers.UUIDField(allow_null=True)


class OpenerAPI(DialerAPI):
    def get(self, request, campaign_id):
        preview_access(request.user)
        campaign = get_object_or_404(Campaign, pk=campaign_id)
        return Response(opener_settings(campaign, settings.DIALER_SCOPE))

    def post(self, request, campaign_id):
        preview_access(request.user)
        return Response(update_opener(campaign_id, settings.DIALER_SCOPE, validate(OpenerForm, request)))


class NextProspectAPI(DialerAPI):
    def get(self, request, attempt_id):
        attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id)
        return Response({"prospect": next_prospect(attempt, request.user, now())})


class WorkDialerAPI(DialerAPI):
    def get(self, request, item_id):
        mode, _, caller = profile(request.user)
        item = get_object_or_404(TASKS, pk=item_id, channel="call")
        attempts = owned_attempts(request.user).filter(work=item).order_by("-created_at")
        if existing := attempts.first():
            if existing.line_open or existing.wrap_up or existing.touch_id:
                return Response({"attempt": attempt_data(existing), "context": existing.context})
        at = now()
        context = dial_context(item, settings.DIALER_SCOPE, mode, at)
        try:
            phone = eligible(item, at, mode)
            issue = ""
        except DialerError as exc:
            phone = item.message.enrollment.slot.contact.phone
            issue = "No dialer call is linked to this work item." if item.state == WorkItem.State.DONE else str(exc)
        return Response({"attempt": None, "context": context, "destination": phone,
                         "caller_id": caller, "mode": mode, "issue": issue, "outcomes": OUTCOME_NAMES})

    def post(self, request, item_id):
        get_object_or_404(TASKS, pk=item_id, channel="call")
        data = validate(AttemptForm, request)
        attempt, created = reserve(request.user, item_id, data["key"], now(), data["override"])
        payload = {"attempt": attempt_data(attempt)}
        if attempt.request_id == data["key"] and attempt.line_open and attempt.authorized_at is None:
            payload["grant"] = grant_value(attempt)
        if created:
            return Response(payload, status=201)
        return Response(payload)


class AttemptAPI(DialerAPI):
    action = None

    def get(self, request, attempt_id):
        attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id)
        return Response(attempt_data(attempt))

    def post(self, request, attempt_id):
        attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id)
        at = now()
        if self.action == "token":
            return Response({"token": token(request.user, attempt)})
        if self.action == "simulate":
            attempt = simulate_start(attempt, at)
        elif self.action == "hangup":
            state = request.data.get("status", "completed")
            if state not in {"completed", "no-answer", "busy", "failed", "canceled"}:
                raise DialerError("Choose a valid simulated destination state.")
            attempt = hang_up(attempt, at, state)
            reconcile_recording(attempt, at)
        elif self.action == "reconcile":
            if attempt.authorized_at is None and attempt.expires_at <= timezone.now():
                attempt = cancel_reservation(request.user, attempt.pk, at)
            else:
                attempt = reconcile(attempt, at)
            reconcile_recording(attempt, at)
        elif self.action == "reviewed-empty":
            evidence = request.data.get("evidence", "")
            if not isinstance(evidence, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{8,180}", evidence):
                raise DialerError("Enter a provider investigation reference without personal data.")
            attempt = clear_empty_call(attempt, evidence, at)
        elif self.action == "outcome":
            attempt = disposition(request.user, attempt.pk, at=at, **validate(WrapUpForm, request))
            maybe_queue_coaching(attempt)
        elif self.action == "record":
            consent = request.data.get("consent")
            if not isinstance(consent, bool):
                raise DialerError("Record an explicit consent decision.")
            start_recording(attempt, consent)
        elif self.action == "stop-recording":
            attempt = stop_recording(attempt, at)
        elif self.action in {"retry-media", "delete-media"}:
            get_object_or_404(Recording, attempt=attempt)
            media_action(attempt, "delete" if self.action == "delete-media" else "retry")
        return Response(attempt_data(attempt))


def stream_audio(path, start, count):
    with path.open("rb") as file:
        file.seek(start)
        while count and (chunk := file.read(min(count, 65536))):
            yield chunk
            count -= len(chunk)


class AudioAPI(DialerAPI):
    def get(self, request, attempt_id):
        attempt = get_object_or_404(owned_attempts(request.user), pk=attempt_id)
        recording = get_object_or_404(
            Recording.objects.exclude(status__in=["deleting", "deleted", "quarantined"]), attempt=attempt,
        )
        path = asset_path(recording)
        try:
            available = (not hidden(recording) and recording.checksum and path.is_file()
                         and path.stat().st_size == recording.size and fingerprint(path) == recording.checksum)
        except OSError:
            available = False
        if not available:
            return Response({"detail": "Local audio is unavailable. Reconcile or recover the file."}, status=404)
        size = recording.size
        header = request.headers.get("Range")
        start, end = 0, size - 1
        if header:
            match = re.fullmatch(r"bytes=(\d{0,16})-(\d{0,16})", header)
            if match:
                left, right = match.groups()
                if left:
                    start, end = int(left), min(int(right), end) if right else end
                elif right:
                    start = max(size - int(right), 0)
                else:
                    start = size
            if not match or start > end:
                return HttpResponse(status=416, headers={"Content-Range": f"bytes */{size}"})
        result = StreamingHttpResponse(stream_audio(path, start, end - start + 1), content_type="audio/wav",
                                       status=206 if header else 200)
        result["Content-Length"] = str(end - start + 1)
        result["Accept-Ranges"] = "bytes"
        result["Cache-Control"] = "private, no-store"
        result["X-Content-Type-Options"] = "nosniff"
        if header:
            result["Content-Range"] = f"bytes {start}-{end}/{size}"
        return result


def signed(request):
    if settings.DIALER_MODE not in {"controlled", "live"} or not settings.DIALER_AUTH_TOKEN:
        return False
    if request.content_type != "application/x-www-form-urlencoded":
        return False
    original = settings.DIALER_PUBLIC_ORIGIN + request.get_full_path()
    return RequestValidator(settings.DIALER_AUTH_TOKEN).validate(
        original, request.POST, request.headers.get("X-Twilio-Signature", ""),
    ) and request.POST.get("AccountSid") == settings.DIALER_ACCOUNT


@csrf_exempt
@require_POST
def voice_webhook(request):
    if not signed(request):
        return HttpResponse(status=403)
    grant = request.POST.get("DialGrant", "")
    parent = request.POST.get("CallSid", "")
    caller = request.POST.get("From", "")
    try:
        attempt_id = UUID(grant.split(".", 1)[0])
    except ValueError:
        return HttpResponse(status=403)
    if not CALL_SID.fullmatch(parent) or not caller.startswith("client:"):
        return HttpResponse(status=403)
    attempt, result = claim_grant(attempt_id, grant, request.POST["AccountSid"], caller[7:], parent, now())
    response = VoiceResponse()
    if result == "authorized":
        dial = Dial(answer_on_bridge=True, caller_id=attempt.caller_id, timeout=25, time_limit=900)
        dial.number(attempt.destination, status_callback=f"{settings.DIALER_PUBLIC_ORIGIN}/twilio/progress/{attempt.pk}/",
                    status_callback_method="POST", status_callback_event="initiated ringing answered completed")
        response.append(dial)
        return HttpResponse(str(response), content_type="application/xml")
    if result == "invalid":
        return HttpResponse(status=403)
    # Controlled tests select between non-dial responses. An established call must survive the selected behavior.
    if result == "replay" and settings.DIALER_REPLAY_RESPONSE != "empty":
        return HttpResponse(status=409)
    return HttpResponse(str(response), content_type="application/xml")


@csrf_exempt
@require_POST
def progress_webhook(request, attempt_id):
    if not signed(request):
        return HttpResponse(status=403)
    body = request.POST
    child, parent = body.get("CallSid", ""), body.get("ParentCallSid", "")
    try:
        sequence = int(body["SequenceNumber"]) if "SequenceNumber" in body else None
    except ValueError:
        return HttpResponse(status=400)
    if not CALL_SID.fullmatch(child) or not CALL_SID.fullmatch(parent) or (
            sequence is not None and not 0 <= sequence < 2**31):
        return HttpResponse(status=400)
    attempt = Attempt.objects.filter(pk=attempt_id, account=body["AccountSid"]).first()
    if not attempt:
        return HttpResponse(status=404)
    if body.get("To") != attempt.destination:
        return HttpResponse(status=409)
    ok = observe(attempt_id, attempt.account, child, "child", body.get("CallStatus"), now(),
                 parent_sid=parent, sequence=sequence)
    return HttpResponse(status=204 if ok else 409)


@csrf_exempt
@require_POST
def recording_webhook(request, attempt_id):
    if not signed(request):
        return HttpResponse(status=403)
    body = request.POST
    sid, parent, status = body.get("RecordingSid", ""), body.get("CallSid", ""), body.get("RecordingStatus")
    if not RECORDING_SID.fullmatch(sid) or not CALL_SID.fullmatch(parent) or status not in {"in-progress", "completed", "absent"}:
        return HttpResponse(status=400)
    stamp = body.get("RecordingStartTime")
    try:
        started = parse_datetime(stamp) if stamp else None
        if stamp and started is None:
            from email.utils import parsedate_to_datetime
            started = parsedate_to_datetime(stamp)
        if started and timezone.is_naive(started):
            started = None
    except ValueError:
        started = None
    ok = observe_recording(attempt_id, body["AccountSid"], parent, sid, status, started)
    return HttpResponse(status=204 if ok else 409)
