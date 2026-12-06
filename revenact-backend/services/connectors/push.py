"""A ticket source tells us something changed (live health spec, delivery 4).

Jira, Zendesk and Freshdesk can each call a URL when a ticket changes. That
call is treated as a **wake-up, not as data**: once the sender has proved it
holds this connector's push secret, the connector's ordinary incremental
sync runs at once (`sync.sync_connector`), exactly as the Gmail push syncs
the mailbox it woke. Nothing in the body is read, so there are no vendor
payload formats to parse or trust, and a push can never file anything the
poll would not.

**The secret** is minted here, kept in the connector's encrypted
credentials, and shown to the admin once. A sender proves it with
`Authorization: Bearer <secret>` or `X-Alfred-Token: <secret>` (Zendesk and
Freshdesk webhooks, a Jira automation's web request), or with a hex
HMAC-SHA256 of the raw body in `X-Hub-Signature` (a Jira system webhook
with a secret) or `X-Alfred-Signature`.

**Bursts collapse.** One sync per connector at a time, held by a Postgres
advisory lock. A push that arrives during a sync leaves a note
(`sync_requested_at`) and returns; the running sync goes round once more
when it finishes, and the scheduled poll picks up anything left.

**The poll stays as the safety net** (LH-3): a connector that has had a
push in the last day is polled hourly instead of every pass (`due`).
"""

import hashlib
import hmac
import secrets
import zlib
from datetime import timedelta

from django.db import connection
from django.utils import timezone

from .models import Connector

#: The sources that can call us when a ticket changes.
PROVIDERS = (Connector.Provider.JIRA, Connector.Provider.ZENDESK, Connector.Provider.FRESHDESK)
TOKEN_KEY = "push_token"
SIGNATURE_HEADERS = ("X-Hub-Signature", "X-Alfred-Signature", "X-Revenact-Signature")
#: A push-fed connector's poll: this long after its last sync, while a push
#: has arrived within `PUSH_FRESH`.
SAFETY_NET = timedelta(minutes=55)
PUSH_FRESH = timedelta(hours=24)
#: Passes one wake may run: its own, and one more for pushes that arrived meanwhile.
MAX_PASSES = 2


def supported(connector):
    return connector.provider in PROVIDERS


def enable(connector):
    """Mint (or replace) the connector's push secret. Returns it: the only
    time it is ever returned."""
    token = secrets.token_urlsafe(32)
    creds = connector.get_credentials()
    creds[TOKEN_KEY] = token
    connector.set_credentials(creds)
    connector.push_enabled = True
    connector.save(update_fields=["credentials", "push_enabled"])
    return token


def disable(connector):
    creds = connector.get_credentials()
    creds.pop(TOKEN_KEY, None)
    connector.set_credentials(creds)
    connector.push_enabled = False
    connector.save(update_fields=["credentials", "push_enabled"])


def authentic(request, raw, secret):
    """Whether the caller proved it holds `secret`. Constant-time."""
    if not secret:
        return False
    bearer = request.headers.get("Authorization", "")
    offered = [
        bearer[7:].strip() if bearer[:7].lower() == "bearer " else "",
        request.headers.get("X-Alfred-Token", ""),
        request.headers.get("X-Revenact-Token", ""),
    ]
    if any(token and hmac.compare_digest(token, secret) for token in offered):
        return True
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    for name in SIGNATURE_HEADERS:
        signature = request.headers.get(name, "").lower().removeprefix("sha256=")
        if signature and hmac.compare_digest(signature, expected):
            return True
    return False


def _lock_key(connector_id):
    return zlib.crc32(f"revenact-connector-push:{connector_id}".encode())


def _try_lock(key):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        return cursor.fetchone()[0]


def _unlock(key):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


def wake(connector):
    """A verified push arrived: sync now, or leave a note for the sync that
    is running. Returns (synced, counts)."""
    from .sync import sync_connector

    now = timezone.now()
    Connector.objects.filter(pk=connector.pk).update(last_push_at=now)
    key = _lock_key(connector.pk)
    if not _try_lock(key):
        Connector.objects.filter(pk=connector.pk).update(sync_requested_at=now)
        return False, None
    total = {"created": 0, "updated": 0, "unmatched": 0}
    try:
        for _ in range(MAX_PASSES):
            Connector.objects.filter(pk=connector.pk).update(sync_requested_at=None)
            connector.refresh_from_db()
            counts = sync_connector(connector)
            for name in total:
                total[name] += counts[name]
            if not Connector.objects.filter(
                pk=connector.pk, sync_requested_at__isnull=False
            ).exists():
                break
    finally:
        _unlock(key)
    return True, total


def due(connector, now=None):
    """Whether the scheduled poll should sync this connector on this pass.
    Always, unless pushes are arriving: then only as the safety net, or when
    a push left a note nobody has acted on."""
    now = now or timezone.now()
    if not connector.push_enabled or connector.sync_requested_at is not None:
        return True
    if connector.last_push_at is None or connector.last_push_at < now - PUSH_FRESH:
        return True
    return connector.last_synced_at is None or connector.last_synced_at < now - SAFETY_NET
