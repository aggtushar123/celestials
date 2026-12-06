"""Which Jira project a `jira.create` step goes in when nobody set one (the
connection names none): the runner's own projects they may create issues
in, read as the runner (their Jira link or the connection, as the step
would run). One project is used; several are asked about; none offers to
create one. Reads are kept a short while per connection and seat, so a
page, its edit and its run share one read; a failing Jira is kept a few
seconds so it isn't asked again on every read. A page's read never
refreshes a person's token, and inside a transaction only kept reads are
used (no Jira call while rows are locked)."""

import re

from django.core.cache import cache
from django.db import transaction

from services.accounts.capabilities import Capability
from services.connectors import jira_links

from .. import bulk
from . import gates, seats, sentences, tools

ASK = "Which Jira project should this ticket go in?"
CANT_CREATE = (
    "Your Jira account can't create projects. Ask a Jira admin, or choose an existing project."
)
CANT_CREATE_CONNECTION = (
    "Only someone who manages integrations can create a Jira project through the "
    "connection. Ask them, or choose an existing project."
)
SUGGESTED = {"name": "Customer Escalations", "key": "CE"}
KEY = re.compile(r"^[A-Z][A-Z0-9]{1,9}$")
NAME_LIMIT = 80
CHOICES = 20
#: Seconds a read is kept (a page, the edit after it and the run share it).
KEEP = 60
#: Seconds a failed projects read is kept, so a failing Jira isn't asked on every read.
FAILED_KEEP = 15
FAILED = "failed"
#: A person's link creates projects only with this OAuth scope.
PROJECT_SCOPE = "manage:jira-project"
_MISSING = object()


class NotKept(Exception):
    """Inside a transaction, a read nothing was kept for (Jira isn't asked)."""


def _tag(connector, seat):
    return f"agents:jira:{connector.pk}:{seat.link_id or 'c'}"


def _in_transaction():
    """True inside a transaction the code opened (rows may be locked). A
    TestCase's own wrapping of each test (`_from_testcase`) isn't one."""
    return any(
        not getattr(block, "_from_testcase", False)
        for block in transaction.get_connection().atomic_blocks
    )


def preview_seat(connector, reader):
    """The seat `reader` would run as, read without refreshing a token or
    marking a link lost (a page's read, an edit's check); None when it can't
    be had so (a lost link, or a token due a refresh: the run refreshes it)."""
    try:
        return jira_links.seat_for(connector, seats.link_of(reader), refresh=False)
    except (jira_links.LinkLost, jira_links.LinkUnreachable):
        return None


def projects(connector, seat, keys="", *, kept_only=False):
    """The seat's projects it may create issues in (`action=create`; `keys`
    one exact key) `[{key, name}]`, sorted by name: Jira's first 50 by key.
    Raises tools.Refused or tools.ListFailed (a failure is kept FAILED_KEEP
    seconds), NotKept when `kept_only` and nothing is kept."""
    tag = f"{_tag(connector, seat)}:projects:{keys}"
    found = cache.get(tag, _MISSING)
    if found is _MISSING:
        if kept_only:
            raise NotKept()
        try:
            rows = tools.current().jira.creatable_projects(connector, keys=keys, seat=seat)
        except (tools.Refused, tools.ListFailed):
            cache.set(tag, FAILED, FAILED_KEEP)
            raise
        found = sorted(
            ({"key": r["id"], "name": r["name"]} for r in rows),
            key=lambda r: (r["name"].casefold(), r["key"]),
        )
        cache.set(tag, found, KEEP)
    if found == FAILED:
        raise tools.ListFailed("JIRA_UNREACHABLE", sentences.JIRA_UNREACHABLE, 502)
    return found


def forget(connector, seat, keys=()):
    """A project was (or may have been) made: the next read asks Jira again,
    the exact reads of `keys` included."""
    tag = _tag(connector, seat)
    cache.delete_many(
        [
            f"{tag}:projects:",
            f"{tag}:can_create",
            f"{tag}:suggested",
            *(f"{tag}:projects:{key}" for key in keys if key),
        ]
    )


def known(connector, seat, key):
    """True when `key` is one of the seat's projects, False when it is not,
    None when Jira can't say now."""
    try:
        return any(row["key"] == key for row in projects(connector, seat, key))
    except (tools.Refused, tools.ListFailed):
        return None


def may_create(seat, reader):
    """A person's own link makes projects as them (its scope decides,
    `link_scoped`); the connection's account only for a reader who manages
    integrations."""
    # SOC2:AUTH-02 the connection's account makes projects only for an integrations manager
    return seat.person or reader.has_capability(Capability.MANAGE_INTEGRATIONS)


def can_create(connector, seat, *, kept_only=False):
    """Whether the seat's account may create a project; True (and not kept)
    when Jira can't say."""
    tag = f"{_tag(connector, seat)}:can_create"
    found = cache.get(tag, _MISSING)
    if found is _MISSING:
        if kept_only:
            raise NotKept()
        found = tools.current().jira.can_create_projects(connector, seat=seat)
        if found is None:
            return True
        cache.set(tag, found, KEEP)
    return found


def suggested(connector, seat, *, kept_only=False):
    """SUGGESTED, its key made unique (CE, CE2, ... CE9) against Jira; None
    when all are taken."""
    tag = f"{_tag(connector, seat)}:suggested"
    found = cache.get(tag, _MISSING)
    if found is _MISSING:
        if kept_only:
            raise NotKept()
        jira, base, found = tools.current().jira, SUGGESTED["key"], None
        for n in range(1, 10):
            key = base if n == 1 else f"{base}{n}"
            if jira.key_free(connector, key=key, seat=seat):
                found = {"name": SUGGESTED["name"], "key": key}
                break
        cache.set(tag, found, KEEP)
    return found


def _needs(payload):
    return not (payload.get("project") or "")


def choice(step, reader):
    """What the step's preview says of its project for `reader` (only for a
    step with no project that `reader` may run now): `{"project": key}` for
    the one project there is, else `needs_project` with the choices, or the
    offer to create one. {} for anything else."""
    from ..deciding import may_decide

    payload = step.payload if isinstance(step.payload, dict) else {}
    if not _needs(payload) or step.status not in ("proposed", "failed"):
        return {}
    page = bulk.active()
    memo = page.jira_choices if page is not None else {}
    if (step.pk, reader.pk) not in memo:
        memo[(step.pk, reader.pk)] = _choice(step, reader, may_decide)
    return memo[(step.pk, reader.pk)]


def _choice(step, reader, may_decide):
    # SOC2:AUTH-02 only a reader who may run the step reads Jira's projects for it
    if gates.blocked(step, reader) is not None or not may_decide(reader, step):
        return {}
    connector = gates.connector_of(step)
    seat = preview_seat(connector, reader)
    if seat is None:
        return {}
    try:
        return _offer(connector, seat, reader, kept_only=_in_transaction())
    except NotKept:
        return {}


def _offer(connector, seat, reader, *, kept_only):
    try:
        rows = projects(connector, seat, kept_only=kept_only)
    except (tools.Refused, tools.ListFailed):
        return {}
    if len(rows) == 1:
        return {"project": rows[0]["key"]}
    if rows:
        return {"needs_project": True, "project_choices": rows[:CHOICES]}
    able = may_create(seat, reader) and can_create(connector, seat, kept_only=kept_only)
    return {
        "needs_project": True,
        "project_choices": [],
        "can_create_project": able,
        "suggested_project": suggested(connector, seat, kept_only=kept_only) if able else None,
    }


def only_project(connector, seat):
    """At run: the seat's one project's key, else "" (none, several, or Jira
    can't say)."""
    try:
        rows = projects(connector, seat)
    except (tools.Refused, tools.ListFailed):
        return ""
    return rows[0]["key"] if len(rows) == 1 else ""


def link_scoped(seat):
    """A person's seat creates projects only when their link holds PROJECT_SCOPE."""
    from services.connectors.models import JiraLink

    if not seat.person:
        return True
    scopes = JiraLink.objects.filter(pk=seat.link_id).values_list("scopes", flat=True).first()
    return PROJECT_SCOPE in (scopes or [])
