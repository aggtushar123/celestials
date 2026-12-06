"""Everything a health rubric may be made of.

A tenant's admin builds their scorecard out of these entries and nothing else:
each one says what it measures, which record types it can measure it on, which
already-loaded inputs it reads, how it turns them into a ratio in 0..1, and
which thresholds an admin may move. A catalogue rather than a formula language
on purpose (spec HR-3) — every entry here has to be defensible in a QBR, and a
number nobody can explain is worse than a number nobody can change.

**The first five entries are the rubric that exists today**, ported function for
function from `services/customers/health.py` with their module constants as the
settings' defaults. `tests/test_catalogue.py` asserts they agree with those
functions across a table of inputs, and that the entries enabled by default
still total 10.0. That pair of tests is what makes HR-11 possible: a tenant
seeded with the default scores exactly what it scored before this app existed.

`ratio` takes `(inputs, settings)` and returns a float in 0..1, or **None when
the component could not be measured at all** — which is not the same as zero.
What happens to a None is the rubric's decision, not the entry's
(`RubricComponent.when_missing`, spec HR-5); the default stays today's
behaviour, where the component drops out and the remaining weights rescale.

Nothing here touches the database or imports a model. The inputs arrive
already annotated (`customers.with_health_inputs`), so a list endpoint can
load them once for a page rather than twice per row.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

#: The two kinds of record a rubric can score. The product calls the first
#: "Organizations"; the model behind it is `customers.Customer` (the tenant
#: itself is `accounts.Organisation`, which is never scored). See the spec's
#: vocabulary table before renaming anything here.
ORGANIZATION = "organization"
ACCOUNT = "account"
RECORD_TYPES = (ORGANIZATION, ACCOUNT)

#: Shorthand for an entry that reads a field both record types carry.
BOTH = (ORGANIZATION, ACCOUNT)

#: The AI and CSM pulse scale, used to normalise 1-5 onto 0..1. Shared by the
#: two pulse entries so they stay directly comparable, which is the whole
#: reason `csm_pulse_score` is stored on the same scale as `ai_pulse_value`.
PULSE_MIN, PULSE_MAX = 1, 5


def clamp01(value):
    """Hold a ratio inside 0..1.

    Public here, unlike the `_clamp01` it replaces, because the ratios that
    need it now live in this module rather than beside it. Task 5 deletes the
    private copy in `customers/health.py` and imports this one.
    """
    return max(0.0, min(1.0, value))


@dataclass(frozen=True)
class SettingField:
    """One threshold an admin may move on one component.

    Bounded on both sides rather than left open: a touch horizon of three days
    or of fifty years is not a preference, it is a typo, and a rubric that
    accepts it produces a book of 0.0s somebody then has to explain.
    """

    key: str
    label: str
    default: int
    minimum: int
    maximum: int
    kind: str = "integer"

    def clean(self, value):
        """Coerce and bound-check one admin-supplied value, or raise ValueError."""
        # `isinstance(True, int)` is True, so booleans have to go first or
        # `{"horizon_days": true}` would quietly become a horizon of one day.
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{self.label} must be a whole number.")
        if not self.minimum <= value <= self.maximum:
            raise ValueError(f"{self.label} must be between {self.minimum} and {self.maximum}.")
        return value


@dataclass(frozen=True)
class CatalogueEntry:
    """One thing a health score can be made of."""

    key: str
    label: str
    description: str
    #: Which record types this can score. Narrow on purpose: `licence_utilization`
    #: is Organizations-only because an Account carries no seat counts, and an
    #: entry offered where its inputs cannot exist would be a component that is
    #: always unmeasurable — a switch that does nothing.
    applies_to: tuple[str, ...]
    #: The annotated input names this reads. `with_health_inputs` takes the
    #: union of these across the rubrics in play rather than annotating
    #: everything for every page.
    inputs: tuple[str, ...]
    ratio: Callable[[Mapping[str, Any], Mapping[str, int]], float | None]
    settings: tuple[SettingField, ...] = ()
    #: What the editor pre-fills when this is switched on. For the five that
    #: are enabled by default these are today's weights and must not change;
    #: for the rest it is only a starting point.
    default_weight: Decimal = Decimal("1.0")
    default_enabled: bool = False
    #: False keeps the entry visible and unusable. Better than dropping it from
    #: the catalogue: a hidden entry is a decision nobody is reminded of.
    available: bool = True
    unavailable_reason: str = ""

    def applies(self, record_type):
        return record_type in self.applies_to

    def defaults(self):
        return {field.key: field.default for field in self.settings}

    def clean_settings(self, raw):
        """Validate an admin's settings for this entry, filling in defaults.

        Unknown keys are refused rather than ignored: a setting that silently
        does nothing is how a rubric comes to mean something other than what
        its editor says it means.
        """
        raw = raw or {}
        known = {field.key for field in self.settings}
        unknown = sorted(set(raw) - known)
        if unknown:
            raise ValueError(f"{self.label} has no setting named {unknown[0]}.")
        return {
            field.key: field.clean(raw[field.key]) if field.key in raw else field.default
            for field in self.settings
        }


# --- The five that exist today ----------------------------------------------
# Ported from services/customers/health.py. Change the maths here and the HR-11
# gate test in that app's migration tests fails, which is the point of it.


def _customer_touch(inputs, settings):
    days = inputs.get("days_since_touch")
    if days is None:
        return None
    return clamp01(1 - (days / settings["horizon_days"]))


def _ai_pulse(inputs, settings):
    value = inputs.get("ai_pulse_value")
    if value is None:
        return None
    return clamp01((value - PULSE_MIN) / (PULSE_MAX - PULSE_MIN))


def _licence_utilization(inputs, settings):
    contracted = inputs.get("contracted_seats")
    active = inputs.get("active_seats")
    if not contracted or active is None:
        return None
    return clamp01(active / contracted)


def _adoption(inputs, settings):
    primary = inputs.get("primary_product")
    additional = inputs.get("additional_products_count")
    if not primary and additional is None:
        return None
    products = (1 if primary else 0) + (additional or 0)
    return clamp01(products / settings["target_products"])


def _support_tickets(inputs, settings):
    open_count = inputs.get("open_ticket_count")
    if open_count is None:
        return None
    return clamp01(1 - (open_count / settings["ticket_ceiling"]))


# --- The new ones -----------------------------------------------------------


def _csm_pulse(inputs, settings):
    value = inputs.get("csm_pulse_score")
    if value is None:
        return None
    return clamp01((value - PULSE_MIN) / (PULSE_MAX - PULSE_MIN))


def _nps(inputs, settings):
    score = inputs.get("nps_score")
    if score is None:
        return None
    return clamp01((score + 100) / 200)


def _csat(inputs, settings):
    score = inputs.get("csat_score")
    if score is None:
        return None
    return clamp01(float(score) / 100)


def _ces(inputs, settings):
    """Unreachable while this entry is unavailable, and deliberately loud.

    `Customer.ces_percentage` is documented only as "0-100 (%)". Customer
    Effort Score conventionally runs *lower effort is better*, which would make
    this `1 - score / 100`; a field named "percentage" in this schema may
    equally mean "the share of people who found it easy", which is
    `score / 100`. Those are opposite, and guessing would invert a component on
    every customer silently.

    So this raises rather than picking one. Anybody who flips `available` to
    True without settling the question (spec §13.1) finds out immediately
    instead of shipping a backwards score.
    """
    raise NotImplementedError(
        "CES polarity is unconfirmed: see the health rubric design, section 13.1."
    )


def _renewal_proximity(inputs, settings):
    """How much contract there is left to run.

    Time remaining, not urgency: a record eleven months from renewal is more
    secure than one two weeks out with nothing booked. Past the renewal date
    the clamp floors it at zero rather than going negative.
    """
    days = inputs.get("days_to_renewal")
    if days is None:
        return None
    return clamp01(days / settings["horizon_days"])


CATALOGUE = (
    CatalogueEntry(
        key="customer_touch",
        label="Customer Touch",
        description="How recently anyone touched this record.",
        applies_to=BOTH,
        inputs=("days_since_touch",),
        ratio=_customer_touch,
        settings=(
            SettingField("horizon_days", "Days to zero", default=90, minimum=7, maximum=730),
        ),
        default_weight=Decimal("4.0"),
        default_enabled=True,
    ),
    CatalogueEntry(
        key="ai_pulse",
        label="AI Pulse",
        description="The model's own read of the relationship, 1 to 5.",
        applies_to=BOTH,
        inputs=("ai_pulse_value",),
        ratio=_ai_pulse,
        default_weight=Decimal("2.0"),
        default_enabled=True,
    ),
    CatalogueEntry(
        key="licence_utilization",
        label="Licence Utilization",
        description=(
            "Seats in use against seats paid for. Being over-subscribed is an "
            "expansion conversation, not extra health."
        ),
        applies_to=(ORGANIZATION,),
        inputs=("active_seats", "contracted_seats"),
        ratio=_licence_utilization,
        default_weight=Decimal("2.0"),
        default_enabled=True,
    ),
    CatalogueEntry(
        key="adoption",
        label="Aggregate Adoption Score",
        description="Breadth of the product actually in use.",
        applies_to=(ORGANIZATION,),
        inputs=("primary_product", "additional_products_count"),
        ratio=_adoption,
        settings=(
            SettingField(
                "target_products", "Products for full breadth", default=4, minimum=1, maximum=20
            ),
        ),
        default_weight=Decimal("1.5"),
        default_enabled=True,
    ),
    CatalogueEntry(
        key="support_tickets",
        label="Support Tickets Volume",
        description="Fewer open tickets is healthier. Counts open ones, not all-time volume.",
        applies_to=BOTH,
        inputs=("open_ticket_count",),
        ratio=_support_tickets,
        settings=(
            SettingField(
                "ticket_ceiling", "Open tickets to zero", default=20, minimum=1, maximum=500
            ),
        ),
        default_weight=Decimal("0.5"),
        default_enabled=True,
    ),
    CatalogueEntry(
        key="csm_pulse",
        label="CSM Pulse",
        description="The owner's own read of the relationship, 1 to 5.",
        applies_to=BOTH,
        inputs=("csm_pulse_score",),
        ratio=_csm_pulse,
        default_weight=Decimal("2.0"),
    ),
    CatalogueEntry(
        key="nps",
        label="NPS",
        description="Net promoter score over the rolling window, -100 to 100.",
        applies_to=BOTH,
        inputs=("nps_score",),
        ratio=_nps,
        default_weight=Decimal("2.0"),
    ),
    CatalogueEntry(
        key="csat",
        label="CSAT",
        description="Customer satisfaction over the rolling window, 0 to 100 per cent.",
        applies_to=BOTH,
        inputs=("csat_score",),
        ratio=_csat,
        default_weight=Decimal("2.0"),
    ),
    CatalogueEntry(
        key="ces",
        label="CES",
        description="Customer effort score over the rolling window.",
        applies_to=(ORGANIZATION,),
        inputs=("ces_percentage",),
        ratio=_ces,
        default_weight=Decimal("1.0"),
        available=False,
        unavailable_reason="Polarity not yet confirmed",
    ),
    CatalogueEntry(
        key="renewal_proximity",
        label="Contract Runway",
        description="How much of the contract is left to run.",
        applies_to=BOTH,
        inputs=("days_to_renewal",),
        ratio=_renewal_proximity,
        settings=(
            SettingField(
                "horizon_days", "Days counted as full runway", default=365, minimum=30, maximum=1825
            ),
        ),
        default_weight=Decimal("1.0"),
    ),
)

BY_KEY = {entry.key: entry for entry in CATALOGUE}

#: What an Account scorecard starts with: every entry an Account can feed, each
#: at its catalogue weight. Not `default_enabled`, which is the Organization
#: rubric that existed before this app did and must not change (HR-11). An
#: Account had no computed score to preserve, so its default is simply the
#: spec's list (section 14): touch, AI pulse, tickets, CSM pulse, NPS, CSAT and
#: contract runway. Unmeasurable ones drop out under `exclude`, so a book with
#: no surveys yet is scored on what it has rather than penalised for the rest.
ACCOUNT_DEFAULT_KEYS = frozenset(
    {
        "customer_touch",
        "ai_pulse",
        "support_tickets",
        "csm_pulse",
        "nps",
        "csat",
        "renewal_proximity",
    }
)


def entry_for(key):
    """One entry, or None when the key is not ours.

    Returns rather than raises: a key reaching this from stored configuration
    is a rubric written before an entry was retired, and the caller decides
    whether that is a 400 or a row to skip.

    Every `signal:` key is a module (`modules.py`, live health delivery 3):
    one entry stands behind them all, and the component's own settings say
    what it measures.
    """
    from . import modules  # it imports this module

    if modules.is_module(key):
        return modules.ENTRY
    return BY_KEY.get(key)


def label_of_key(key):
    """The catalogue's name for a key, or the key itself if it has none."""
    entry = entry_for(key)
    return entry.label if entry is not None else key


def label_of(component):
    """What to call a configured component, in the order that keeps history honest.

    A **frozen** label first (`RubricVersionComponent.label`): a published
    version carries the names its components had the day it was published, so
    renaming an entry here does not rewrite what an old version said, and
    retiring one does not reduce a year of history to raw keys. Then the live
    catalogue, which is what a *working* row should track, because that one is
    being edited now and should read in today's wording. Then the key itself —
    for a component whose entry is gone and which was frozen before the label
    column existed.
    """
    frozen = getattr(component, "label", "")
    if frozen:
        return frozen
    from . import modules

    # A module is named by the workspace, in its own settings.
    named = modules.name_of(component)
    if named:
        return named
    entry = entry_for(component.key)
    return entry.label if entry is not None else component.key


def entries_for(record_type):
    """The entries that can score one record type, in catalogue order."""
    return tuple(entry for entry in CATALOGUE if entry.applies(record_type))


def seed_components(record_type):
    """The components a newly created rubric starts with.

    For Organizations this is exactly today's rubric, which is what the HR-11
    seeding migration reuses so no tenant's score moves on deploy. For Accounts
    it is `ACCOUNT_DEFAULT_KEYS`, in catalogue order.
    """

    def enabled(entry):
        if record_type == ACCOUNT:
            return entry.key in ACCOUNT_DEFAULT_KEYS
        return entry.default_enabled

    return tuple(
        (entry.key, entry.default_weight, entry.defaults())
        for entry in entries_for(record_type)
        if enabled(entry) and entry.available
    )


@dataclass(frozen=True)
class ScoringComponent:
    """One configured component, in the shape the scorer reads.

    `customers.health.breakdown_from` takes a sequence of these rather than a
    `RubricVersion` for two reasons. It stays **query-free**, which is one of
    the three invariants that module keeps and tests by name — handed a version
    it would have to walk `version.components`, and a list page would run a
    query per row unless every caller remembered to prefetch. And Preview
    (backend Task 9) has to score the *working* definition, whose rows are
    `RubricComponent`, not `RubricVersionComponent`; a function typed on a
    published version could only do that by fabricating one.

    Both model rows already duck-type to this, so neither converts on the
    normal path. This class is for the callers that have no rows at all: the
    shipped defaults below, and tests.
    """

    key: str
    weight: Decimal
    when_missing: str = "exclude"
    settings: Mapping[str, int] = field(default_factory=dict)


def inputs_for(components):
    """The union of input names a set of configured components reads.

    What `customers.with_health_inputs(needs=...)` annotates, and what
    `Customer.health_inputs(needs=...)` bothers to compute. A component whose
    entry has been retired or is unavailable contributes nothing, because
    `breakdown_from` will not call its ratio either — the two have to agree, or
    a page would pay for an input nobody reads.
    """
    names = set()
    for component in components:
        entry = entry_for(component.key)
        if entry is not None and entry.available:
            names.update(entry.inputs)
    return frozenset(names)


def default_components(record_type=ORGANIZATION):
    """Today's rubric, as components, with no database involved.

    This *is* the five hard-coded entries `customers/health.py` used to carry,
    at the same weights and the same thresholds, which is why HR-11 holds: a
    tenant seeded from `seed_components` scores exactly what these score.
    """
    return tuple(
        ScoringComponent(key=key, weight=weight, settings=settings)
        for key, weight, settings in seed_components(record_type)
    )
