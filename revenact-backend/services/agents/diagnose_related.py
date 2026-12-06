"""Guided diagnose demo D1 (spec docs/superpowers/specs/2026-10-18-guided-diagnose-demo-design.md,
GD-1, GD-2, GD-15; contract docs/superpowers/plans/2026-10-18-guided-diagnose-d1-api.md).

A Slack message that names a ticket by its key is titled from that ticket,
and its diagnosis states facts the server checks itself, never on the
model's say-so: the named ticket, the newest received email nobody answered,
who handles Engineering, whether a Jira issue is needed, and the health and
renewal risk. Everything is read as one reader; nothing here writes."""

import re
from datetime import timedelta

from django.db.models import Q

KEY = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d{1,7})\b")
#: A message asks for a diagnosis (owner, 2026-10-19: these three phrasings).
ASKS = re.compile(r"\bdiagnos|\blook(?:ing)? into\b|\bhealth[ -]?check", re.IGNORECASE)
TITLE_LIMIT = 120


def keys_in(text):
    """The ticket keys a message names, in order, each once."""
    return list(dict.fromkeys(KEY.findall(str(text or ""))))


def asks_to_diagnose(text):
    return bool(ASKS.search(str(text or "")))


def short_issue(title, room):
    """`title` with its whitespace folded, cut at a word to fit `room` characters."""
    text = " ".join(str(title or "").split())
    if len(text) <= room:
        return text
    cut = text[: room - 1].rsplit(" ", 1)[0] or text[: room - 1]
    return cut.rstrip(" ,;:.-") + "…"


def ticket_title(record, ticket):
    """GD-2: "<record>: <ticket title> (<KEY>)", at most TITLE_LIMIT characters."""
    head, tail = f"{record.name}: ", f" ({ticket.ticket_number})"
    room = max(TITLE_LIMIT - len(head) - len(tail), 1)
    return f"{head}{short_issue(ticket.title, room)}{tail}"


EMAIL_DAYS = 30
RENEWS_SOON_DAYS = 90
REASON_LIMIT = 200
NEEDED = "No open Jira issue covers this yet."
COVERED = "An open Jira issue already covers this."


def _on(record):
    from services.customers.models import Customer

    return {"customer": record} if isinstance(record, Customer) else {"account": record}


def _visible_tickets(record, reader):
    from services.customers.models import Ticket
    from services.customers.personal import visible_tickets

    # SOC2:AUTH-02 only tickets on the record the reader may read (department-wise)
    return visible_tickets(reader, Ticket.objects.filter(**_on(record)))


def named_ticket(record, reader, text):
    """GD-1 (a): the first key in `text` that is a ticket on `record` the reader may read."""
    if record is None:
        return None
    for key in keys_in(text):
        found = (
            _visible_tickets(record, reader)
            .filter(Q(ticket_number__iexact=key) | Q(external_id__iexact=key))
            .order_by("pk")
            .first()
        )
        if found is not None:
            return found
    return None


def ticket_for(record, reader, pk):
    """The ticket `pk` on `record`, read again as `reader` (GD-9), or None."""
    if record is None or not isinstance(pk, int) or isinstance(pk, bool):
        return None
    return _visible_tickets(record, reader).select_related("connector").filter(pk=pk).first()


def unanswered_email(record, reader, now):
    """GD-15: the newest received email on `record` the reader may read and
    answer (their own mailbox's, or logged with no mailbox), last 30 days,
    with no later sent email the reader may read in its thread (or, without
    a thread, to its sender). None when there is none."""
    from services.customers.models import Email
    from services.mail.visibility import visible_emails_q

    # SOC2:AUTH-02 only mail the reader may read: never another person's private mail
    readable = Email.objects.filter(visible_emails_q(reader)).filter(**_on(record))
    newest = (
        readable.filter(
            direction=Email.Direction.RECEIVED, sent_at__gte=now - timedelta(days=EMAIL_DAYS)
        )
        .exclude(from_address="")
        .filter(Q(mailbox_owner__isnull=True) | Q(mailbox_owner=reader))
        .order_by("-sent_at", "-id")
        .first()
    )
    if newest is None:
        return None
    later = readable.filter(direction=Email.Direction.SENT, sent_at__gt=newest.sent_at)
    if newest.thread_id:
        later = later.filter(thread_id=newest.thread_id)
    else:
        later = later.filter(to_addresses__contains=[newest.from_address.lower()])
    return None if later.exists() else newest


def engineering(record):
    """GD-15: who handles Engineering for `record` (`handler_for`), or None."""
    from services.accounts.models import User
    from services.knowledge.ownership import handler_for

    user, via = handler_for(record, User.Function.ENGINEERING)
    return None if user is None else {"id": user.pk, "name": user.name, "via": via}


def _message_issue(bundle, reader):
    if bundle is None or not bundle.slack_suggestion_id:
        return None
    from services.work.models import SlackSuggestion

    # SOC2:AUTH-02 the reader's own copy of the message
    return (
        SlackSuggestion.objects.filter(pk=bundle.slack_suggestion_id, owner=reader)
        .exclude(jira_key="")
        .values("jira_key", "jira_url")
        .first()
    )


def jira_decision(raw, jira_refs, bundle, reader):
    """GD-15: is a Jira issue needed? "Not needed" stands only for the
    message's own issue, or a cited open Jira ticket the diagnosis gathered
    (`jira_refs`: ticket id -> {"id", "key", "url"})."""
    from .diagnosis import _ref

    made = _message_issue(bundle, reader)
    if made is not None:
        covered = {"id": None, "key": made["jira_key"], "url": made["jira_url"] or None}
        return {"needed": False, "covered_by": covered, "reason": COVERED}
    raw = raw if isinstance(raw, dict) else {}
    reason = " ".join(str(raw.get("reason") or "").split())[:REASON_LIMIT]
    ref = _ref(raw.get("covered_by"))
    if raw.get("needed") is False and ref in jira_refs:
        return {"needed": False, "covered_by": dict(jira_refs[ref]), "reason": reason or COVERED}
    said = reason if raw.get("needed") is True and reason else NEEDED
    return {"needed": True, "covered_by": None, "reason": said}


def health_fact(record, today):
    """GD-15: the health line and whether the record renews within 90 days."""
    from . import guided

    renews = getattr(record, "renewal_date", None)
    return {
        "line": guided.health_line(record),
        "renewal_date": renews.isoformat() if renews else None,
        "renews_soon": bool(renews and today <= renews <= today + timedelta(days=RENEWS_SOON_DAYS)),
    }
