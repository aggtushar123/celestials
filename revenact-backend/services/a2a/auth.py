"""Who is asking (A2A spec A-2).

Gemini Enterprise signs the person in with Google and sends their OAuth
access token as `Authorization: Bearer`. The token is the person: Google
is asked whose it is and which OAuth client it was issued to, and it is
accepted only when that client is ours (`A2A_OAUTH_CLIENT_IDS`), the email
is verified, and an active Alfred user has that email. Everything then
runs under that user's own visibility, like every other way in.

A seat (`A2A_SEATS`, `google-email=alfred-email`) lets the owner name the
Alfred user a Google account stands for, when that person's Alfred login is
not a Google address. It is the owner's own list, never the caller's word,
and the seat wins over an Alfred user who happens to share the Google email.

A token issued to any other client says nothing here: without the client
check, any app a person ever signed in to with Google could act as them.
"""

import hashlib
import logging

import httpx
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache

logger = logging.getLogger(__name__)

TOKENINFO = "https://oauth2.googleapis.com/tokeninfo"
TIMEOUT_SECONDS = 5
#: How long an accepted token is remembered, so one conversation does not
#: ask Google on every message. Never longer than the token has left.
REMEMBER_SECONDS = 300


def _ask_google(token):
    """Google's own account of the token, or None when it has none."""
    try:
        response = httpx.get(TOKENINFO, params={"access_token": token}, timeout=TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        logger.warning("a2a: could not reach Google to check the sign-in: %s", type(exc).__name__)
        return None
    if response.status_code != 200:
        return None
    try:
        return response.json()
    except ValueError:
        return None


def _email_of(info):
    """The verified email a token of ours belongs to, else ''."""
    if not isinstance(info, dict):
        return ""
    allowed = set(settings.A2A_OAUTH_CLIENT_IDS)
    if not allowed or info.get("aud") not in allowed:
        return ""
    if str(info.get("email_verified")).lower() != "true":
        return ""
    try:
        if int(info.get("expires_in", 0)) <= 0:
            return ""
    except (TypeError, ValueError):
        return ""
    return str(info.get("email") or "").strip().lower()


def seat_of(email):
    """The Alfred email this Google email signs in as: its seat, else itself."""
    for pair in settings.A2A_SEATS:
        google, _, alfred = str(pair).partition("=")
        if google.strip().lower() == email and alfred.strip():
            return alfred.strip().lower()
    return email


def user_for(request):
    """The Alfred user behind the request's bearer token, or None."""
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    if not token:
        return None
    key = "a2a:token:" + hashlib.sha256(token.encode()).hexdigest()
    user_id = cache.get(key)
    User = get_user_model()
    if user_id is None:
        info = _ask_google(token)
        email = _email_of(info)
        if not email:
            return None
        user = User.objects.filter(email__iexact=seat_of(email), is_active=True).first()
        if user is None:
            return None
        left = int(info.get("expires_in", 0))
        cache.set(key, user.pk, min(REMEMBER_SECONDS, left))
        return user
    return User.objects.filter(pk=user_id, is_active=True).first()
