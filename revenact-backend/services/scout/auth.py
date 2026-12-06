"""Who may ask the news scout: another service, never a person. The caller
sends a Google-signed identity token for its own service account
(`Authorization: Bearer`); it is accepted only when Google says the token is
for this agent (`SCOUT_AUDIENCE`), its email is verified, and that service
account is on the owner's list (`SCOUT_CALLERS`)."""

import hashlib
import logging

import httpx
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

TOKENINFO = "https://oauth2.googleapis.com/tokeninfo"
TIMEOUT_SECONDS = 5
REMEMBER_SECONDS = 300


def _ask_google(token):
    try:
        response = httpx.get(TOKENINFO, params={"id_token": token}, timeout=TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        logger.warning("scout: could not reach Google to check the caller: %s", type(exc).__name__)
        return None
    if response.status_code != 200:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def _caller_of(info):
    """The service account a token of ours belongs to, else ''."""
    if not isinstance(info, dict):
        return ""
    if not settings.SCOUT_AUDIENCE or info.get("aud") != settings.SCOUT_AUDIENCE:
        return ""
    if str(info.get("email_verified")).lower() != "true":
        return ""
    email = str(info.get("email") or "").strip().lower()
    allowed = {str(caller).strip().lower() for caller in settings.SCOUT_CALLERS}
    return email if email in allowed else ""


def caller_for(request):
    """The service account behind the request's bearer token, or ''."""
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not token:
        return ""
    key = "scout:token:" + hashlib.sha256(token.encode()).hexdigest()
    known = cache.get(key)
    if known:
        return known
    # SOC2:AUTH-01 Google's own account of the token, never the caller's word
    caller = _caller_of(_ask_google(token))
    if caller:
        cache.set(key, caller, REMEMBER_SECONDS)
    return caller
