from uuid import uuid4

from django.conf import settings
from django.db import transaction
from requests.exceptions import RequestException
from twilio.base.exceptions import TwilioException
from twilio.http.http_client import TwilioHttpClient
from twilio.jwt.access_token import AccessToken
from twilio.jwt.access_token.grants import VoiceGrant
from twilio.rest import Client

from .config import DialerError, profile
from .models import Attempt, Observation, SimulatedCall
from .services import (TERMINAL, cancel_reservation, claim_grant, finish_readback, grant_value, observe)


PROVIDER_ERRORS = (TwilioException, RequestException, OSError, DialerError)


def provider_mode(attempt):
    mode, account, _ = profile()
    if mode == "simulation" or attempt.mode != mode or attempt.account != account:
        raise DialerError("Provider access is disarmed for this attempt.")


def client(attempt):
    provider_mode(attempt)
    return Client(settings.DIALER_KEY, settings.DIALER_KEY_SECRET, settings.DIALER_ACCOUNT,
                  http_client=TwilioHttpClient(timeout=4))


def token(operator, attempt):
    mode, account, _ = profile(operator)
    if mode == "simulation" or attempt.mode != mode or attempt.account != account or not attempt.line_open:
        raise DialerError("No active Twilio session for this attempt.")
    jwt = AccessToken(account, settings.DIALER_KEY, settings.DIALER_KEY_SECRET, ttl=600, identity=attempt.identity)
    jwt.add_grant(VoiceGrant(outgoing_application_sid=settings.DIALER_APP, incoming_allow=False))
    return jwt.to_jwt()


@transaction.atomic
def simulate_start(attempt, at):
    from .media import start_preview_recording

    if attempt.mode != "simulation":
        raise DialerError("Simulation is unavailable for this call.")
    parent = "CA" + uuid4().hex
    claimed, result = claim_grant(attempt.pk, grant_value(attempt), attempt.account, attempt.identity, parent, at)
    if result != "authorized":
        return claimed or attempt
    SimulatedCall.objects.create(attempt=claimed, parent_sid=parent, child_sid="CA" + uuid4().hex,
                                 parent_status="in-progress", child_status="in-progress")
    connected = reconcile(claimed, at)
    if connected.line_open and connected.state == "connected":
        start_preview_recording(connected)
    return connected


def mark_uncertain(attempt, message):
    Attempt.objects.filter(pk=attempt.pk, line_open=True).update(state="uncertain", issue=message)
    attempt.refresh_from_db()
    return attempt


def update_legs(attempt, parent_sid, parent_status, children, at):
    if not observe(attempt.pk, attempt.account, parent_sid, "parent", parent_status, at, readback=True):
        return mark_uncertain(attempt, "Parent call identity could not be verified.")
    for sid, state in children:
        if not observe(attempt.pk, attempt.account, sid, "child", state, at, parent_sid=parent_sid, readback=True):
            return mark_uncertain(attempt, "Destination leg identity could not be verified.")
    return finish_readback(attempt.pk, at, [sid for sid, _ in children])


def reconcile(attempt, at):
    if not attempt.line_open:
        return attempt
    parent = attempt.legs.filter(kind="parent").first()
    if parent is None:
        return attempt if attempt.authorized_at is None else mark_uncertain(
            attempt, "Call authorization exists without a verified parent. Review provider records.",
        )
    if attempt.mode == "simulation":
        simulated = SimulatedCall.objects.filter(attempt=attempt).first()
        if simulated:
            return update_legs(attempt, simulated.parent_sid, simulated.parent_status,
                               [(simulated.child_sid, simulated.child_status)], at)
        return mark_uncertain(attempt, "The simulated provider response is missing.")
    if attempt.account != settings.DIALER_ACCOUNT:
        return mark_uncertain(attempt, "The attempt belongs to a different configured Twilio account.")
    try:
        provider = client(attempt)
        parent_call = provider.calls(parent.sid).fetch()
        if parent_call.account_sid != attempt.account or parent_call.from_ != f"client:{attempt.identity}":
            return mark_uncertain(attempt, "Twilio parent identity requires review.")
        calls = provider.calls.list(parent_call_sid=parent.sid, limit=10)
        if len(calls) == 10 or any(call.account_sid != attempt.account or call.parent_call_sid != parent.sid
                                  or call.to != attempt.destination for call in calls):
            return mark_uncertain(attempt, "Twilio destination evidence requires review.")
        return update_legs(attempt, parent.sid, parent_call.status, [(call.sid, call.status) for call in calls], at)
    except PROVIDER_ERRORS:
        return mark_uncertain(attempt, "Twilio lookup failed. Reconcile this call before dialing.")


def hang_up(attempt, at, simulated_status="completed"):
    if not attempt.line_open:
        return attempt
    if attempt.authorized_at is None:
        return cancel_reservation(attempt.operator, attempt.pk, at)
    if attempt.mode == "simulation":
        SimulatedCall.objects.filter(attempt=attempt).exclude(parent_status__in=TERMINAL).update(
            parent_status="completed", child_status=simulated_status,
        )
        return reconcile(attempt, at)
    attempt = reconcile(attempt, at)
    if not attempt.line_open:
        return attempt
    parent = attempt.legs.filter(kind="parent").first()
    if not parent or attempt.account != settings.DIALER_ACCOUNT:
        return mark_uncertain(attempt, "Verify the Twilio parent before attempting to end the call.")
    try:
        provider = client(attempt)
        for leg in attempt.legs.order_by("kind"):
            call = provider.calls(leg.sid).fetch()
            if call.account_sid != attempt.account or (
                leg.kind == "child" and (call.parent_call_sid != parent.sid or call.to != attempt.destination)
            ) or (leg.kind == "parent" and call.from_ != f"client:{attempt.identity}"):
                return mark_uncertain(attempt, "Call identity conflicts with the original dial.")
            if call.status not in TERMINAL:
                provider.calls(leg.sid).update(status="completed" if call.status == "in-progress" else "canceled")
    except PROVIDER_ERRORS:
        return mark_uncertain(attempt, "Hang-up could not be confirmed. Reconcile this call.")
    return reconcile(attempt, at)


def clear_empty_call(attempt, evidence, at):
    if attempt.mode == "simulation" or attempt.account != settings.DIALER_ACCOUNT or not attempt.line_open:
        raise DialerError("Manual provider review is unavailable for this attempt.")
    verified = reconcile(attempt, at)
    parent = verified.legs.filter(kind="parent").first()
    if (verified.state != "uncertain" or not parent or parent.status not in TERMINAL
            or verified.legs.filter(kind="child").exists()
            or "no visible destination leg" not in verified.issue):
        raise DialerError("Verify a terminal parent with no destination leg before clearing this attempt.")
    Observation.objects.get_or_create(attempt=verified, key="manual-empty-review", defaults={
        "evidence": {"parent": parent.sid, "reference": evidence, "operator": str(verified.operator_id)},
    })
    return finish_readback(verified.pk, at, [], reviewed_empty=True)
