"""The two tracks of a message bundle made from a thread (an email, a helpdesk
ticket, a webhook), as a Slack message's has (Slack message choices CH-6,
owner 2026-12-05): "What should I do?" first, then the agent's own steps (the
task track), then a diagnosis led by the message (the diagnose track), whose
next steps are planned from what it finds (`diagnose_plan`). A person may
still choose the steps as proposed, with no diagnosis."""

from django.db.models import F

from services.metrics.models import AgentAction

from . import placeholders, slack_bundles
from .actions.diagnose import new_key
from .policy import NEVER, level
from .registry import REGISTRY, kinds_for

K = AgentAction.Kind
S = AgentAction.Status
SHIFT = 1000


def offered(prefs, agent):
    """Whether this agent may diagnose here at all."""
    return K.RECORD_DIAGNOSE in kinds_for(agent) and level(prefs, agent, K.RECORD_DIAGNOSE) != NEVER


def add(bundle, agent, batch, on, record, *, asked):
    """Place the choice first and the diagnosis last around the steps `bundle`
    holds, every waiting one marked as the task track. `asked`: the agent
    itself judged a diagnosis is needed, so that option leads. Returns the
    two steps made, or [] when the bundle already offered the choice."""
    steps = list(bundle.steps.order_by("position"))
    if any(step.kind == K.MESSAGE_CHOOSE for step in steps):
        return []
    mapping = {step.position: step.position + 1 for step in steps}
    # Past the unique index first, then one place down: the choice takes the first.
    bundle.steps.update(position=F("position") + SHIFT)
    waiting = []
    for step in steps:
        payload = placeholders.renumber(step.payload, mapping)
        if step.status == S.PROPOSED and isinstance(payload, dict):
            payload = {**payload, "track": slack_bundles.TASK}
            waiting.append(step)
        AgentAction.objects.filter(pk=step.pk).update(
            position=mapping[step.position], payload=payload
        )
        step.position, step.payload = mapping[step.position], payload
    spec = REGISTRY[K.RECORD_DIAGNOSE]
    payload = {"key": new_key(), "message_led": True, "track": slack_bundles.DIAGNOSE}
    diagnose = AgentAction(
        organisation=bundle.organisation,
        agent=agent,
        batch=batch,
        kind=K.RECORD_DIAGNOSE,
        target=spec.target(payload),
        title=f"Diagnose what is going on with {record.name}"[:255],
        rationale=bundle.reason,
        evidence=[],
        payload=payload,
        bundle=bundle,
        position=len(steps) + 2,
        **on,
    )
    diagnose.before = spec.current(diagnose)
    diagnose.save()
    choose = slack_bundles._choose(
        bundle, [*waiting[:1], diagnose], asked, agent, batch, bundle.reason, on
    )
    return [choose, diagnose]
