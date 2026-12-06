"""Telling people about a health drop (live health spec, delivery 2: LH-7).

A new health-drop recommendation is told at once and by name, not counted
into the day's one "recommendations waiting" notice: to the person whose
queue it is in, and to the person it is suggested for (the record's owner)
when that is someone else. In the app always; by Slack DM too when the
workspace's Slack connection may post (`chat:write`) and the person has
linked their Slack account in that Slack workspace.

Only a new recommendation (or one re-routed to someone new) is announced. A
second reason on the same record updates the open one and tells nobody again.

**What leaves for Slack** is what the notification says: the record's name
and the reasons (`services.health.drops`: figures and kinds of thing, never
a subject, a sender or anyone's words), to a person who may open the record.
A failed post is logged by its class and never raised."""

import logging

from django.conf import settings

from core import audit
from services.customers.scoping import can_open

from .standing import working_ids

logger = logging.getLogger(__name__)

QUEUE_LINK = "/work/mine?kind=suggestion"
MESSAGE_CHARS = 500


def message_for(rec):
    reasons = "; ".join(str(fact) for fact in (rec.why or {}).get("facts", []))
    text = f"{rec.record.name} needs attention"
    return (f"{text}: {reasons}" if reasons else text)[:MESSAGE_CHARS]


def _record_link(record):
    from .sources import record_link

    return record_link(record)


def audience(rec, working):
    """[(person, link)]: the recipient (to their queue), then the suggested
    person when someone else (to the record: the item is not in their
    queue). Each active for work and able to open the record."""
    people = [(rec.recipient, QUEUE_LINK)]
    if rec.suggested_assignee_id and rec.suggested_assignee_id != rec.recipient_id:
        people.append((rec.suggested_assignee, _record_link(rec.record)))
    # SOC2:AUTH-02 a record is named only to someone who may open it
    return [
        (person, link)
        for person, link in people
        if person is not None and person.pk in working and can_open(person, rec.record)
    ]


def _slack_connector(organisation_id, cache):
    """The workspace's Slack connection that may post, or None."""
    if organisation_id not in cache:
        from services.connectors.models import Connector

        cache[organisation_id] = next(
            (
                connector
                for connector in Connector.objects.filter(
                    organisation_id=organisation_id,
                    provider="slack",
                    status=Connector.Status.CONNECTED,
                )
                if "chat:write" in ((connector.config or {}).get("scopes") or [])
            ),
            None,
        )
    return cache[organisation_id]


def slack_dm(connector, person, text, *, key):
    """DM `person` as the connection's bot. True when Slack took it."""
    from services.connectors.models import SlackLink
    from services.connectors.providers.slack import SlackProvider

    link = SlackLink.objects.filter(user=person, status=SlackLink.Status.LINKED).first()
    team = str((connector.config or {}).get("team_id") or "")
    if link is None or not team or link.team_id != team:
        return False
    try:
        # A user id as the channel is the bot's own DM with that person.
        SlackProvider().post_message(
            connector.get_credentials(), channel=link.slack_user_id, text=text, key=key
        )
    except Exception as exc:  # noqa: BLE001 - the in-app notice already went
        logger.warning("health drop: the Slack DM failed: %s", type(exc).__name__)
        return False
    return True


def announce(recs, *, actor=None):
    """Tell each new health-drop recommendation's audience. Returns how many
    people were told (in the app). `actor`, who ran the refresh, is skipped."""
    from services.notifications.models import Notification
    from services.notifications.realtime import notify

    told, working, connectors = 0, {}, {}
    for rec in recs:
        org_id = rec.organisation_id
        if org_id not in working:
            working[org_id] = working_ids(org_id)
        text = message_for(rec)
        connector = _slack_connector(org_id, connectors)
        in_app = slack = 0
        for person, link in audience(rec, working[org_id]):
            if actor is not None and person.pk == actor.pk:
                continue
            notify(
                recipient=person,
                actor=None,
                kind=Notification.Kind.RECOMMENDATIONS_WAITING,
                message=text,
                link=link,
                push_on_commit=True,
                # Yes and No on the push itself, for the person whose queue it is in.
                mobile={"ref": f"suggestion:{rec.pk}"} if person.pk == rec.recipient_id else None,
            )
            in_app += 1
            if connector is not None and slack_dm(
                connector,
                person,
                f"{text}\n{settings.FRONTEND_URL.rstrip('/')}{link}",
                key=f"health_drop:{rec.pk}:{person.pk}",
            ):
                slack += 1
        told += in_app
        if in_app:
            # SOC2:AUDIT-01 ids and counts only: never the record's name or a reason
            audit.record(
                "work.health_drop_alert",
                organisation=rec.organisation,
                target=rec,
                metadata={"told": in_app, "slack": slack},
            )
    return told
