"""Give every existing tenant the scorecard they already had.

Before this feature, every tenant's health score came from five components at
five fixed weights hard-coded in `services/customers/health.py`. This writes
that rubric down as a real, published `Rubric` so it can be edited — and so
that `services.health.scoring` has something to resolve to.

**Nothing moves on deploy.** The components, weights, thresholds and bands here
are exactly what the hard-coded rubric used, so a tenant seeded by this
migration scores what it scored the day before. `tests/test_seed_gate.py` holds
that against values captured from the pre-change module itself, rather than
against a number somebody remembered.

# Why the weights are written out here rather than imported

`services/health/catalogue.seed_components` is the live source of this set, and
importing it would keep the two from drifting. A data migration must not read a
live module, for the reason `accounts/0005` gives: it has to keep meaning what
it meant the day it ran, and a catalogue that gains an entry or re-weights one
next year would silently make this migration seed something different on a
database created later than on one migrated today.

So the table is frozen here, **and** `test_seed_gate.py` asserts it still
equals `seed_components(ORGANIZATION)`. Drift becomes a failing test naming
both sides rather than two tenants quietly scoring differently — which is what
importing would have hidden and what restating alone would have allowed.
"""

from django.db import migrations

DEFAULT_NAME = "Revenact default"
ORGANIZATION = "organization"

BAND_GOOD_MIN = "7.0"
BAND_AVERAGE_MIN = "4.0"

#: (key, weight, settings) — today's rubric, frozen. Must equal
#: `catalogue.seed_components(ORGANIZATION)`; a test says so.
COMPONENTS = (
    ("customer_touch", "4.0", {"horizon_days": 90}),
    ("ai_pulse", "2.0", {}),
    ("licence_utilization", "2.0", {}),
    ("adoption", "1.5", {"target_products": 4}),
    ("support_tickets", "0.5", {"ticket_ceiling": 20}),
)


def seed(apps, schema_editor):
    """One published default rubric per tenant that has not got one.

    Skips a tenant that already has a non-archived Organization default, so
    re-running this after somebody has built their own is a no-op rather than
    a second default the constraint would refuse.
    """
    Organisation = apps.get_model("accounts", "Organisation")
    Rubric = apps.get_model("health", "Rubric")
    RubricComponent = apps.get_model("health", "RubricComponent")
    RubricVersion = apps.get_model("health", "RubricVersion")
    RubricVersionComponent = apps.get_model("health", "RubricVersionComponent")

    already = set(
        Rubric.objects.filter(
            applies_to=ORGANIZATION, segment__isnull=True, is_archived=False
        ).values_list("organisation_id", flat=True)
    )

    for organisation in Organisation.objects.exclude(pk__in=already):
        rubric = Rubric.objects.create(
            organisation=organisation,
            name=DEFAULT_NAME,
            applies_to=ORGANIZATION,
            segment=None,
            priority=0,
            band_good_min=BAND_GOOD_MIN,
            band_average_min=BAND_AVERAGE_MIN,
        )
        # Published straight away, not left as a draft: a draft does not
        # resolve, so a tenant left holding one would fall back to the shipped
        # defaults and the rubric on their settings page would describe
        # something that was not scoring their book.
        version = RubricVersion.objects.create(
            rubric=rubric,
            number=1,
            band_good_min=BAND_GOOD_MIN,
            band_average_min=BAND_AVERAGE_MIN,
            note="The scorecard Revenact shipped with.",
            # No `published_by`: nobody chose this, it is what they already had.
            published_by=None,
        )
        for position, (key, weight, settings) in enumerate(COMPONENTS):
            shared = {
                "key": key,
                "weight": weight,
                "when_missing": "exclude",
                "settings": settings,
                "position": position,
            }
            RubricComponent.objects.create(rubric=rubric, **shared)
            RubricVersionComponent.objects.create(version=version, **shared)


def unseed(apps, schema_editor):
    """Remove the rubrics this migration created, and only those.

    Identified narrowly — the shipped name, no segment, one version, and that
    version unpublished by any person — so a rubric a tenant has since edited
    or republished is left alone.

    If a `HealthSnapshot` already names one of these versions, `PROTECT` makes
    this fail rather than proceed. That is the right outcome: deleting the
    version would leave a stored score with no explanation, and unwinding this
    feature is not a reason to unexplain a month of history.
    """
    Rubric = apps.get_model("health", "Rubric")

    for rubric in Rubric.objects.filter(
        name=DEFAULT_NAME, applies_to=ORGANIZATION, segment__isnull=True
    ):
        versions = list(rubric.versions.all())
        if len(versions) != 1 or versions[0].number != 1 or versions[0].published_by_id:
            continue
        rubric.delete()


class Migration(migrations.Migration):
    dependencies = [
        ("health", "0001_initial"),
        ("accounts", "0018_admin_gains_manage_health_rubric"),
        # The snapshot column, so `unseed`'s PROTECT reasoning above holds
        # whichever order a fresh database applies these in.
        ("customers", "0066_health_snapshot_names_its_rubric_version"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
