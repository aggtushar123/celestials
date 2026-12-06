"""Ask Alfred on a task (owner, 2026-12-06): a person asks Alfred to work on
one of the tasks on their list. It makes a bundle that is theirs alone, as a
Slack message's is: one diagnosis led by the task (its title and description
are the issue), whose next steps are planned from what it finds
(`diagnose_plan`) and asked one at a time. Nothing runs here: the diagnosis
waits for their Yes. A to-do (a task with no record) has nothing to diagnose."""

import uuid

from django.db import transaction

from core import audit
from services.customers.models import Task
from services.customers.scoping import can_open
from services.customers.task_access import record_of
from services.metrics.models import AgentAction

from . import slack_bundles, thread_tracks
from .actions.diagnose import new_key
from .models import AgentBundle
from .policy import policy_for, profiles_for
from .registry import REGISTRY

K = AgentAction.Kind
NO_RECORD = "Attach a customer or an account to this task first: Alfred diagnoses a record."
DONE = "This task is done."
CANT_OPEN = "You can't open this task's record."
OFF = "Alfred's diagnosis is switched off for this workspace."
REASON_LIMIT = 600


class Refused(Exception):
    """Why Alfred can't take the task: a sentence the person reads."""


def waiting(task, person):
    """The person's own waiting bundle for `task`, or None."""
    return (
        AgentBundle.objects.filter(task=task, routed_user=person, status=AgentBundle.Status.WAITING)
        .order_by("-pk")
        .first()
    )


def ask(task, person):
    """(the bundle, whether it was made now) for `task`, asked by `person`
    who reads it. One waiting bundle per task and person. Raises Refused."""
    record = record_of(task)
    if record is None:
        raise Refused(NO_RECORD)
    if task.status == Task.Status.COMPLETED:
        raise Refused(DONE)
    # SOC2:AUTH-02 a bundle only on a record its asker may open
    if not person.is_active or not can_open(person, record):
        raise Refused(CANT_OPEN)
    organisation = person.organisation
    agent = slack_bundles.agent_for(person)
    on = (
        organisation.ai_agent_enabled
        and profiles_for(organisation)[agent].enabled
        and thread_tracks.offered(policy_for(organisation), agent)
    )
    if not on:
        raise Refused(OFF)
    with transaction.atomic():
        # One at a time per task: two presses make one bundle.
        Task.objects.select_for_update(no_key=True, of=("self",)).filter(pk=task.pk).first()
        found = waiting(task, person)
        if found is not None:
            return found, False
        field = "account" if task.account_id is not None else "customer"
        where = {field: record}
        bundle = AgentBundle.objects.create(
            organisation=organisation,
            agent=agent,
            title=f"{record.name}: {task.title}"[:255],
            reason=(task.description or "").strip()[:REASON_LIMIT],
            source=AgentBundle.Source.TASK,
            routed_to=AgentBundle.RoutedTo.PERSON,
            routed_user=person,
            task=task,
            **where,
        )
        spec = REGISTRY[K.RECORD_DIAGNOSE]
        # The step asks about the task itself (TA-6); the item is its asker's alone.
        payload = {"key": new_key(), "message_led": True, "about": task.title[:200]}
        step = AgentAction(
            organisation=organisation,
            agent=agent,
            batch=uuid.uuid4().hex,
            kind=K.RECORD_DIAGNOSE,
            target=spec.target(payload),
            title=f"Look into: {task.title}"[:255],
            rationale=bundle.reason,
            evidence=[],
            payload=payload,
            bundle=bundle,
            position=1,
            **where,
        )
        step.before = spec.current(step)
        step.save()
        audit.record(  # SOC2:LOG-01 counts only: never the task's title or text
            "agent_bundle.made",
            actor=person,
            organisation=organisation,
            target=bundle,
            target_repr=str(bundle),
            metadata={
                "by_run": False,
                "source": AgentBundle.Source.TASK,
                "added": 1,
                "dropped": 0,
                "kinds": [step.kind],
            },
        )
    return bundle, True
