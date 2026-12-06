"""Owner, 2026-12-05: a reassign changed only the assignee, so a to-do handed
over past its date sat in the new owner's Overdue list. From this release a
reassign also re-dates it (`agents.actions.tasks.REASSIGN_DAYS`); this moves
the ones already reassigned: still open, not a plan's, still with the person
the step gave them to, overdue when they were handed over and still on that
date. Each gets 2 working days from the workspace's today and a "due date
changed" event. Nothing else is touched; there is no way back."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import migrations

DAYS = 2
WEEK = (0, 1, 2, 3, 4)


def _clock(prefs, now):
    """The workspace's today and working days (work.clock, as stored)."""
    try:
        zone = ZoneInfo(prefs.timezone) if prefs is not None else UTC
    except (ZoneInfoNotFoundError, ValueError):
        zone = UTC
    days = prefs.working_days if prefs is not None else None
    days = tuple(d for d in days if d in range(7)) if isinstance(days, list) else ()
    return now.astimezone(zone).date(), days or WEEK


def _on(day, days):
    count = DAYS
    while count > 0:
        day += timedelta(days=1)
        if day.weekday() in days:
            count -= 1
    return day


def redate(AgentAction, Task, TaskEvent, WorkSettings, now=None):
    """Move them; how many moved."""
    now = now or datetime.now(UTC)
    clocks, seen, moved = {}, set(), 0
    actions = AgentAction.objects.filter(
        kind="task.reassign", status="applied", applied_at__isnull=False
    ).order_by("-applied_at", "-id")
    for action in actions.iterator():
        payload = action.payload if isinstance(action.payload, dict) else {}
        task_id = payload.get("task_id")
        if not isinstance(task_id, int) or isinstance(task_id, bool) or task_id in seen:
            continue
        # Only the latest hand-over of a to-do speaks for it.
        seen.add(task_id)
        task = Task.objects.filter(
            pk=task_id,
            customer_id=action.customer_id,
            account_id=action.account_id,
            plan_id__isnull=True,
            assignee_id=payload.get("assignee_id"),
        ).first()
        if task is None or task.status == "completed" or task.due_date is None:
            continue
        org = action.organisation_id
        if org not in clocks:
            clocks[org] = _clock(WorkSettings.objects.filter(organisation_id=org).first(), now)
        today, days = clocks[org]
        handed = action.applied_at.date()
        if task.due_date >= today or task.due_date >= handed:
            continue
        # Someone who re-dated it since has had their say.
        if TaskEvent.objects.filter(
            task_id=task.pk, kind="due_changed", created_at__gt=action.applied_at
        ).exists():
            continue
        was, due = task.due_date, _on(today, days)
        Task.objects.filter(pk=task.pk).update(due_date=due)
        TaskEvent.objects.create(
            task_id=task.pk,
            actor=None,
            kind="due_changed",
            data={"from": was.isoformat(), "to": due.isoformat()},
        )
        moved += 1
    return moved


def forwards(apps, schema_editor):
    redate(
        apps.get_model("metrics", "AgentAction"),
        apps.get_model("customers", "Task"),
        apps.get_model("customers", "TaskEvent"),
        apps.get_model("work", "WorkSettings"),
    )


class Migration(migrations.Migration):
    dependencies = [
        ("metrics", "0024_agentaction_report_onepager"),
        ("customers", "0069_ai_risk"),
        ("work", "0011_health_drop_live"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
