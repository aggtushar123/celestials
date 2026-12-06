"""Freezing a scorecard, and re-scoring the book it governs.

Publishing is **the only write in this app that changes a score** (HRA-6).
Editing the working definition moves nothing; a `PUT .../components/` is a
draft until somebody decides. That separation is the whole reason an admin can
be trusted with this screen: they can take a scorecard apart, preview it, and
walk away without having touched the number anyone is looking at.

What a publish does, in one transaction, under a row lock on the rubric:

1. copies the working definition into a `RubricVersion` and its own
   `RubricVersionComponent` rows — **copied, never referenced**, so a later
   edit cannot rewrite what a published version said;
2. recomputes `health_score` for every record that now resolves to the rubric,
   archived and churned ones included, skipping any carrying
   `health_score_override` (HR-9);
3. leaves `HealthSnapshot` **alone** (HR-7, HR-8). History is what the score
   *was*, read by the rubric of the day. Recomputing it would rewrite the past
   to match a decision taken today, and the trend chart's whole value is that
   it did not.
4. writes one audit row (HRA-12) carrying the rubric id, the version number and
   which component keys moved — and nothing about any customer.

The row lock matters: two admins publishing at once would otherwise both read
the same latest number and race for it. The `one_row_per_version_number`
constraint is the backstop, but a constraint reaching the client is a 500, and
the lock means the second publish simply queues and gets the next number.
"""

from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from services.customers.health import breakdown_from, score_from

from . import catalogue, records
from .models import RubricVersion, RubricVersionComponent
from .resolve import resolution_actor, rubrics_for

#: How many `health_score` values one UPDATE carries. The same shape
#: `run_health_maintenance` uses: a book of forty thousand should not become
#: forty thousand statements, nor one statement with forty thousand CASEs.
SCORE_BATCH = 500

NOTHING_TO_PUBLISH = (
    "This scorecard has no unpublished changes, so publishing would create a "
    "version identical to the current one."
)
NOTHING_TO_SCORE = (
    "A scorecard needs at least one component before it can be published. "
    "Switch something on, or archive this scorecard."
)


class CannotPublish(Exception):
    """Refused for a reason the admin can act on; the view turns it into a 400."""


def _moved_keys(components, previous):
    """Which component keys a publish changes, for the audit row.

    Three lists rather than one, because "support_tickets changed" does not say
    whether somebody switched it on, switched it off, or doubled its weight,
    and those are different decisions to have to explain later. Settings and
    `when_missing` count as a re-weight: the component still counts, and what
    changed is how much or on what terms.
    """
    was = {row.key: row for row in previous}
    now = {row.key: row for row in components}
    reweighted = sorted(
        key
        for key in set(was) & set(now)
        if (
            Decimal(was[key].weight) != Decimal(now[key].weight)
            or was[key].when_missing != now[key].when_missing
            or (was[key].settings or {}) != (now[key].settings or {})
        )
    )
    return {
        "components_added": sorted(set(now) - set(was)),
        "components_removed": sorted(set(was) - set(now)),
        "components_reweighted": reweighted,
    }


def _rescore(rubric, components, *, today):
    """Recompute `health_score` for the records this rubric governs.

    Returns `(recomputed, overrides_kept)`. A record whose every component is
    unmeasurable keeps the score it has, rather than dropping to zero for
    having an empty CRM row — the rule `Customer.recalculate_health` has always
    followed.

    `HealthSnapshot` is deliberately not touched here. The nightly job captures
    history; a publish changes what today's number is, not what last month's
    number was.

    **Which records** is asked the way `Customer.resolved_rubric_version` asks
    it — everything in the tenant that now resolves to this rubric — and not
    the way the preview does. The preview counts the book (`records_for`:
    live customers only), because that is what an admin is deciding about. But
    an archived or churned record still resolves, so its breakdown names the
    new version the moment this commits; skipping it would leave the number
    and the line explaining it disagreeing until the nightly job caught up.

    For an Account scorecard (delivery 2) the first publish is the moment the
    tenant's Account scores start being computed at all; every stored number
    the preview showed moving moves here, overrides excepted.
    """
    tenant = records.tenant_records(resolution_actor(rubric.organisation), rubric.applies_to)
    resolved = rubrics_for(
        rubric.organisation,
        rubric.applies_to,
        tenant.values_list("pk", flat=True),
        today=today,
    )
    ids = [pk for pk, version in resolved.items() if version.rubric_id == rubric.pk]
    if not ids:
        return 0, 0

    needs = catalogue.inputs_for(components)
    rows = records.with_inputs(tenant.filter(pk__in=ids), rubric.applies_to, needs=needs)

    overrides_kept = 0
    changed = []
    for record in rows:
        if record.health_score_override is not None:
            # HR-9: a human decision outranks the rubric, and a publish is not
            # an invitation to overwrite it.
            overrides_kept += 1
            continue
        score = score_from(
            breakdown_from(components, record.health_inputs(today=today, needs=needs))
        )
        if score is None or Decimal(record.health_score) == score:
            continue
        record.health_score = score
        changed.append(record)

    model = records.model_for(rubric.applies_to)
    for start in range(0, len(changed), SCORE_BATCH):
        model.objects.bulk_update(changed[start : start + SCORE_BATCH], ["health_score"])
    return len(changed), overrides_kept


def publish(rubric, *, actor, note="", today=None):
    """Freeze `rubric` and re-score its book. Raises `CannotPublish` if refused.

    Returns `(version, recomputed, overrides_kept)`.
    """
    today = today or timezone.localdate()
    with transaction.atomic():
        # The lock, not the constraint, is what makes two concurrent publishes
        # safe — see this module's docstring.
        locked = type(rubric).objects.select_for_update().get(pk=rubric.pk)
        components = list(locked.components.all())
        if not components:
            raise CannotPublish(NOTHING_TO_SCORE)
        if not locked.has_unpublished_changes():
            raise CannotPublish(NOTHING_TO_PUBLISH)

        previous = locked.latest_version
        version = RubricVersion.objects.create(
            rubric=locked,
            number=(previous.number + 1) if previous is not None else 1,
            band_good_min=locked.band_good_min,
            band_average_min=locked.band_average_min,
            note=note or "",
            published_by=actor,
        )
        RubricVersionComponent.objects.bulk_create(
            RubricVersionComponent(
                version=version,
                key=component.key,
                # Frozen too: an entry retired from the catalogue later would
                # otherwise leave this version explaining itself in raw keys.
                label=catalogue.label_of(component),
                weight=component.weight,
                when_missing=component.when_missing,
                settings=component.settings,
                position=component.position,
            )
            for component in components
        )

        recomputed, overrides_kept = _rescore(locked, components, today=today)
        moved = _moved_keys(components, previous.components.all() if previous is not None else [])

    return version, recomputed, overrides_kept, moved
