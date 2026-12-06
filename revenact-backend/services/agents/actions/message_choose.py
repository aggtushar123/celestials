"""message.choose ("What should I do?", Slack message choices, 2026-10-19,
docs/superpowers/specs/2026-10-19-slack-message-choices-design.md): the first
step of every Slack message bundle. Its options are the tracks the proposer
placed after it (CH-2): "task", the model's steps, and "diagnose", the
diagnosis. Running it with a choice keeps that track and skips every step of
the other; it runs nothing outside Alfred. Chat happens in the Ask pane and
records nothing here. Made only by the Slack proposer (`slack_bundles.place`)."""

from django.utils import timezone

from core import audit
from services.metrics.models import AgentAction

from ..kinds import ASK, FieldErrors, Invalid, Kind, StepFailed

S = AgentAction.Status
TITLE = "What should I do?"
NOT_CHOSEN = "Not chosen."
CHOOSE = "Choose one of the options."
DIAGNOSE_LABEL = "Diagnose first"
#: The task option's words, by the track's first step (CH-1).
TASK_LABELS = {
    AgentAction.Kind.JIRA_CREATE: "Create the Jira issue",
    AgentAction.Kind.SLACK_REPLY: "Reply in Slack",
    AgentAction.Kind.TASK_CREATE: "Add the to-do",
    AgentAction.Kind.PLAN_START: "Start the plan",
    AgentAction.Kind.SEGMENT_PIN: "Pin to the segment",
    AgentAction.Kind.SCENARIO_RUN: "Run the scenario",
    AgentAction.Kind.SURVEY_RECORD: "Send the survey",
    AgentAction.Kind.DRAFT_REPLY: "Draft the reply",
    AgentAction.Kind.MAIL_SEND_REPLY: "Reply by email",
    AgentAction.Kind.NOTE_CREATE: "File the note",
}
TASK_LABEL = "Do what was asked"


def task_label(kind):
    return TASK_LABELS.get(kind, TASK_LABEL)


def validate(payload, row, ctx, evidence):
    # Only the Slack proposer offers the choice, never a model.
    raise Invalid("only the Slack proposer offers the choice")


def target(payload):
    return f"choose:{payload['key']}"


def _payload(action):
    return action.payload if isinstance(action.payload, dict) else {}


def offered(action):
    """The option keys this step offers ("task", "diagnose")."""
    return [o["key"] for o in _payload(action).get("options") or [] if isinstance(o, dict)]


def preview(action):
    payload = _payload(action)
    result = action.result if isinstance(action.result, dict) else {}
    return {
        "choose": {
            "options": [
                {"key": o["key"], "label": o["label"]}
                for o in payload.get("options") or []
                if isinstance(o, dict)
            ],
            "primary": payload.get("primary") or "chat",
            "chosen": result.get("chose"),
        }
    }


def edit(action, fields, runner):
    """`choice` must be one of the options offered (CH-3)."""
    value = fields.get("choice")
    if value not in offered(action):
        raise FieldErrors({"choice": [CHOOSE]})
    return {**_payload(action), "choice": value}


def apply(action, actor, **_):
    """Keep the chosen track; every waiting step of the other is skipped."""
    choice = _payload(action).get("choice")
    if choice not in offered(action):
        raise StepFailed(CHOOSE)
    others = [
        step
        for step in action.bundle.steps.filter(status=S.PROPOSED).exclude(pk=action.pk)
        if isinstance(step.payload, dict) and step.payload.get("track") not in (None, choice)
    ]
    now = timezone.now()
    for step in others:
        step.status = S.SKIPPED
        step.result = {**(step.result or {}), "note": NOT_CHOSEN}
        step.decided_by, step.decided_at = actor, now
        step.save(update_fields=["status", "result", "decided_by", "decided_at"])
    audit.record(  # SOC2:LOG-01 ids and counts only
        "agent_bundle.chosen",
        actor=actor,
        organisation=action.organisation,
        target=action.bundle,
        target_repr=str(action.bundle),
        metadata={
            "bundle": action.bundle_id,
            "agent_step": action.pk,
            "choice": choice,
            "skipped": len(others),
        },
    )
    return {"chose": choice}, {"chose": choice, "ran_by": actor.pk if actor else None}


def undo(action, actor):
    """A choice is not undone: the skipped steps stay skipped."""
    raise StepFailed("A choice can't be undone.")


CHOOSE_KIND = Kind(
    key=AgentAction.Kind.MESSAGE_CHOOSE,
    label=TITLE,
    example="Ask what to do about a Slack message",
    max_level=ASK,
    agents=(AgentAction.Agent.CS, AgentAction.Agent.SALES),
    validate=validate,
    target=target,
    current=lambda action: None,
    preview=preview,
    apply=apply,
    undo=undo,
    editable=("choice",),
    edit=edit,
    # Never on the nightly pass or a thread's read: only the Slack proposer makes it.
    message_only=True,
)
