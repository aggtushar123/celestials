"""The health rubric's arithmetic: how configured components become a score.

`health_score` used to be a stored number somebody typed, and the frontend's
HealthPopover invented a five-row "breakdown" of it by branching on the number
itself — so the parts were derived from the total rather than the total from the
parts, and they never added up to it. This module is the real calculation, in
the direction it should run.

**What this module no longer decides.** It used to hard-code the five
components and their weights. Each tenant now configures its own scorecards, so
*which* components a score is made of, what they weigh, where their thresholds
sit and what happens when one has no data all arrive as arguments. What stays
here is the arithmetic that must not vary between tenants:

* every component's ratio is taken in 0..1 and weighted;
* **a component with no data is excluded and the remainder rescaled** unless
  the rubric says otherwise (`when_missing`, spec HR-5) — a customer with no
  seat counts recorded is not a customer with no seats in use, and punishing an
  empty field would make the score a measure of how completely the CRM was
  filled in;
* the displayed points are apportioned, not rounded one by one, so the rows on
  screen still add up (`_allocate_points`).

The components themselves live in `services/health/catalogue.py` — what each
one measures, which record types it can measure, and the maths. The two
modules were one until this delivery; `catalogue.py` holds the part a tenant
can change and this holds the part they cannot.

Nothing here touches the database. The inputs are passed in as a mapping, so a
list endpoint can annotate them once for the whole page instead of running
queries per row — see `with_health_inputs`.
"""

from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from services.health.catalogue import default_components, entry_for, label_of

#: The scale every score is reported on, whatever a rubric's weights total.
#: `score_from` rescales to it, so weights are relative (HR-4) and a rubric of
#: three components weighted 1/1/1 is read the same way as one totalling 10.
MAX_SCORE = Decimal("10.0")

#: What a component with no data contributes, by `when_missing` (spec HR-5).
#: A policy that is not named here means "leave it out", which is the default
#: and was the only behaviour before rubrics were configurable. The two here
#: are *measured* values: they count in the denominator as well as the
#: numerator, which is the whole difference between them and exclusion.
IMPUTED_RATIOS = {"zero": 0.0, "neutral": 0.5}


@dataclass(frozen=True)
class ComponentScore:
    key: str
    #: The catalogue entry's label, or the bare key for a component whose
    #: entry has been retired — see `_resolve`.
    label: str
    #: The configured weight, as stored. Relative, with no required total; the
    #: API reports each one's share of the enabled total alongside it (HRA-5),
    #: because a raw weight means nothing on its own.
    weight: Decimal
    #: 0..1, or None when this component has nothing to measure and the rubric
    #: leaves it out.
    ratio: float | None
    #: Points earned out of `weight`, rounded to a tenth. Zero for an
    #: unmeasurable component — which is not the same as scoring zero: see
    #: `score_from`, where an unavailable component is dropped from the
    #: denominator too. Assigned across the whole breakdown rather than per
    #: component, so the displayed tenths still add up — see `_allocate_points`.
    points: Decimal
    #: True when `ratio` is not a reading but the rubric's `when_missing`
    #: policy standing in for one. The number counts; the UI needs to be able
    #: to say "no data, counted as zero" rather than implying a measurement.
    imputed: bool = False

    @property
    def available(self):
        return self.ratio is not None


def _round(value):
    return Decimal(value).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def _exact_points(weight, ratio):
    return weight * Decimal(str(ratio))


def _allocate_points(weights_and_ratios):
    """Round each component's points to a tenth *without* losing the total.

    Rounding each one on its own is what a breakdown normally does, and it
    quietly breaks the one promise this feature makes: five components rounded
    up independently summed to 5.5 under a headline of 5.4. Largest-remainder
    apportionment instead — floor everything, then hand the leftover tenths to
    the components with the largest fractional parts — so the rounded points
    always total the rounded sum of the exact ones.

    Takes and returns values in breakdown order; unmeasurable components
    (ratio None) get no points and take no part in the apportionment.
    """
    exact = [
        _exact_points(weight, ratio) if ratio is not None else None
        for weight, ratio in weights_and_ratios
    ]
    measured = [i for i, value in enumerate(exact) if value is not None]

    points = [Decimal("0.0")] * len(exact)
    if not measured:
        return points

    target = _round(sum(exact[i] for i in measured))
    for i in measured:
        points[i] = exact[i].quantize(Decimal("0.1"), rounding=ROUND_DOWN)

    leftover = target - sum(points[i] for i in measured)
    steps = int((leftover / Decimal("0.1")).to_integral_value())

    # Biggest fractional part first; ties fall to the heavier component, then
    # to breakdown order, so the same inputs always apportion the same way.
    ranked = sorted(
        measured,
        key=lambda i: (exact[i] - points[i], weights_and_ratios[i][0], -i),
        reverse=True,
    )
    for i in ranked[:steps]:
        points[i] += Decimal("0.1")

    return points


# --- Reading one configured component ---------------------------------------


def _resolve(component, inputs):
    """`(label, ratio, imputed)` for one configured component.

    The label is the component's own first (frozen on a published version) and
    the catalogue's second, so a renamed or retired entry never rewrites what
    an old version said it measured — see `catalogue.label_of`.

    Three cases a stored row can be in that a hard-coded rubric never was:

    * **Its entry has been retired.** `RubricComponent.key` carries no
      `choices` on purpose — the catalogue belongs to code and a key stored
      before an entry was dropped has to stay readable rather than become a
      500 on every list page. Such a row is unmeasurable and *always* excluded,
      whatever its `when_missing` says: counting it as zero or neutral would be
      inventing a number for a component nobody can compute any more.
    * **Its entry is marked unavailable.** Same treatment, and for a sharper
      reason: `ces` deliberately raises when called, so that flipping its
      `available` flag without settling the polarity question (spec §13.1)
      fails loudly. Reaching `ratio` here would turn that intended trip-wire
      into a nightly job that dies on every tenant. The serializer refuses to
      store an unavailable key; this is the belt to that braces.
    * **It has no data.** The rubric decides, not the entry (HR-5).

    Settings are the entry's defaults with the rubric's stored values layered
    over them, so a row written before a threshold existed still scores.
    """
    label = label_of(component)
    entry = entry_for(component.key)
    if entry is None or not entry.available:
        return label, None, False

    settings = {**entry.defaults(), **(component.settings or {})}
    raw = entry.ratio(inputs, settings)
    if raw is not None:
        return label, raw, False

    policy = component.when_missing or "exclude"
    if policy in IMPUTED_RATIOS:
        return label, IMPUTED_RATIOS[policy], True
    return label, None, False


# --- Putting it together ----------------------------------------------------


def breakdown_from(components, inputs):
    """Score a rubric's components from already-loaded values. Runs no queries.

    `components` is any sequence of objects carrying `key`, `weight`,
    `when_missing` and `settings` — `RubricVersionComponent` rows for a
    published rubric, `RubricComponent` rows for the working definition a
    preview scores, or `catalogue.ScoringComponent` for the shipped defaults.
    Order is preserved, so the breakdown reads in the order the rubric's editor
    showed. `inputs` is the mapping `Customer.health_inputs()` builds.

    (The backend plan sketched this as `breakdown_from(version, **inputs)`.
    Taking the components keeps the function query-free and lets Preview score
    an unpublished draft — see `catalogue.ScoringComponent`.)
    """
    components = list(components)
    resolved = [_resolve(component, inputs) for component in components]
    points = _allocate_points(
        [
            (Decimal(component.weight), ratio)
            for component, (_label, ratio, _imputed) in zip(components, resolved)
        ]
    )
    return [
        ComponentScore(
            key=component.key,
            label=label,
            weight=Decimal(component.weight),
            ratio=ratio,
            points=points[index],
            imputed=imputed,
        )
        for index, (component, (label, ratio, imputed)) in enumerate(zip(components, resolved))
    ]


def default_breakdown_from(inputs):
    """Score against the catalogue's shipped defaults — today's five
    components, at today's weights and thresholds.

    The bridge between this task and the one that threads a resolved rubric
    through the model and the serializers (backend Task 13). Every caller that
    has no rubric in hand yet scores exactly what it scored before rubrics
    existed, which is HR-11's claim stated as code rather than as a promise.
    """
    return breakdown_from(default_components(), inputs)


def score_from(breakdown):
    """The 0-10 score for a breakdown, or None if nothing could be measured.

    Rescales to the weight that was actually measurable, so a customer scored on
    three of five components is marked out of those three rather than losing the
    other two outright. The same rescale is what makes weights relative: a
    rubric whose enabled weights total 3.0, or 17.5, is still read out of 10.
    """
    measured = [c for c in breakdown if c.available]
    if not measured:
        return None

    earned = sum((_exact_points(c.weight, c.ratio) for c in measured), Decimal("0"))
    available_weight = sum((c.weight for c in measured), Decimal("0"))

    # When everything was measurable and the weights totalled MAX_SCORE the
    # rescale is a no-op, and the score is exactly the sum of the points above.
    # Otherwise the score is marked out of the weight that could be measured,
    # so it deliberately differs from that sum — callers showing both must say
    # which, and the API's `share` is what a row displays beside its weight.
    return _round(MAX_SCORE * earned / available_weight)
