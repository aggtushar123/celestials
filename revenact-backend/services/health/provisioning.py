"""The scorecard a brand-new tenant starts with.

`migrations/0002` gives every tenant that existed on deploy a published
"Alfred default". A tenant that signs up **afterwards** would otherwise have
none at all: their scores would still be right — `scoring.scored_rows` falls
back to the catalogue's shipped defaults — but their Settings > Health scoring
page would open on an empty list, and the first thing they would have to do is
assemble from scratch the scorecard the product was already using on them.

So this is the same set, built the same way, for the other half of the
population. The same goes for the draft Account default `migrations/0004`
gives every existing tenant. `Organisation.ensure_system_roles` is the pattern and the reason
it sits here rather than in a signal: idempotent, callable any number of times,
and called from the one place that makes a new tenant.

Unlike the migration, this **does** read `catalogue.seed_components`. A
migration must keep meaning what it meant the day it ran; this runs now, for a
tenant starting now, and the right answer for them is today's catalogue. That
the two agree is what `test_seed_gate.FrozenTableMatchesCatalogueTests` holds.
"""

from . import catalogue
from .models import Rubric, RubricComponent, RubricVersion, RubricVersionComponent

DEFAULT_NAME = "Alfred default"
SHIPPED_NOTE = "The scorecard Alfred shipped with."


def ensure_default_rubric(organisation, *, applies_to=catalogue.ORGANIZATION):
    """This tenant's default scorecard for one record type, created if absent.

    Returns the rubric. Safe to call repeatedly: a tenant that already has a
    live default for this record type gets theirs back untouched, including one
    they have since edited beyond recognition.

    The Organization default is published at once, because it is what already
    scored the tenant. **The Account default is left a draft**: nothing computed
    an Account's health before, so publishing it here would move every stored
    Account score with nobody having previewed it. An admin publishes it from
    Settings, after the preview HR-17 makes mandatory.
    """
    existing = Rubric.objects.filter(
        organisation=organisation,
        applies_to=applies_to,
        segment__isnull=True,
        is_archived=False,
    ).first()
    if existing is not None:
        return existing

    rubric = Rubric.objects.create(
        organisation=organisation,
        name=DEFAULT_NAME,
        applies_to=applies_to,
        segment=None,
        priority=0,
    )
    seeded = catalogue.seed_components(applies_to)
    if applies_to == catalogue.ACCOUNT:
        RubricComponent.objects.bulk_create(
            RubricComponent(
                rubric=rubric,
                key=key,
                weight=weight,
                settings=settings,
                when_missing="exclude",
                position=position,
            )
            for position, (key, weight, settings) in enumerate(seeded)
        )
        return rubric

    # Published, not left a draft: a draft does not resolve, so the tenant
    # would be scored by the shipped defaults while their settings page
    # described a scorecard that was not scoring their book.
    version = RubricVersion.objects.create(
        rubric=rubric,
        number=1,
        band_good_min=rubric.band_good_min,
        band_average_min=rubric.band_average_min,
        note=SHIPPED_NOTE,
        # No `published_by`: nobody chose this one.
        published_by=None,
    )
    for position, (key, weight, settings) in enumerate(seeded):
        shared = {
            "key": key,
            "weight": weight,
            "settings": settings,
            "when_missing": "exclude",
            "position": position,
        }
        RubricComponent.objects.create(rubric=rubric, **shared)
        RubricVersionComponent.objects.create(
            version=version, label=catalogue.label_of_key(key), **shared
        )
    return rubric
