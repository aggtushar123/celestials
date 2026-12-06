"""record.diagnose ("Diagnose", guided agent spec §2.1): read what is known
about the bundle's record as its runner may read it and say what is wrong,
with findings that point at their sources. It changes nothing in the book
but one note: the diagnosis filed on the record in the runner's name, which
undo deletes while it is unchanged. A diagnosis resting on the runner's
private mail files only its findings from shareable sources, without the
summary, and no note when none is left. Never irreversible. Offered only by
the message proposers (a thread's read, a Slack message), never the nightly
pass."""

import logging
import uuid

from django.db import transaction

from core import audit
from services.copilot.anthropic_client import (
    BudgetExceeded,
    CopilotNotConfigured,
    CopilotRequestFailed,
)
from services.customers.models import Customer, Note, Ticket
from services.customers.personal import visible_notes
from services.customers.scoping import can_open
from services.metrics.models import AgentAction
from services.work.clock import today_for

from .. import diagnose_related, diagnosis, guided
from ..kinds import ASK, RECORD_AGENTS, ChangedSince, Invalid, Kind, Stale, StepFailed

logger = logging.getLogger(__name__)
S = AgentAction.Status
NOTHING_TO_UNDO = "This diagnosis filed no note, so there is nothing to undo."
NOTE_EDITED = "This note has been edited since."
CANT_OPEN = "You can no longer open this record."
NO_CREDITS = "The workspace has no AI credits left."
COULDNT = "Couldn't diagnose this just now. Retry it."
READS = ["health", "tickets", "calls", "emails", "slack", "contacts"]
TICKET_LED_READS = [*READS, "notes", "knowledge"]
#: What a note may cite when the diagnosis read the runner's private mail:
#: never a contact (its last reply may come from that mail).
SHAREABLE = ("ticket", "call", "health", "email", "slack")


def new_key():
    return uuid.uuid4().hex[:16]


def validate(payload, row, ctx, evidence):
    # Only a message bundle's read offers it: its thread, or a Slack message.
    if ctx.thread_ref is None and ctx.slack_message is None:
        raise Invalid("only a message bundle diagnoses")
    if row["kind"] not in ("customer", "account"):
        raise Invalid("a record is diagnosed")
    # One per message: never a twin of another bundle's step (the trio stays whole).
    clean = {"key": new_key()}
    named = _named_id(payload, row)
    if named is not None:
        clean["named_ticket_id"] = named
    elif isinstance(payload, dict) and payload.get("message_led") is True:
        # Led by the bundle's own message (the first check: a thread's or a Slack one).
        clean["message_led"] = True
    return clean


def _named_id(payload, row):
    """GD-9: the named ticket's id when it is a ticket on the step's own record."""
    pk = payload.get("named_ticket_id") if isinstance(payload, dict) else None
    if not isinstance(pk, int) or isinstance(pk, bool):
        return None
    _, _, ref = str(row["ref"]).partition(":")
    if not ref.isdigit():
        return None
    on = {"customer_id": int(ref)} if row["kind"] == "customer" else {"account_id": int(ref)}
    # SOC2:AUTH-02 only a ticket on the step's own record
    return pk if Ticket.objects.filter(pk=pk, **on).exists() else None


def target(payload):
    return f"diagnose:{payload['key']}"


def _shown(action, reader, result):
    """The findings `reader` may see: their own run's, or those whose source
    they may open themselves (the twice filter, again per reader)."""
    record = action.record
    own = result.get("ran_by") == reader.pk
    out = []
    for finding in result.get("findings") or []:
        source = finding.get("source") or {}
        kind, ref = source.get("kind"), source.get("ref")
        # SOC2:AUTH-02 a finding is shown only to a reader who may open its source
        if not own and not diagnosis.may_open(reader, record, kind, ref):
            continue
        out.append(
            {
                "text": finding.get("text", ""),
                "source": {
                    "kind": kind,
                    "label": source.get("label", ""),
                    "url": source.get("url"),
                },
            }
        )
    return out


def _note_of(action):
    note = (action.result or {}).get("filed_note") if isinstance(action.result, dict) else None
    return note if isinstance(note, dict) else None


def _note_shown(action, reader):
    """The filed note's id and title, for a reader who may read the note."""
    note = _note_of(action)
    if note is None or action.status != S.APPLIED:
        return None
    # SOC2:AUTH-02 a note is its author's and their chain's (visible_notes)
    if not visible_notes(reader, Note.objects.filter(pk=note.get("id"))).exists():
        return None
    return {"id": note["id"], "title": note.get("title", "")}


def _may(action, reader, own):
    record = action.record

    def ok(kind, ref):
        # SOC2:AUTH-02 a related item is shown only to a reader who may open its source
        return own or (ref is not None and diagnosis.may_open(reader, record, kind, ref))

    return ok


def _related_shown(action, reader, result):
    related = result.get("related")
    if not isinstance(related, dict):
        return None
    ok = _may(action, reader, result.get("ran_by") == reader.pk)
    return {
        name: [
            {key: value for key, value in item.items() if key != "private"}
            for item in rows or []
            if ok(item.get("kind"), item.get("id"))
        ]
        for name, rows in related.items()
    }


def _facts_shown(action, reader, result):
    facts = result.get("facts")
    if not isinstance(facts, dict):
        return None
    own = result.get("ran_by") == reader.pk
    ok = _may(action, reader, own)
    jira = dict(facts.get("jira") or {})
    covered = jira.get("covered_by")
    if isinstance(covered, dict):
        hidden = covered.get("id") is not None and not ok("ticket", covered["id"])
        jira["covered_by"] = (
            None if hidden else {"key": covered.get("key"), "url": covered.get("url")}
        )
    if result.get("private") and not own:
        # SOC2:AUTH-02 model text written from the runner's private reads is theirs alone
        jira["reason"] = ""
    email = facts.get("unanswered_email")
    return {
        "jira": jira,
        "engineering": facts.get("engineering"),
        "unanswered_email": email
        if isinstance(email, dict) and ok("email", email.get("id"))
        else None,
        "health": facts.get("health"),
    }


def preview(action, reader):
    record = action.record
    name = record.name if record is not None else ""
    result = action.result if isinstance(action.result, dict) else {}
    if action.status in (S.APPLIED, S.UNDONE) and result.get("summary"):
        own = result.get("ran_by") == reader.pk
        hidden = bool(result.get("private")) and not own
        return {
            "diagnose": {
                "record": name,
                "reads": TICKET_LED_READS if guided.ticket_led(action) else READS,
                "counts": result.get("counts") or {},
                # SOC2:AUTH-02 a summary written from the runner's private mail is theirs alone
                "summary": "" if hidden else result["summary"],
                "summary_hidden": hidden,
                "findings": _shown(action, reader, result),
                "note": _note_shown(action, reader),
                "context": guided.health_line(record) if guided.ticket_led(action) else None,
                "related": _related_shown(action, reader, result),
                "facts": _facts_shown(action, reader, result),
            }
        }
    return {
        "diagnose": {
            "record": name,
            "reads": TICKET_LED_READS if guided.ticket_led(action) else READS,
            "counts": diagnosis.counts(record, reader) if record is not None else {},
            "summary": None,
            "summary_hidden": False,
            "findings": [],
            "note": None,
            "context": guided.health_line(record) if guided.ticket_led(action) else None,
            "related": None,
            "facts": None,
        }
    }


def _named(action, actor, record):
    """GD-9: (the named ticket read again as the runner, the message's text)."""
    from services.work.models import SlackSuggestion

    by_message = guided.message_led(action)
    if not guided.ticket_led(action) and not by_message:
        return None, ""
    named = None
    if not by_message:
        named = diagnose_related.ticket_for(record, actor, action.payload["named_ticket_id"])
        if named is None:
            return None, ""
    bundle = action.bundle
    text = ""
    asked = bundle is not None and bundle.source == bundle.Source.TASK
    if bundle is not None and by_message and (bundle.thread_id or asked):
        # A thread's bundle: what every reader of the bundle is already shown about it.
        # A task's (TA-2): the task's own title and description, its asker's alone.
        text = " ".join(part for part in (bundle.title, bundle.reason) if part)
    if bundle is not None and bundle.slack_suggestion_id:
        # SOC2:AUTH-02 the runner's own copy of the message, never another person's
        text = (
            SlackSuggestion.objects.filter(pk=bundle.slack_suggestion_id, owner=actor)
            .values_list("text", flat=True)
            .first()
            or ""
        )
    return named, text


def _facts(action, actor, record, found, made):
    """GD-15: what D2's planner is built from, checked here, not by the model."""
    email = found.unanswered
    return {
        "jira": diagnose_related.jira_decision(made.jira, found.jira_refs, action.bundle, actor),
        "engineering": diagnose_related.engineering(record),
        "unanswered_email": None
        if email is None
        else {
            "id": email.pk,
            "from_name": email.sender_name or email.from_address,
            "address": email.from_address,
            "subject": email.subject,
            "sent_at": email.sent_at.isoformat(),
        },
        "health": diagnose_related.health_fact(record, today_for(action.organisation)),
    }


def _counts(related):
    if not related:
        return None
    return {name: len(rows) for name, rows in related.items()}


def apply(action, actor, **_):
    if actor is None:
        raise Stale("a person runs a diagnosis")
    record = action.record
    if record is None:
        raise Stale("the record is gone")
    # SOC2:AUTH-02 everything is read as the runner, on a record they may open
    if not can_open(actor, record):
        raise StepFailed(CANT_OPEN)
    named, text = _named(action, actor, record)
    try:
        # The ticket-led search makes a model call of its own (GD-12).
        found = diagnosis.gather(record, actor, action.bundle, named=named, text=text)
        # A2A spec A-3: Alfred asks the news scout, another agent, about the company.
        diagnosis.add_news(found, record, actor)
        made = diagnosis.diagnose(action.organisation, actor, action.agent, found)
    except BudgetExceeded:
        raise StepFailed(NO_CREDITS) from None
    except (CopilotNotConfigured, CopilotRequestFailed, ValueError) as exc:
        logger.info("diagnose %s: no answer: %s", action.pk, type(exc).__name__)
        raise StepFailed(COULDNT) from None
    summary, findings = made.summary, made.findings
    related = diagnosis.related_groups(found, made.related) if found.ticket_led else None
    facts = _facts(action, actor, record, found, made) if found.ticket_led else None
    rows = [
        {
            "text": text,
            "source": {
                "kind": source.kind,
                "ref": source.ref,
                "label": source.label,
                "url": source.url,
            },
        }
        for text, source in findings
    ]
    with transaction.atomic():
        note = _file_note(action, actor, record, summary, findings, found.private)
        audit.record(  # SOC2:LOG-01 counts and ids only: never the summary or a finding's text
            "agent_diagnose.ran",
            actor=actor,
            organisation=action.organisation,
            target=action,
            target_repr=f"Action {action.pk}",
            metadata={
                "agent_step": action.pk,
                "bundle": action.bundle_id,
                "findings": len(rows),
                "counts": found.counts,
                "private": found.private,
                "note": note.pk if note is not None else None,
                "named_ticket": named.pk if named is not None else None,
                "pool": found.counts.get("pool"),
                "evidence": found.counts.get("evidence"),
                "searches": found.counts.get("searches"),
                "knowledge": found.counts.get("knowledge"),
                "news": found.counts.get("news"),
                "related": _counts(related),
                "jira_needed": facts["jira"]["needed"] if facts else None,
                "engineer": (facts["engineering"] or {}).get("id") if facts else None,
                "unanswered": found.unanswered.pk if found.unanswered is not None else None,
            },
        )
    filed = None if note is None else {"id": note.pk, "title": note.title, "body": note.body}
    stored = {
        "ran_by": actor.pk,
        "summary": summary,
        "findings": rows,
        "counts": found.counts,
        "private": found.private,
        "filed_note": filed,
        "related": related,
        "facts": facts,
    }
    if found.ticket_led:
        from .. import diagnose_plan  # it reads the registry, which imports this module

        # GD-18: the next steps, proposed from what was found (D2); in this step's transaction
        diagnose_plan.plan(action, actor, record, stored)
    return {"diagnosed": True, "note_id": filed["id"] if filed else None}, stored


def note_text(record, summary, findings, private):
    """(title, body) of the diagnosis note, or None when nothing may go in it.
    Findings are the finding's text and its source's label, never a link."""
    if private:
        # SOC2:AUTH-02 nothing derived from the runner's private mail: no summary,
        # only findings citing sources others may read
        summary = ""
        findings = [
            (text, source)
            for text, source in findings
            if source.kind in SHAREABLE and not source.private
        ]
    if not findings:
        return None
    lines = [summary, ""] if summary else []
    lines.append("Findings:")
    lines += [f"- {text} ({source.label})" for text, source in findings]
    return f"Diagnosis: {record.name}"[:255], "\n".join(lines)


def _file_note(action, actor, record, summary, findings, private):
    text = note_text(record, summary, findings, private)
    if text is None:
        return None
    parent = {"customer": record} if isinstance(record, Customer) else {"account": record}
    return Note.objects.create(
        **parent,
        title=text[0],
        body=text[1],
        author=actor,
        author_name=actor.name[:150],
        logged_at=today_for(action.organisation),
    )


def _current(action):
    note = _note_of(action)
    if note is None:
        return None
    return Note.objects.filter(pk=note.get("id")).values("title", "body").first()


def _unchanged(action, current):
    note = _note_of(action) or {}
    return current == {"title": note.get("title"), "body": note.get("body")}


def undo(action, actor):
    filed = _note_of(action)
    if filed is None:
        raise ChangedSince(NOTHING_TO_UNDO)
    note = Note.objects.select_for_update().filter(pk=filed.get("id")).first()
    if note is None:
        return
    if note.title != filed.get("title") or note.body != filed.get("body"):
        raise ChangedSince(NOTE_EDITED)
    note.delete()


DIAGNOSE = Kind(
    key=AgentAction.Kind.RECORD_DIAGNOSE,
    label="Diagnose",
    example="Diagnose why Twilio is unhappy",
    max_level=ASK,
    agents=RECORD_AGENTS,
    validate=validate,
    target=target,
    current=_current,
    unchanged=_unchanged,
    preview=preview,
    apply=apply,
    undo=undo,
    per_reader=True,
    texts=lambda payload: [],
    message_only=True,
    on_threads=True,
    undoable_run=lambda action: _note_of(action) is not None,
)
