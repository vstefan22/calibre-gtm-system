import re
from urllib.parse import urlsplit

import phonenumbers
from django.conf import settings


SYNTHETIC_PHONE = re.compile(r"\+120255501[0-9]{2}")
SIM_ACCOUNT = "simulation"
SIM_CALLER_ID = "+12025550199"


class DialerError(Exception):
    pass


def profile(operator=None):
    mode = settings.DIALER_MODE
    if mode not in {"simulation", "controlled", "live"}:
        raise DialerError("Dialer is disabled.")
    if operator is not None and operator.get_username() != settings.DIALER_OPERATOR:
        raise DialerError("Dialer access is restricted to the configured operator.")
    if mode == "simulation":
        return mode, SIM_ACCOUNT, SIM_CALLER_ID
    values = (settings.DIALER_ACCOUNT, settings.DIALER_APP, settings.DIALER_KEY,
              settings.DIALER_KEY_SECRET, settings.DIALER_AUTH_TOKEN, settings.DIALER_CALLER_ID)
    origin = urlsplit(settings.DIALER_PUBLIC_ORIGIN)
    if not all(values) or origin.scheme != "https" or not origin.hostname or origin.path or origin.query or origin.fragment:
        raise DialerError("Twilio configuration is incomplete.")
    if normalize(settings.DIALER_CALLER_ID, ("US",)) != settings.DIALER_CALLER_ID:
        raise DialerError("Configure a US caller ID in E.164 format.")
    if mode == "live" and (not settings.DIALER_LIVE_APPROVED or settings.DIALER_REPLAY_RESPONSE not in {"conflict", "empty"}):
        raise DialerError("Live dialing requires explicit approval and a verified replay response.")
    if mode == "controlled" and not settings.DIALER_TEST_NUMBERS:
        raise DialerError("Configure an explicit controlled destination allowlist.")
    return mode, settings.DIALER_ACCOUNT, settings.DIALER_CALLER_ID


def normalize(value, allowed):
    try:
        number = phonenumbers.parse(value, allowed[0] if len(allowed) == 1 else None)
    except phonenumbers.NumberParseException:
        return None
    if number.extension or not phonenumbers.is_valid_number(number):
        return None
    region = phonenumbers.region_code_for_number(number)
    if region not in allowed or not phonenumbers.is_valid_number_for_region(number, region):
        return None
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def destination(item, mode):
    enrollment = item.message.enrollment
    contact = enrollment.slot.contact
    synthetic = enrollment.company.domain.endswith(".example") and (contact.apollo_id or "").startswith("sim-")
    if mode == "simulation":
        if synthetic and SYNTHETIC_PHONE.fullmatch(contact.phone):
            return contact.phone
        raise DialerError("Simulation requires a reserved synthetic contact and phone number.")
    if mode == "controlled":
        phone = normalize(contact.phone, ("US", "NL"))
        if synthetic and phone in settings.DIALER_TEST_NUMBERS and not SYNTHETIC_PHONE.fullmatch(phone):
            return phone
        raise DialerError("Use an explicitly allowlisted owned or consenting destination on a synthetic test task.")
    allowed = ("US",) if settings.DIALER_SCOPE == "calibre" else settings.DIALER_DESTINATIONS
    phone = normalize(contact.phone, allowed)
    if synthetic or not phone:
        raise DialerError("The destination is unverified or outside the approved countries.")
    return phone


def recording_policy(mode):
    if mode == "simulation":
        return "preview-consent-v1"
    if settings.DIALER_RETENTION_DAYS > 0:
        return settings.DIALER_RECORDING_POLICY
    return ""
