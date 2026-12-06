"""report.onepager ("Prepare the one pager", meeting one pager spec, 2026-10-19):
the customer one pager for a meeting, read as the bundle's person (the guest
the description asked, else the organiser) and stored on the step; the .pptx
is drawn from that snapshot on download. On the meeting's customer, made only
by the meeting check (`meeting_prep`). Not irreversible: Undo discards it."""

from django.db import transaction

from core import audit
from services.metrics.models import AgentAction

from .. import meeting_prep, one_pager
from ..kinds import ASK, Invalid, Kind, Stale

S = AgentAction.Status
PAGE_URL = "/api/v1/agents/bundles/{bundle}/steps/{step}/one-pager/"


def validate(payload, row, ctx, evidence):
    # Only the meeting check makes it (`meeting_prep.make_bundle`), never a model.
    raise Invalid("only the meeting check creates a one pager")


def target(payload):
    return meeting_prep.target_for(one_pager.PREP, payload["meeting_key"])


def _meeting(action):
    payload = action.payload if isinstance(action.payload, dict) else {}
    return {"title": str(payload.get("title") or ""), "starts_at": payload.get("starts_at")}


def stored(action):
    """The stored page, or None (not run, or discarded by Undo)."""
    result = action.result if isinstance(action.result, dict) else {}
    page = result.get("report")
    return page if action.status == S.APPLIED and isinstance(page, dict) else None


def preview(action, reader):
    record = action.record
    name = record.name if record is not None else ""
    page = stored(action)
    if page is not None:
        own = (action.result or {}).get("ran_by") == reader.pk
        return {
            "one_pager": {
                "meeting": _meeting(action),
                "record": name,
                "counts": {
                    "tickets": len(page.get("tickets") or []),
                    "deals": len(page.get("deals") or []),
                },
                # SOC2:AUTH-02 the page was read as its runner: theirs alone
                "report": page if own else None,
                "download_url": PAGE_URL.format(bundle=action.bundle_id, step=action.pk)
                if own
                else None,
            }
        }
    return {
        "one_pager": {
            "meeting": _meeting(action),
            "record": name,
            "counts": one_pager.counts(reader, record)
            if record is not None
            else {"tickets": 0, "deals": 0},
            "report": None,
            "download_url": None,
        }
    }


def apply(action, actor, **_):
    if actor is None:
        raise Stale("a person prepares the one pager")
    record = action.record
    if record is None:
        raise Stale("the customer is gone")
    page = one_pager.compute(actor, record, action.organisation)
    with transaction.atomic():
        audit.record(  # SOC2:LOG-01 counts and ids only: never a figure, a ticket or a reason
            "one_pager.prepared",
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
            },
        )
    return {"prepared": True}, {"ran_by": actor.pk, "report": page}


def undo(action, actor):
    """Discard the stored page (the download is 404 afterwards)."""
    action.result = {"ran_by": (action.result or {}).get("ran_by"), "discarded": True}
    action.save(update_fields=["result"])


ONE_PAGER = Kind(
    key=AgentAction.Kind.REPORT_ONEPAGER,
    label=one_pager.STEP_TITLE,
    example="Prepare the one pager on Twilio for tomorrow's QBR",
    max_level=ASK,
    agents=(AgentAction.Agent.CS, AgentAction.Agent.SALES),
    validate=validate,
    target=target,
    current=lambda action: None,
    preview=preview,
    apply=apply,
    undo=undo,
    per_reader=True,
    texts=lambda payload: [],
    # Never on the nightly pass or a message's read: the meeting check makes it.
    message_only=True,
)
