"""A published version remembers what its components were called.

`RubricVersionComponent.label` is the one thing the frozen copy holds that the
working row does not. Without it, an entry retired from the catalogue would
degrade a year of history to a raw key like `customer_touch`, and renaming a
label would rewrite what an old version said — the opposite of the promise its
weights and thresholds already make.

The backfill matters because `0002` has already frozen a version for every
tenant by the time this runs. Those rows know their key and nothing else, so
the names are written out here, frozen for the same reason `0002`'s weights
are: a data migration has to keep meaning what it meant the day it ran, and
these are the labels as they stood then. `tests/test_seed_gate.py` holds the
table against the live catalogue so the two cannot drift apart in silence.
"""

from django.db import migrations, models

#: key -> label, as the catalogue read on the day this shipped.
LABELS = {
    "customer_touch": "Customer Touch",
    "ai_pulse": "AI Pulse",
    "licence_utilization": "Licence Utilization",
    "adoption": "Aggregate Adoption Score",
    "support_tickets": "Support Tickets Volume",
}


def name_the_frozen_components(apps, schema_editor):
    """Fill in the label for every row frozen before the column existed.

    Only blank ones, and only keys named above: a row whose entry is not in
    this table keeps its blank and falls back to the live catalogue, which is
    exactly what the readers already do for a key they do not recognise.
    """
    RubricVersionComponent = apps.get_model("health", "RubricVersionComponent")
    for key, label in LABELS.items():
        RubricVersionComponent.objects.filter(key=key, label="").update(label=label)


def clear_the_labels(apps, schema_editor):
    """Reverse: the column goes away with `AddField`, so this only has to be
    a no-op that keeps the migration reversible as a pair."""


class Migration(migrations.Migration):
    dependencies = [
        ("health", "0002_seed_default_rubrics"),
    ]

    operations = [
        migrations.AddField(
            model_name="rubricversioncomponent",
            name="label",
            field=models.CharField(blank=True, default="", max_length=120),
        ),
        migrations.RunPython(name_the_frozen_components, clear_the_labels),
    ]
