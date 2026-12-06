"""record.summary ("Write the summary", owner 2026-12-06): a colleague asks in
Slack for a summary of a customer (a renewal summary, an account summary) and
Alfred had no step that writes one: it replied "I am on it" and left the work.

This step writes it: the customer one pager's own figures (`one_pager.compute`,
read as the person who runs it), set out as a short message with no model
call, kept on the step, and put into the bundle's waiting Slack reply so the
answer to the colleague is the summary itself. That reply is still its own
step: it is read before it is sent and sent only on a Yes (twice by voice).
Made only by the Slack message proposer (`slack_bundles`). Undo discards the
stored text; a reply already sent is not unsent."""

import re

from django.db import transaction

from core import audit
from services.metrics.models import AgentAction

from .. import one_pager, placeholders
from ..kinds import ASK, Invalid, Kind, Stale

K = AgentAction.Kind
S = AgentAction.Status
LABEL = "Write the summary"
NAME_LIMIT = 60
#: What the message may call it; anything else is a "summary".
NAMED = re.compile(r"\b(summary|brief|overview|update|status|report|recap|snapshot)\b", re.I)
RISKS, TICKETS, DEALS, NEXT = 3, 3, 2, 3
#: A Slack reply's own limit is 3000 (`slack_replies.TEXT_LIMIT`).
TEXT_LIMIT = 2800


def name_of(raw):
    """What the summary is called, in the asker's words when they are plain."""
    name = " ".join(str(raw or "").split())[:NAME_LIMIT].strip(" .:;,!?\"'")
    if not name or "{{" in name or not NAMED.search(name):
        return "summary"
    return name[0].lower() + name[1:]


def validate(payload, row, ctx, evidence):
    name = name_of((payload or {}).get("name"))
    if placeholders.find({"name": name}):
        raise Invalid("a summary's name carries no placeholder")
    return {"name": name}


def target(payload):
    return "summary"


def title_for(payload, record_name):
    return f"Write the {payload.get('name') or 'summary'} for {record_name}"


def question(step, record):
    name = record.name if record is not None else "this customer"
    payload = step.payload if isinstance(step.payload, dict) else {}
    return f"Should I write the {payload.get('name') or 'summary'} for {name}?"


def _days(count, word="day"):
    return f"{count} {word}{'' if count == 1 else 's'}"


def write(page, name):
    """The summary as a plain message, from the one pager's figures only."""
    record = page["record"]["name"]
    lines = [f"{record}: {name}", page.get("summary") or ""]
    if page.get("empty"):
        return "\n".join(line for line in lines if line)
    facts = []
    renewal = page.get("renewal")
    if renewal and renewal.get("days") is not None:
        days = renewal["days"]
        facts.append(
            f"The renewal is {_days(days)} away."
            if days >= 0
            else f"The renewal date passed {_days(-days)} ago."
        )
    seats = page.get("seats") or {}
    if seats.get("active") is not None and seats.get("contracted"):
        facts.append(f"{seats['active']} of {seats['contracted']} seats are in use.")
    last = page.get("last_contact_days")
    facts.append(
        "There is no contact on record."
        if last is None
        else "The last contact was today."
        if last == 0
        else f"The last contact was {_days(last)} ago."
    )
    lines.append(" ".join(facts))
    risks = [str(r.get("text") or "") for r in page.get("risks") or [] if r.get("text")][:RISKS]
    if risks:
        lines += ["", "Risks:", *(f"• {text}" for text in risks)]
    tickets = (page.get("tickets") or [])[:TICKETS]
    if tickets:
        lines += ["", "Open High or Critical tickets:"]
        for ticket in tickets:
            age = ticket.get("days_open")
            aged = f", open {_days(age)}" if age is not None else ""
            number = f"{ticket['number']}: " if ticket.get("number") else ""
            lines.append(f"• {number}{ticket['title']} ({ticket['priority']}{aged})")
    deals = (page.get("deals") or [])[:DEALS]
    if deals:
        lines += ["", "Open deals:", *(f"• {deal['title']} ({deal['stage']})" for deal in deals)]
    points = [str(point) for point in page.get("talking_points") or []][:NEXT]
    if points:
        lines += ["", "Suggested next steps:", *(f"• {point}" for point in points)]
    text = "\n".join(lines).strip()
    return text if len(text) <= TEXT_LIMIT else text[:TEXT_LIMIT].rstrip() + "…"


def stored(action):
    """The stored summary, or None (not run, or discarded by Undo)."""
    result = action.result if isinstance(action.result, dict) else {}
    text = result.get("text")
    return text if action.status == S.APPLIED and isinstance(text, str) and text else None


def preview(action, reader):
    payload = action.payload if isinstance(action.payload, dict) else {}
    record = action.record
    text = stored(action)
    own = (action.result or {}).get("ran_by") == reader.pk if text is not None else False
    return {
        "summary": {
            "name": payload.get("name") or "summary",
            "record": record.name if record is not None else "",
            # SOC2:AUTH-02 the figures were read as its runner: theirs alone
            "text": text if own else None,
            "written": text is not None,
            "in_reply": bool((action.result or {}).get("reply_step"))
            if text is not None
            else False,
        }
    }


def _into_reply(action, text):
    """Put the summary into the bundle's waiting Slack reply, unless a person
    already changed that reply. Returns the reply step's id, or None."""
    if action.bundle_id is None:
        return None
    reply = (
        AgentAction.objects.select_for_update()
        .filter(
            bundle_id=action.bundle_id,
            kind=K.SLACK_REPLY,
            status=S.PROPOSED,
            position__gt=action.position,
            edited_at__isnull=True,
        )
        .order_by("position")
        .first()
    )
    if reply is None or not isinstance(reply.payload, dict):
        return None
    reply.payload = {**reply.payload, "text": text, "summary_step": action.position}
    reply.save(update_fields=["payload"])
    return reply.pk


def apply(action, actor, **_):
    if actor is None:
        raise Stale("a person writes the summary")
    record = action.record
    if record is None:
        raise Stale("the customer is gone")
    payload = action.payload if isinstance(action.payload, dict) else {}
    page = one_pager.compute(actor, record, action.organisation)
    text = write(page, payload.get("name") or "summary")
    with transaction.atomic():
        reply = _into_reply(action, text)
        audit.record(  # SOC2:LOG-01 counts and ids only: never a figure, a ticket or a reason
            "summary.written",
            actor=actor,
            organisation=action.organisation,
            target=action,
            target_repr=f"Action {action.pk}",
            metadata={
                "agent_step": action.pk,
                "bundle": action.bundle_id,
                "tickets": len(page.get("tickets") or []),
                "deals": len(page.get("deals") or []),
                "risks": len(page.get("risks") or []),
                "in_reply": reply is not None,
            },
        )
    return {"written": True}, {"ran_by": actor.pk, "text": text, "reply_step": reply}


def undo(action, actor):
    """Discard the stored text. A reply that already carries it keeps it."""
    action.result = {"ran_by": (action.result or {}).get("ran_by"), "discarded": True}
    action.save(update_fields=["result"])


SUMMARY = Kind(
    key=K.RECORD_SUMMARY,
    label=LABEL,
    example="Write the renewal summary for Twilio",
    max_level=ASK,
    agents=(AgentAction.Agent.CS, AgentAction.Agent.SALES),
    validate=validate,
    target=target,
    current=lambda action: None,
    preview=preview,
    apply=apply,
    undo=undo,
    per_reader=True,
    texts=lambda payload: [payload.get("name")],
    # Never on the nightly pass or a thread's read: only the Slack proposer makes it.
    message_only=True,
)
