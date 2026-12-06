"""report.portfolio ("Create the portfolio deck", portfolio review deck spec
§4): the Portfolio Health & Renewals Brief for a customer portfolio review,
read as the meeting's organiser (the bundle's only reader and runner) and
stored on the step; the .pptx is drawn from that snapshot on download.
Workspace-level, made only by the meeting check (`meeting_prep`). Not
irreversible: Undo discards the stored brief."""

from django.db import transaction

from core import audit
from services.metrics.models import AgentAction

from .. import meeting_prep, portfolio_review
from ..kinds import ASK, Invalid, Kind, Stale

S = AgentAction.Status
DECK_URL = "/api/v1/agents/bundles/{bundle}/steps/{step}/deck/"


def validate(payload, row, ctx, evidence):
    # Only the meeting check makes it (`meeting_prep.make_bundle`), never a model.
    raise Invalid("only the meeting check creates a portfolio deck")


def target(payload):
    return meeting_prep.target_for(portfolio_review.PREP, payload["meeting_key"])


def _meeting(action):
    payload = action.payload if isinstance(action.payload, dict) else {}
    return {"title": str(payload.get("title") or ""), "starts_at": payload.get("starts_at")}


def stored(action):
    """The stored brief, or None (not run, or discarded by Undo)."""
    result = action.result if isinstance(action.result, dict) else {}
    report = result.get("report")
    return report if action.status == S.APPLIED and isinstance(report, dict) else None


def preview(action, reader):
    report = stored(action)
    if report is not None:
        own = (action.result or {}).get("ran_by") == reader.pk
        totals = report.get("totals") or {}
        return {
            "portfolio_deck": {
                "meeting": _meeting(action),
                "back": report.get("back"),
                "ahead": report.get("ahead"),
                "counts": {
                    "accounts": totals.get("accounts", 0),
                    "renewals": totals.get("renewals_count", 0),
                    "outcomes": totals.get("won_count", 0) + totals.get("lost_count", 0),
                },
                # SOC2:AUTH-02 the brief was read as its runner: theirs alone
                "report": report if own else None,
                "download_url": DECK_URL.format(bundle=action.bundle_id, step=action.pk)
                if own
                else None,
            }
        }
    found = portfolio_review.windows(action.organisation)
    return {
        "portfolio_deck": {
            "meeting": _meeting(action),
            "back": {"from": found["back"][0].isoformat(), "to": found["back"][1].isoformat()},
            "ahead": {"from": found["ahead"][0].isoformat(), "to": found["ahead"][1].isoformat()},
            "counts": portfolio_review.counts(reader, action.organisation),
            "report": None,
            "download_url": None,
        }
    }


def apply(action, actor, **_):
    if actor is None:
        raise Stale("a person creates the deck")
    report = portfolio_review.compute(actor, action.organisation)
    totals = report["totals"]
    with transaction.atomic():
        audit.record(  # SOC2:LOG-01 counts and ids only: never a company, a figure or a reason
            "portfolio_deck.prepared",
            actor=actor,
            organisation=action.organisation,
            target=action,
            target_repr=f"Action {action.pk}",
            metadata={
                "agent_step": action.pk,
                "bundle": action.bundle_id,
                "accounts": totals["accounts"],
                "health_changes": totals["declined"] + totals["improved"],
                "renewals": totals["renewals_count"],
                "outcomes": totals["won_count"] + totals["lost_count"],
                "attention": totals["attention_count"],
            },
        )
    return {"prepared": True}, {"ran_by": actor.pk, "report": report}


def undo(action, actor):
    """Discard the stored brief (the download is 404 afterwards)."""
    action.result = {"ran_by": (action.result or {}).get("ran_by"), "discarded": True}
    action.save(update_fields=["result"])


DECK = Kind(
    key=AgentAction.Kind.REPORT_PORTFOLIO,
    label="Create the portfolio deck",
    example="Create the deck for tomorrow's customer portfolio review",
    max_level=ASK,
    agents=(AgentAction.Agent.CS,),
    validate=validate,
    target=target,
    current=lambda action: None,
    preview=preview,
    apply=apply,
    undo=undo,
    workspace_level=True,
    per_reader=True,
    texts=lambda payload: [],
    # Never on the nightly pass or a message's read: the meeting check makes it.
    message_only=True,
)
