"""Any other system: it POSTs tickets, and any other signal, to us.

Connecting mints a shared secret, shown once. The source sends JSON to
`/api/v1/connectors/<id>/inbound/` with either `X-Alfred-Token: <secret>`
or `X-Alfred-Signature: <hex hmac-sha256 of the body with the secret>`
(the pre-rename `X-Revenact-*` names still work).
Nothing is pulled, so `fetch_tickets` has nothing to do.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .base import RemoteTicket, TicketProvider, as_date, first_line, parse_datetime

STATUSES = {"open", "in-progress", "on-hold", "resolved", "closed"}
PRIORITIES = {"critical", "high", "medium", "low"}


class WebhookProvider(TicketProvider):
    key = "webhook"
    label = "Any other system (webhook)"
    number_prefix = "WH"
    fields = []
    help = "We give you a URL and a secret; your system POSTs tickets to it as JSON."

    def connect(self, form):
        return {}, {"token": secrets.token_urlsafe(32)}

    def fetch_tickets(self, config, creds, cursor):
        return [], cursor, creds


def parse_inbound(payload: dict) -> RemoteTicket:
    """One inbound JSON object → RemoteTicket. Raises ValueError on a bad one."""
    if not isinstance(payload, dict):
        raise ValueError("each ticket must be an object")
    external_id = str(payload.get("external_id") or payload.get("id") or "").strip()
    title = str(payload.get("title") or payload.get("subject") or "").strip()
    if not external_id or not title:
        raise ValueError("external_id and title are required")
    status = str(payload.get("status") or "open").lower().replace("_", "-")
    priority = str(payload.get("priority") or "medium").lower()
    return RemoteTicket(
        external_id=external_id[:128],
        number=str(payload.get("number") or f"WH-{external_id}")[:32],
        title=first_line(title) or title[:255],
        description=str(payload.get("description") or ""),
        status=status if status in STATUSES else "open",
        priority=priority if priority in PRIORITIES else "medium",
        requester_email=str(payload.get("requester_email") or "").strip().lower()[:254],
        requester_name=str(payload.get("requester_name") or "")[:150],
        assignee_name=str(payload.get("assignee_name") or "")[:150],
        url=str(payload.get("url") or "")[:500],
        opened_at=as_date(payload.get("opened_at")),
        resolved_at=as_date(payload.get("resolved_at")),
    )


# --- Any signal (live health spec, delivery 4: LH-3) --------------------------

SENTIMENTS = {"negative": -1, "neutral": 0, "positive": 1, -1: -1, 0: 0, 1: 1}
#: A signal further ahead than this is a clock mistake; one older than the
#: signals' own retention (LH-10) would be pruned on arrival.
MAX_AHEAD = timedelta(days=1)
MAX_AGE = timedelta(days=396)


@dataclass
class RemoteSignal:
    """One signal as a company's own system reports it: when, what kind and
    how it went, for whom. **No text**: nothing else in the object is read."""

    external_id: str
    kind: str
    occurred_at: datetime
    requester_email: str = ""
    sentiment: int | None = None
    severity: str = ""
    risk_flags: tuple = ()


def parse_signal(payload: dict, *, kinds, flags, now=None) -> RemoteSignal:
    """One inbound JSON object -> RemoteSignal. Raises ValueError on a bad one.
    `kinds` and `flags` are the closed sets health reads."""
    if not isinstance(payload, dict):
        raise ValueError("each signal must be an object")
    external_id = str(payload.get("external_id") or payload.get("id") or "").strip()
    if not external_id:
        raise ValueError("a signal needs an external_id")
    kind = str(payload.get("kind") or "").strip().lower()
    if kind not in kinds:
        raise ValueError(f"kind must be one of: {', '.join(kinds)}")
    email = str(payload.get("customer_email") or payload.get("requester_email") or "")
    email = email.strip().lower()
    if not email or "@" not in email:
        raise ValueError("a signal needs a customer_email to find its account")

    now = now or datetime.now(timezone.utc)
    raw_when = payload.get("occurred_at")
    occurred_at = parse_datetime(raw_when) if raw_when not in (None, "") else now
    if occurred_at is None:
        raise ValueError("occurred_at must be an ISO 8601 date and time")
    if occurred_at > now + MAX_AHEAD or occurred_at < now - MAX_AGE:
        raise ValueError("occurred_at must be within the last 13 months")

    raw_sentiment = payload.get("sentiment")
    if isinstance(raw_sentiment, str):
        raw_sentiment = raw_sentiment.strip().lower()
    if raw_sentiment in (None, ""):
        sentiment = None
    elif isinstance(raw_sentiment, bool) or raw_sentiment not in SENTIMENTS:
        raise ValueError("sentiment must be negative, neutral or positive (or -1, 0, 1)")
    else:
        sentiment = SENTIMENTS[raw_sentiment]

    raw_flags = payload.get("risk_flags") or []
    if not isinstance(raw_flags, list) or any(flag not in flags for flag in raw_flags):
        raise ValueError(f"risk_flags must be a list of: {', '.join(flags)}")
    severity = str(payload.get("severity") or "").strip().lower()
    return RemoteSignal(
        external_id=external_id[:128],
        kind=kind,
        occurred_at=occurred_at,
        requester_email=email[:254],
        sentiment=sentiment,
        severity=severity if severity in PRIORITIES else "",
        risk_flags=tuple(dict.fromkeys(raw_flags)),
    )
