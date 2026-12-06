"""Signing a watch in from a phone that already is (mobile spec AM-11).

`issue` gives the signed-in member a code to read off their phone; `claim`
turns that code, once, into tokens for whoever typed it. Everything that
makes this safe is here:

- **Short-lived and single-use.** Five minutes, and claiming is one atomic
  update, so two watches cannot both take one code.
- **Only a keyed hash is stored**, with the server's secret, so the table
  alone signs nobody in and a code cannot be looked up from a leak.
- **One live code per member.** Asking again withdraws the last one.
- **Guessing is throttled where it is called** (the sign-in throttle, per
  source address): eight digits and five minutes leave nothing to find.
- **No more than the phone had.** The watch's tokens carry the two-factor
  claim only if the session that made the code did.
"""

import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import PairingCode

DIGITS = 8
LIFETIME = timedelta(minutes=5)


def _hash(code):
    return hmac.new(settings.SECRET_KEY.encode(), code.encode(), hashlib.sha256).hexdigest()


def issue(user, *, mfa=False, now=None):
    """A new code for `user`, returned once: `(code, expires_at)`."""
    now = now or timezone.now()
    prune(now)  # housekeeping rides on the next request for a code
    PairingCode.objects.filter(user=user, claimed_at__isnull=True).delete()
    code = f"{secrets.randbelow(10**DIGITS):0{DIGITS}d}"
    row = PairingCode.objects.create(
        user=user, code_hash=_hash(code), mfa=mfa, expires_at=now + LIFETIME
    )
    return code, row.expires_at


def claim(code, *, now=None):
    """The `PairingCode` this live code belongs to, now spent; None for
    anything else (wrong, expired, already used: never said which)."""
    now = now or timezone.now()
    digits = "".join(ch for ch in str(code or "") if ch.isdigit())
    if len(digits) != DIGITS:
        return None
    taken = PairingCode.objects.filter(
        code_hash=_hash(digits), claimed_at__isnull=True, expires_at__gt=now
    ).update(claimed_at=now)
    if not taken:
        return None
    return PairingCode.objects.select_related("user").get(code_hash=_hash(digits))


def prune(now=None):
    """Spent and expired codes older than a day. Returns how many."""
    now = now or timezone.now()
    gone, _ = PairingCode.objects.filter(expires_at__lt=now - timedelta(days=1)).delete()
    return gone
