"""Health modules: scorecard components a company defines over its signals.

Live health spec 2026-11-22, delivery 3 (LH-13 to LH-15). Every company
connects different systems and measures health differently, so beside the
catalogue's fixed entries a scorecard can carry **modules**: components whose
whole definition is data, read from the text-free `health.Signal` rows every
connector already writes.

A module is an ordinary scorecard component. Its key is `signal:<slug>` and
its definition lives in the component's own `settings`:

    {"name": "Open critical tickets", "source": "jira", "kind": "ticket",
     "measure": "flagged", "flag": "p1_ticket", "window_days": 30,
     "bad_at": 3, "good_at": 0}

That is the whole design. Weights, what-if-missing, segment scorecards,
preview and publish apply to it unchanged, and a published version freezes
the definition with everything else (HR-7), so editing or removing a module
never changes what a stored score meant. No table of its own.

**Not a formula language** (HR-3 still holds). Every part is a closed choice
or a bounded number, so any score can be said in a sentence:

- `source`: one connector's signals, or "" for any.
- `kind`: email, ticket, call, message, activity, or "" for any.
- `measure`: `count` (how many), `flagged` (how many carrying `flag`),
  `avg_sentiment` (mean of the classified ones, -1 to 1) or
  `days_since_last` (days since the newest; `HORIZON_DAYS` when there is none).
- `window_days`: how far back `count`, `flagged` and `avg_sentiment` look.
- `bad_at`, `good_at`: the values that read 0 and 1; linear between, clamped
  outside. `good_at` below `bad_at` is how "fewer is better" is said.

**Unmeasurable, not zero** (LH-13): a module naming one source has nothing to
say about a record with no signal from that source in the horizon (never
connected, disconnected since, or simply not that customer's channel), and an
average needs something classified. The component's `when_missing` decides
what that means, as for every other component.

**Connector modules** (`PRESETS`) are ready-made definitions a connector
brings. A tenant is offered the ones whose connector it has connected; the
rest are listed and say what to connect.

Reads the daily rollups (`DailyRollup`, delivery 5) over `HORIZON_DAYS`, not
raw signals: a rollup is rebuilt whenever its record's signals change, and
outlives them.
"""

import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from . import live
from .catalogue import BOTH, CatalogueEntry, clamp01

PREFIX = "signal:"
KEY = re.compile(r"^signal:[a-z0-9_]{1,33}$")
#: The catalogue input a module reads: a `Signals` (below).
INPUT = "signals"
#: How far back rollups are loaded for scoring, and so the longest window.
HORIZON_DAYS = 365

KINDS = {
    "": "Anything",
    "email": "Emails",
    "ticket": "Tickets",
    "call": "Calls",
    "message": "Slack threads",
    "activity": "Activities",
    "usage": "Product usage",
}
SOURCES = {
    "": "Any source",
    "gmail": "Gmail",
    "outlook": "Outlook",
    "imap": "IMAP mail",
    "slack": "Slack",
    "jira": "Jira",
    "zendesk": "Zendesk",
    "freshdesk": "Freshdesk",
    "webhook": "Inbound webhook",
    "manual": "Logged by hand",
}
FLAGS = {
    live.P1_TICKET: "Open critical ticket",
    live.NEGATIVE: "Negative tone",
    live.ESCALATION: "Escalation",
    live.CANCELLATION_INTENT: "Cancellation language",
    live.CHAMPION_LEFT: "Champion leaving",
}
#: measure -> (label, unit, lowest, highest) for `bad_at` and `good_at`.
MEASURES = {
    "count": ("How many", "signals", 0, 1000),
    "flagged": ("How many carrying a risk flag", "signals", 0, 1000),
    "avg_sentiment": ("Average sentiment", "from -1 to 1", -1, 1),
    "days_since_last": ("Days since the last one", "days", 0, HORIZON_DAYS),
}
NAME_CHARS = 80
FIELDS = ("name", "source", "kind", "measure", "flag", "window_days", "bad_at", "good_at")


def is_module(key):
    return isinstance(key, str) and key.startswith(PREFIX)


@dataclass(frozen=True)
class Signals:
    """One record's signals over the horizon, as the scorer reads them: its
    daily rollups, `rows` of `(source, kind, day, count, sentiment_sum,
    sentiment_count, flags)`."""

    today: object
    rows: tuple

    @classmethod
    def of(cls, rollups, today):
        return cls(
            today,
            tuple(
                (r.source, r.kind, r.day, r.count, r.sentiment_sum, r.sentiment_count, r.flags)
                for r in rollups
            ),
        )


def horizon_start(today):
    return today - timedelta(days=HORIZON_DAYS)


def horizon_queryset(today=None):
    """The rollups a scoring pass loads, for a prefetch or a single record."""
    from django.utils import timezone

    from .models import DailyRollup

    today = today or timezone.localdate()
    return DailyRollup.objects.filter(day__gte=horizon_start(today))


def attach(rows, record_type, *, today):
    """Give each of `rows` its horizon rollups in one query, for a list page
    whose breakdowns would otherwise each run their own."""
    from .catalogue import ACCOUNT

    field = "account_id" if record_type == ACCOUNT else "customer_id"
    by_record = {row.pk: [] for row in rows}
    for rollup in horizon_queryset(today).filter(**{f"{field}__in": list(by_record)}):
        by_record[getattr(rollup, field)].append(rollup)
    for row in rows:
        row._health_rollups = by_record[row.pk]


def value_of(signals, definition):
    """The module's raw value for one record, or None when unmeasurable."""
    source, kind = definition.get("source", ""), definition.get("kind", "")
    rows = [
        row
        for row in signals.rows
        if (not source or row[0] == source) and (not kind or row[1] == kind)
    ]
    if source and not rows:
        return None  # nothing from that source in the horizon (LH-13)

    measure = definition["measure"]
    if measure == "days_since_last":
        if not rows:
            return HORIZON_DAYS
        return min(HORIZON_DAYS, max(0, (signals.today - max(row[2] for row in rows)).days))

    since = signals.today - timedelta(days=definition["window_days"])
    rows = [row for row in rows if row[2] >= since]
    if measure == "count":
        return sum(row[3] for row in rows)
    if measure == "flagged":
        return sum((row[6] or {}).get(definition.get("flag"), 0) for row in rows)
    read = sum(row[5] for row in rows)
    return sum(row[4] for row in rows) / read if read else None


def ratio(inputs, settings):
    signals = inputs.get(INPUT)
    if signals is None or settings.get("measure") not in MEASURES:
        return None  # not loaded, or a row stored before its definition was
    value = value_of(signals, settings)
    if value is None:
        return None
    bad, good = float(settings["bad_at"]), float(settings["good_at"])
    return clamp01((float(value) - bad) / (good - bad))


def _number(value, label, low, high, *, whole):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number.")
    if whole and int(value) != value:
        raise ValueError(f"{label} must be a whole number.")
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}.")
    return int(value) if whole else float(Decimal(str(value)).quantize(Decimal("0.01")))


def clean(raw):
    """One module's definition, validated and in canonical form, or ValueError
    with a sentence the editor can show. Unknown keys are refused, as for
    every other component's settings."""
    raw = raw or {}
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise ValueError(f"A module has no setting named {unknown[0]}.")

    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Give the module a name.")
    name = " ".join(name.split())
    if len(name) > NAME_CHARS:
        raise ValueError(f"Keep the name to {NAME_CHARS} characters.")

    source, kind, measure = raw.get("source", ""), raw.get("kind", ""), raw.get("measure")
    if source not in SOURCES:
        raise ValueError("Choose a source from the list.")
    if kind not in KINDS:
        raise ValueError("Choose a kind from the list.")
    if measure not in MEASURES:
        raise ValueError("Choose what to measure from the list.")

    flag = raw.get("flag", "")
    if measure == "flagged":
        if flag not in FLAGS:
            raise ValueError("Choose which risk flag to count.")
    elif flag:
        raise ValueError("A risk flag is only for counting flagged signals.")

    _label, _unit, low, high = MEASURES[measure]
    whole = measure != "avg_sentiment"
    bad = _number(raw.get("bad_at"), "The value that scores 0", low, high, whole=whole)
    good = _number(raw.get("good_at"), "The value that scores full marks", low, high, whole=whole)
    if bad == good:
        raise ValueError("The two values must differ, or every record scores the same.")

    cleaned = {"name": name, "source": source, "kind": kind, "measure": measure}
    if measure == "flagged":
        cleaned["flag"] = flag
    if measure != "days_since_last":
        cleaned["window_days"] = _number(
            raw.get("window_days", 30), "The window", 1, HORIZON_DAYS, whole=True
        )
    elif "window_days" in raw:
        raise ValueError("Days since the last one has no window.")
    cleaned["bad_at"], cleaned["good_at"] = bad, good
    return cleaned


@dataclass(frozen=True)
class ModuleEntry(CatalogueEntry):
    """The one catalogue entry behind every `signal:` key."""

    def defaults(self):
        return {}

    def clean_settings(self, raw):
        return clean(raw)


ENTRY = ModuleEntry(
    key="signal",
    label="Custom module",
    description="A measure this workspace defined over its own signals.",
    applies_to=BOTH,
    inputs=(INPUT,),
    ratio=ratio,
)


def name_of(component):
    """A module component's own name, or "" (not a module, or stored bare)."""
    settings = getattr(component, "settings", None) or {}
    name = settings.get("name") if is_module(component.key) else ""
    return name if isinstance(name, str) else ""


# --- Connector modules (LH-13) -----------------------------------------------


@dataclass(frozen=True)
class Preset:
    slug: str
    #: Any one of these connected offers it.
    requires: tuple
    description: str
    definition: dict
    weight: str = "1.0"

    @property
    def key(self):
        return f"{PREFIX}{self.slug}"


MAIL = ("gmail", "outlook", "imap")


def _ticket_presets(source):
    label = SOURCES[source]
    return (
        Preset(
            f"{source}_critical_tickets",
            (source,),
            f"Open critical tickets from {label} in the last 30 days. Fewer is healthier.",
            {
                "name": f"{label}: open critical tickets",
                "source": source,
                "kind": "ticket",
                "measure": "flagged",
                "flag": live.P1_TICKET,
                "window_days": 30,
                "bad_at": 3,
                "good_at": 0,
            },
            "1.5",
        ),
        Preset(
            f"{source}_ticket_volume",
            (source,),
            f"Tickets opened in {label} in the last 30 days. Fewer is healthier.",
            {
                "name": f"{label}: tickets opened",
                "source": source,
                "kind": "ticket",
                "measure": "count",
                "window_days": 30,
                "bad_at": 10,
                "good_at": 0,
            },
        ),
        Preset(
            f"{source}_ticket_sentiment",
            (source,),
            f"How the customer sounds in {label} tickets over the last 60 days.",
            {
                "name": f"{label}: ticket sentiment",
                "source": source,
                "kind": "ticket",
                "measure": "avg_sentiment",
                "window_days": 60,
                "bad_at": -0.5,
                "good_at": 0.5,
            },
        ),
    )


PRESETS = (
    *_ticket_presets("jira"),
    *_ticket_presets("zendesk"),
    *_ticket_presets("freshdesk"),
    *_ticket_presets("webhook"),
    Preset(
        "email_recency",
        MAIL,
        "Days since the last email with the customer, from any connected mailbox.",
        {
            "name": "Email: days since the last one",
            "source": "",
            "kind": "email",
            "measure": "days_since_last",
            "bad_at": 45,
            "good_at": 7,
        },
    ),
    Preset(
        "email_sentiment",
        MAIL,
        "How the customer sounds in email over the last 60 days.",
        {
            "name": "Email: sentiment",
            "source": "",
            "kind": "email",
            "measure": "avg_sentiment",
            "window_days": 60,
            "bad_at": -0.5,
            "good_at": 0.5,
        },
    ),
    Preset(
        "email_cancellation",
        MAIL,
        "Emails with cancellation language in the last 60 days. One is enough to score zero.",
        {
            "name": "Email: cancellation language",
            "source": "",
            "kind": "email",
            "measure": "flagged",
            "flag": live.CANCELLATION_INTENT,
            "window_days": 60,
            "bad_at": 1,
            "good_at": 0,
        },
        "1.5",
    ),
    Preset(
        "slack_threads",
        ("slack",),
        "Slack threads about the customer in the last 30 days. Fewer is healthier: "
        "they are colleagues raising something.",
        {
            "name": "Slack: threads raised",
            "source": "slack",
            "kind": "message",
            "measure": "count",
            "window_days": 30,
            "bad_at": 8,
            "good_at": 0,
        },
    ),
)


def _connect(preset):
    """What to connect to be offered a connector module."""
    if preset.requires == MAIL:
        return "Connect a mailbox first"
    return "Connect " + " or ".join(SOURCES[s] for s in preset.requires) + " first"


def connected_sources(organisation_id):
    """The signal sources this workspace has connected now, plus "manual"."""
    from services.connectors.models import Connector
    from services.mail.models import MailboxConnection

    sources = {"manual"}
    sources.update(
        Connector.objects.filter(
            organisation_id=organisation_id, status=Connector.Status.CONNECTED
        ).values_list("provider", flat=True)
    )
    sources.update(
        MailboxConnection.objects.filter(organisation_id=organisation_id).values_list(
            "provider", flat=True
        )
    )
    return sources


def payload(organisation_id):
    """What the editor needs to offer modules: the closed choices, their
    limits, and the connector modules with whether this workspace may use
    each."""
    connected = connected_sources(organisation_id)

    def options(choices):
        return [{"value": value, "label": label} for value, label in choices.items()]

    return {
        "key_prefix": PREFIX,
        "horizon_days": HORIZON_DAYS,
        "name_max": NAME_CHARS,
        "sources": [
            {**option, "connected": not option["value"] or option["value"] in connected}
            for option in options(SOURCES)
        ],
        "kinds": options(KINDS),
        "flags": options(FLAGS),
        "measures": [
            {"value": value, "label": label, "unit": unit, "min": low, "max": high}
            for value, (label, unit, low, high) in MEASURES.items()
        ],
        "presets": [
            {
                "key": preset.key,
                "label": preset.definition["name"],
                "description": preset.description,
                "default_weight": preset.weight,
                "settings": clean(preset.definition),
                "available": bool(connected & set(preset.requires)),
                "unavailable_reason": "" if connected & set(preset.requires) else _connect(preset),
            }
            for preset in PRESETS
        ],
    }
