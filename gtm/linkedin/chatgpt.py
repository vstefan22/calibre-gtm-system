"""Loopback Sign in with ChatGPT and owner-scoped editorial credentials."""

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import tempfile
from contextlib import contextmanager
from fcntl import LOCK_EX, flock
from pathlib import Path
from time import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

import jwt
from django.conf import settings

from .providers import ProviderBlocked, ProviderUnavailable

ISSUER = "https://auth.openai.com"
API = "https://api.openai.com/v1"
TOKEN = ISSUER + "/api/accounts/oauth/token"
CALLBACK_PATH = "/api/linkedin/chatgpt/callback/"
SCOPES = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PROVIDER = "openai_chatgpt"
SESSION_KEY = "linkedin_chatgpt_pending"
STAGE_MODELS = {
    "mine": ("gpt-6.2-sol", "medium", ("gpt-6.1-sol",)),
    "write": ("gpt-6.1-terra", "low", ("gpt-6.2-sol", "gpt-6.1-sol")),
    "review": ("gpt-6.2-sol", "medium", ("gpt-6.1-sol",)),
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class CallbackLogFilter(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and record.args and isinstance(record.args[0], str):
            request_line = re.sub(r"(" + re.escape(CALLBACK_PATH) + r")\?[^\s]+", r"\1", record.args[0])
            record.args = (request_line, *record.args[1:])
        return True


def request_openai(url, *, data=None, token=None, stream=False):
    headers = {"Accept": "text/event-stream" if stream else "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if isinstance(data, dict):
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    elif data:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        return build_opener(NoRedirect()).open(Request(url, data=data, headers=headers), timeout=35)
    except HTTPError as exc:
        with exc:
            try:
                error = json.loads(exc.read(65536)).get("error")
                code = error.get("code") if isinstance(error, dict) else error
            except (ValueError, OSError, AttributeError):
                code = None
        if code in {"subscription_sharing_usage_limit_exceeded", "subscription_sharing_usage_unavailable", "insufficient_quota", "usage_limit_reached"} or exc.code == 429:
            raise ProviderBlocked("ChatGPT usage is limited. Check ChatGPT Usage and retry when capacity is available.") from None
        if exc.code in {401, 403}:
            raise ProviderBlocked("ChatGPT declined access. Check the connection and workspace permissions.") from None
        if exc.code < 500:
            raise ProviderBlocked("ChatGPT declined the request. Check the account, model availability and tool permissions.") from None
        raise ProviderUnavailable("OpenAI is temporarily unavailable.") from None
    except (OSError, URLError):
        raise ProviderUnavailable("Could not reach OpenAI. Retry when the connection is available.") from None


def request_json(url, *, data=None, token=None):
    try:
        with request_openai(url, data=data, token=token) as response:
            result = json.loads(response.read(2_000_000))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (ValueError, OSError):
        raise ProviderUnavailable("OpenAI returned an unreadable response.") from None


def origin():
    configured = settings.CHATGPT_EDITORIAL_ORIGIN
    parsed = urlsplit(configured)
    if (parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port
            or configured != f"http://127.0.0.1:{parsed.port}"):
        raise ProviderBlocked("OpenAI sign-in requires a configured 127.0.0.1 preview origin.")
    return configured


def storage():
    root = Path(settings.CHATGPT_EDITORIAL_STORAGE)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    metadata = root.lstat()
    if root.is_symlink() or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        raise ProviderBlocked("ChatGPT credential storage must be a private directory owned by the preview user.")
    return root


@contextmanager
def locked_record(key):
    root = storage()
    record = root / (str(key) + ".json")
    fd = os.open(root / (str(key) + ".lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        flock(lock, LOCK_EX)
        yield record


def read_record(path):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "r") as file:
            metadata = os.fstat(file.fileno())
            if metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
                raise ProviderBlocked("ChatGPT credentials must be readable by the preview user only.")
            return json.load(file)
    except FileNotFoundError:
        return {}


def save_record(path, value):
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as file:
            json.dump(value, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def owner_key(owner):
    database = settings.DATABASES["default"]
    scope = "\0".join(str(database[key]) for key in ("HOST", "PORT", "NAME"))
    return hashlib.sha256(f"{scope}\0{owner.pk}\0{owner.date_joined.isoformat()}".encode()).hexdigest()


def owner_record(owner):
    # Atomic replacement lets readers see a consistent snapshot during refresh.
    return read_record(storage() / (owner_key(owner) + ".json"))


def selected_provider(owner):
    return PROVIDER if owner_record(owner).get("enabled") else settings.LINKEDIN_EDITORIAL_PROVIDER


def usage_key(surface):
    return "blog_enabled" if surface == "blog" else "enabled"


def return_surface(request):
    pending = request.session.get(SESSION_KEY) or {}
    return "blog" if pending.get("surface") == "blog" else "linkedin"


def begin(request, *, surface="linkedin"):
    if request.build_absolute_uri("/").rstrip("/") != origin():
        raise ProviderBlocked(f"Open Calibre GTM at {origin()} to connect ChatGPT.")
    with locked_record("host") as path:
        host = read_record(path).get("id")
        if not host:
            host = f"urn:uuid:{uuid4()}"
            save_record(path, {"id": host})
    current = owner_record(request.user)
    verifier = secrets.token_urlsafe(64)
    pending = {
        "owner": owner_key(request.user), "state": secrets.token_urlsafe(), "nonce": secrets.token_urlsafe(),
        "verifier": verifier, "issued": current.get("client_id"), "started": time(),
        "redirect_uri": origin() + CALLBACK_PATH, "surface": surface,
    }
    request.session[SESSION_KEY] = pending
    args = {
        "client_id": pending["issued"] or "dynamic_agent_client", "ext_agent_host_id": host,
        "response_type": "code", "redirect_uri": pending["redirect_uri"], "resource": API,
        "scope": SCOPES, "state": pending["state"], "nonce": pending["nonce"],
        "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("="),
        "code_challenge_method": "S256",
    }
    if not pending["issued"]:
        args["agent_name_hint"] = "Calibre GTM"
    elif current.get("id_token"):
        args["id_token_hint"] = current["id_token"]
        args["prompt"] = "consent"
    return ISSUER + "/api/accounts/authorize?" + urlencode(args)


def verify_identity(id_token, client_id, nonce):
    try:
        key = jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json", timeout=15).get_signing_key_from_jwt(id_token)
        claims = jwt.decode(id_token, key.key, algorithms=["RS256"], audience=client_id, issuer=ISSUER,
                            options={"require": ["exp", "sub", "nonce"]})
        if claims["nonce"] != nonce or claims.get("azp", client_id) != client_id:
            raise jwt.InvalidTokenError
        return claims
    except (jwt.PyJWTError, ValueError, TypeError):
        raise ProviderBlocked("OpenAI sign-in could not verify the account. Start again in Calibre GTM.") from None


def token_fields(result, previous=None):
    granted = result.get("scope", (previous or {}).get("scope", ""))
    if not isinstance(granted, str) or not {"chatgpt.tokens.use.direct", "resource.invoke"}.issubset(granted.split()):
        raise ProviderBlocked("Allow ChatGPT plan usage when connecting Calibre GTM.")
    access = result.get("access_token")
    refresh = result.get("refresh_token") or (previous or {}).get("refresh_token")
    lifespan = result.get("expires_in")
    if (not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh
            or not isinstance(lifespan, int) or lifespan <= 0):
        raise ProviderBlocked("OpenAI did not return a usable sign-in session. Reconnect ChatGPT.")
    return {"access_token": access, "refresh_token": refresh, "expires": time() + lifespan, "scope": granted}


def complete(request):
    pending = request.session.pop(SESSION_KEY, None)
    if (not request.user.is_authenticated or request.build_absolute_uri("/").rstrip("/") != origin()
            or not pending or pending["owner"] != owner_key(request.user) or time() - pending["started"] > 600
            or not secrets.compare_digest(pending["state"].encode(), request.GET.get("state", "").encode())):
        raise ProviderBlocked("The ChatGPT sign-in session expired. Start again in Calibre GTM.")
    code = request.GET.get("code")
    issued = request.GET.get("client_id") or pending["issued"]
    if (not code or request.GET.get("error") or not issued or issued == "dynamic_agent_client"
            or (pending["issued"] and issued != pending["issued"])):
        raise ProviderBlocked("The ChatGPT sign-in request did not complete.")
    result = request_json(TOKEN, data=urlencode({
        "grant_type": "authorization_code", "client_id": issued, "code": code,
        "redirect_uri": pending["redirect_uri"], "code_verifier": pending["verifier"], "resource": API,
    }).encode())
    if not isinstance(result.get("id_token"), str):
        raise ProviderBlocked("OpenAI did not return a verifiable account identity.")
    claims = verify_identity(result["id_token"], issued, pending["nonce"])
    fields = token_fields(result)
    with locked_record(owner_key(request.user)) as path:
        current = read_record(path)
        if current and (current["client_id"] != issued or current["subject"] != claims["sub"]):
            raise ProviderBlocked("Disconnect the saved ChatGPT account before connecting a different one.")
        save_record(path, {**fields, "client_id": issued, "subject": claims["sub"], "enabled": False,
                           "email": claims.get("email", ""), "id_token": result["id_token"], "models": {}, "blog_enabled": False})


def access_token(owner, *, enabled=False, surface="linkedin"):
    with locked_record(owner_key(owner)) as path:
        current = read_record(path)
        if not current or (enabled and not current.get(usage_key(surface))):
            page = "Blog" if surface == "blog" else "LinkedIn Content"
            raise ProviderBlocked(f"Connect ChatGPT and confirm subscription-only usage in {page}.")
        if current["expires"] < time() + 60:
            result = request_json(TOKEN, data=urlencode({
                "grant_type": "refresh_token", "client_id": current["client_id"],
                "refresh_token": current["refresh_token"], "resource": API,
            }).encode())
            current.update(token_fields(result, current))
            save_record(path, current)
        return current["access_token"]


def configure(owner, action, *, surface="linkedin"):
    if action == "enable":
        token = access_token(owner)
        models = request_json(API + "/models", token=token).get("models", [])
        catalog = {model["slug"]: model["display_name"] for model in models if isinstance(model, dict)
                   and model.get("visibility") == "list" and isinstance(model.get("slug"), str)
                   and isinstance(model.get("display_name"), str)}
        for stage in STAGE_MODELS:
            pick_model(stage, catalog)
    with locked_record(owner_key(owner)) as path:
        current = read_record(path)
        if action == "disconnect":
            path.unlink(missing_ok=True)
        elif current:
            if action == "enable":
                if current["access_token"] != token:
                    raise ProviderBlocked("The connection changed. Confirm the settings again.")
                current["models"] = catalog
            current[usage_key(surface)] = action == "enable"
            save_record(path, current)
        else:
            raise ProviderBlocked("Connect ChatGPT before enabling generation.")


def pick_model(stage, catalog):
    preferred, effort, fallback = STAGE_MODELS[stage]
    override = settings.CHATGPT_EDITORIAL_MODELS.get(stage)
    candidates = (override,) if override else (preferred, *fallback)
    for slug in candidates:
        if slug in catalog:
            return slug, effort
    raise ProviderBlocked("The ChatGPT account does not offer a configured model for every editorial stage.")


def connection(owner, *, surface="linkedin"):
    record = owner_record(owner)
    models = {}
    enabled = bool(record.get(usage_key(surface)))
    if enabled:
        catalog = record["models"]
        models = {stage: catalog[pick_model(stage, catalog)[0]] for stage in STAGE_MODELS}
    return {"connected": bool(record), "enabled": enabled, "email": record.get("email", ""),
            "models": models, "origin": origin()}
