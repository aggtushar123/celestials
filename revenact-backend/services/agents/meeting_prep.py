"""Meeting prep: a meeting whose title or description names a prep (a "sales
review", a "portfolio review", a "one pager") gets one guided bundle, with the
one step that prepares for it, told at once. It goes to the guest the
description asks ("Faiz, can you make a one pager?"), else to the organiser
(owner, 2026-10-19).

It runs the moment a meeting is saved (`signals.py`, after the commit), so a
meeting that lands from a calendar sync, a booking or a seed is on Work in
the same request; and on the per-minute `deliver_pending` tick, which catches
anything a save missed. Both are idempotent: each meeting (its calendar event
and start) is acted on once, whichever attendees' calendars hold it.

A meeting qualifies while it is still ahead and starts today or tomorrow in
its workspace's timezone: a meeting booked this morning for this afternoon
still gets its prep."""

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from functools import reduce
from operator import or_
from typing import Callable

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from core import audit
from services.metrics.models import AgentAction

#: How far ahead the check reads (the end of tomorrow, in any timezone).
AHEAD = timedelta(hours=48)


@dataclass(frozen=True)
class Prep:
    #: Lower-case phrase the meeting's title holds.
    phrase: str
    kind: str
    agent: str
    #: The step's title; the bundle's is "<step title> for <meeting title>".
    step_title: str
    #: The step's `target` prefix: one open step per meeting.
    target: str
    #: (meeting title, start, zone) -> the bundle's reason.
    reason: Callable
    #: More of the step's payload, beside the meeting's.
    payload: dict | None = None
    #: Other ways of saying the phrase ("one-pager", "1 pager").
    also: tuple = ()
    #: The step is about the meeting's customer: no bundle without one its
    #: preparer may open, and the agent is the preparer's own (CS or Sales).
    on_record: bool = False

    @property
    def phrases(self):
        return (self.phrase, *self.also)


def preps():
    from . import one_pager, portfolio_review, sales_review

    return (sales_review.PREP, portfolio_review.PREP, one_pager.PREP)


def _names(prep, text):
    said = (text or "").lower()
    return any(phrase in said for phrase in prep.phrases)


def prep_for(title, description=""):
    """The prep a meeting's title names, else the one its description names, or None."""
    for text in (title, description):
        found = next((prep for prep in preps() if _names(prep, text)), None)
        if found is not None:
            return found
    return None


def meeting_key(meeting):
    """One meeting, whoever's calendar holds it: its event and its start."""
    event = meeting.ical_uid or meeting.google_event_id
    return hashlib.sha256(f"{event}|{meeting.starts_at.isoformat()}".encode()).hexdigest()


def day_word(starts_at, zone, now=None):
    """ "today", "tomorrow" or "on Mon 19 Oct", in the workspace's timezone."""
    today = (now or timezone.now()).astimezone(zone).date()
    day = starts_at.astimezone(zone).date()
    if day == today:
        return "today"
    if day == today + timedelta(days=1):
        return "tomorrow"
    return f"on {starts_at.astimezone(zone):%a %d %b}"


def target_for(prep, key):
    return f"{prep.target}:{key}"


def organiser_of(meeting, working):
    """The workspace member who organised `meeting`, active for work, or None."""
    from services.accounts.models import User

    email = (meeting.organizer_email or meeting.owner.email or "").strip()
    if not email:
        return None
    # SOC2:AUTH-02 only a member of the meeting's own workspace, active for work
    user = (
        User.objects.filter(organisation_id=meeting.organisation_id, email__iexact=email)
        .order_by("pk")
        .first()
    )
    if user is None or user.pk not in working:
        return None
    return user


def _members(meeting, working):
    """{email (lower): User} for the meeting's organiser and guests who are
    active members of its workspace."""
    from services.accounts.models import User

    emails = {(meeting.organizer_email or meeting.owner.email or "").strip().lower()}
    for guest in meeting.attendees or []:
        if isinstance(guest, dict) and guest.get("email"):
            emails.add(str(guest["email"]).strip().lower())
    emails.discard("")
    # SOC2:AUTH-02 only members of the meeting's own workspace, active for work
    users = User.objects.filter(organisation_id=meeting.organisation_id, email__in=list(emails))
    return {u.email.lower(): u for u in users if u.pk in working}


def _said_at(text, user):
    """Where the description first names `user` (full name, first name, @name
    or email), or None."""
    full = (user.name or "").strip()
    first = full.split()[0] if full else ""
    local = user.email.split("@")[0]
    found = []
    for word in {full, first, user.email, local} - {""}:
        match = re.search(rf"(?<![\w.]){re.escape(word)}(?![\w])", text, re.IGNORECASE)
        if match:
            found.append(match.start())
    return min(found) if found else None


def preparer_of(meeting, working):
    """(who prepares, the organiser) for `meeting`: the first guest its
    description names, else the organiser; (None, None) without an organiser."""
    organiser = organiser_of(meeting, working)
    if organiser is None:
        return None, None
    text = meeting.description or ""
    named = []
    for user in _members(meeting, working).values():
        if user.pk == organiser.pk:
            continue
        at = _said_at(text, user)
        if at is not None:
            named.append((at, user.pk, user))
    if not named:
        return organiser, organiser
    return min(named)[2], organiser


def record_of(meeting, person):
    """The customer (else account) the meeting is about, while `person` may open it."""
    from services.customers.scoping import can_open

    # SOC2:AUTH-02 a one pager only on a record its preparer may open
    for record in (meeting.customer, meeting.account):
        if record is not None and can_open(person, record):
            return record
    return None


def agent_for_prep(prep, person):
    """The agent a prep's step is proposed under: the preparer's own for a step
    on a record (a one pager), else the prep's."""
    if prep.on_record:
        from .slack_bundles import agent_for

        return agent_for(person)
    return prep.agent


def agent_on(organisation, prep, agent=None):
    """Whether the workspace lets the prep's agent propose its step."""
    from .kinds import NEVER
    from .policy import level, policy_for, profiles_for

    agent = agent or prep.agent
    if not organisation.ai_agent_enabled or not profiles_for(organisation)[agent].enabled:
        return False
    return level(policy_for(organisation), agent, prep.kind) != NEVER


def opening(payload, title, said, clock):
    """The question's first sentence: who asked, or the meeting the reader has."""
    asked = str(payload.get("asked_by") or "")
    if asked:
        return f"{asked} asked you to prepare for {title} {said} at {clock}."
    return f"You have {title} {said} at {clock}."


def make_bundle(meeting, organiser, key, zone, prep, *, asked_by=None, record=None, agent=None):
    """The meeting's guided bundle for `organiser` (who prepares): one
    `prep.kind` step, high priority, theirs alone; `asked_by` the organiser
    who asked them, `record` the customer a one pager is about. None when one
    was made meanwhile."""
    from services.customers.models import Account

    from .models import AgentBundle

    organisation = meeting.organisation
    agent = agent or prep.agent
    on = {}
    if record is not None:
        on = {"account" if isinstance(record, Account) else "customer": record}
    title = (meeting.title or "Meeting")[:200]
    reason = prep.reason(title, meeting.starts_at, zone)
    payload = {
        "meeting_key": key,
        "meeting_id": meeting.pk,
        "title": title,
        "starts_at": meeting.starts_at.isoformat(),
        "ends_at": meeting.ends_at.isoformat(),
        **(prep.payload or {}),
    }
    if asked_by is not None:
        payload["asked_by"] = asked_by.name
    if record is not None:
        payload["record"] = {"type": next(iter(on)), "id": record.pk, "name": record.name}
    try:
        with transaction.atomic():
            bundle = AgentBundle.objects.create(
                organisation=organisation,
                agent=agent,
                title=f"{prep.step_title} for {title}"[:255],
                reason=reason,
                source=AgentBundle.Source.MEETING,
                routed_to=AgentBundle.RoutedTo.PERSON,
                routed_user=organiser,
                priority=AgentBundle.Priority.HIGH,
                **on,
            )
            action = AgentAction(
                organisation=organisation,
                agent=agent,
                batch=uuid.uuid4().hex,
                kind=prep.kind,
                target=target_for(prep, key),
                title=prep.step_title,
                rationale=reason,
                evidence=[],
                payload=payload,
                bundle=bundle,
                position=1,
                **on,
            )
            action.before = None
            action.save()
            audit.record(  # SOC2:LOG-01 ids and counts only: never the meeting's title
                "agent_bundle.made",
                actor=None,
                organisation=organisation,
                target=bundle,
                target_repr=str(bundle),
                metadata={
                    "by_run": True,
                    "source": AgentBundle.Source.MEETING,
                    "added": 1,
                    "dropped": 0,
                    "kinds": [prep.kind],
                    "meeting": meeting.pk,
                    "to_guest": asked_by is not None,
                },
            )
    except IntegrityError:
        # The one-open rule: another tick made it first.
        return None
    return bundle


def check_meetings(*, now=None, organisation=None, ids=None):
    """Every qualifying meeting (or only `ids`, or one workspace's) gets its
    organiser's guided bundle, told at once. Returns counts."""
    from services.calendar.models import Meeting
    from services.work.clock import zone_for
    from services.work.standing import working_ids

    from . import guided

    now = now or timezone.now()
    counts = {"made": 0, "skipped": 0, "already": 0}
    named = reduce(
        or_,
        (
            Q(title__icontains=phrase) | Q(description__icontains=phrase)
            for prep in preps()
            for phrase in prep.phrases
        ),
    )
    rows = (
        Meeting.objects.filter(named, all_day=False, starts_at__gt=now, starts_at__lt=now + AHEAD)
        .select_related("organisation", "owner")
        .order_by("starts_at", "id")
    )
    if organisation is not None:
        rows = rows.filter(organisation=organisation)
    if ids is not None:
        rows = rows.filter(pk__in=list(ids))
    zones, working, on, seen, made = {}, {}, {}, set(), []
    for meeting in rows:
        prep = prep_for(meeting.title, meeting.description)
        if prep is None:
            continue
        organisation = meeting.organisation
        org_id = organisation.pk
        if org_id not in zones:
            zones[org_id] = zone_for(organisation)
        zone = zones[org_id]
        today = now.astimezone(zone).date()
        if meeting.starts_at.astimezone(zone).date() > today + timedelta(days=1):
            continue
        key = meeting_key(meeting)
        target = target_for(prep, key)
        if (org_id, target) in seen:
            continue
        seen.add((org_id, target))
        if AgentAction.objects.filter(
            organisation_id=org_id, kind=prep.kind, target=target
        ).exists():
            counts["already"] += 1
            continue
        if org_id not in working:
            working[org_id] = working_ids(organisation)
        preparer, organiser = preparer_of(meeting, working[org_id])
        if preparer is None:
            counts["skipped"] += 1
            continue
        agent = agent_for_prep(prep, preparer)
        if (org_id, prep.kind, agent) not in on:
            on[(org_id, prep.kind, agent)] = agent_on(organisation, prep, agent)
        if not on[(org_id, prep.kind, agent)]:
            counts["skipped"] += 1
            continue
        record = None
        if prep.on_record:
            record = record_of(meeting, preparer)
            if record is None:
                counts["skipped"] += 1
                continue
        bundle = make_bundle(
            meeting,
            preparer,
            key,
            zone,
            prep,
            asked_by=organiser if preparer.pk != organiser.pk else None,
            record=record,
            agent=agent,
        )
        if bundle is None:
            counts["already"] += 1
            continue
        made.append(bundle.pk)
        counts["made"] += 1
    if made:
        guided.tell_priority(made)
    return counts


def prep_bundles(reader, meetings):
    """{meeting id: {bundle_id, kind, status}} for the reader's own prep
    bundles on these meetings (Work's Scheduled card opens them)."""
    from .models import AgentBundle

    keys = {}
    for meeting in meetings:
        prep = prep_for(meeting.title, meeting.description)
        if prep is not None and not meeting.all_day:
            keys[target_for(prep, meeting_key(meeting))] = meeting.pk
    if not keys:
        return {}
    # SOC2:AUTH-02 a meeting's bundle is its preparer's alone
    rows = AgentAction.objects.filter(
        organisation_id=reader.organisation_id,
        target__in=list(keys),
        bundle__source=AgentBundle.Source.MEETING,
        bundle__routed_user=reader,
    ).values_list("target", "bundle_id", "kind", "status")
    return {
        keys[target]: {"bundle_id": bundle_id, "kind": kind, "status": status}
        for target, bundle_id, kind, status in rows
    }
