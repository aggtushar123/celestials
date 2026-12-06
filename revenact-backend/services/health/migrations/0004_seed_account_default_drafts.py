"""Give every existing tenant a draft Account scorecard to start from.

Delivery 2 introduces a computed Account score where there was none: until now
`Account.health_score` was typed or seeded, never calculated. So unlike
`0002`, which wrote down a rubric tenants were already being scored by, this
creates a rubric **nobody is scored by yet** — and leaves it a draft.

**Nothing moves on deploy** (HR-11). A draft does not resolve, so every
Account keeps the score it has. The numbers move only when an admin publishes,
from Settings > Health scoring, after the preview HR-17 makes mandatory shows
them exactly how.

The component table is frozen here rather than read from
`catalogue.seed_components(ACCOUNT)`, for the reason `0002` gives: a migration
has to keep meaning what it meant the day it ran. `test_seed_gate.py` asserts
the two still agree, so drift fails a test instead of seeding new tenants and
old ones differently.
"""

from django.db import migrations

DEFAULT_NAME = "Revenact default"
ACCOUNT = "account"

#: (key, weight, settings) — the Account default, frozen. Must equal
#: `catalogue.seed_components(ACCOUNT)`; a test says so.
COMPONENTS = (
    ("customer_touch", "4.0", {"horizon_days": 90}),
    ("ai_pulse", "2.0", {}),
    ("support_tickets", "0.5", {"ticket_ceiling": 20}),
    ("csm_pulse", "2.0", {}),
    ("nps", "2.0", {}),
    ("csat", "2.0", {}),
    ("renewal_proximity", "1.0", {"horizon_days": 365}),
)


def seed(apps, schema_editor):
    """One draft Account default per tenant that has not got one."""
    Organisation = apps.get_model("accounts", "Organisation")
    Rubric = apps.get_model("health", "Rubric")
    RubricComponent = apps.get_model("health", "RubricComponent")

    already = set(
        Rubric.objects.filter(
            applies_to=ACCOUNT, segment__isnull=True, is_archived=False
        ).values_list("organisation_id", flat=True)
    )

    for organisation in Organisation.objects.exclude(pk__in=already):
        rubric = Rubric.objects.create(
            organisation=organisation,
            name=DEFAULT_NAME,
            applies_to=ACCOUNT,
            segment=None,
            priority=0,
        )
        RubricComponent.objects.bulk_create(
            RubricComponent(
                rubric=rubric,
                key=key,
                weight=weight,
                when_missing="exclude",
                settings=settings,
                position=position,
            )
            for position, (key, weight, settings) in enumerate(COMPONENTS)
        )


def unseed(apps, schema_editor):
    """Remove the drafts this migration created, and only those.

    A rubric somebody has published since is theirs now — it scores their book
    and may already be named by history — so only a never-published one goes.
    """
    Rubric = apps.get_model("health", "Rubric")
    Rubric.objects.filter(
        name=DEFAULT_NAME,
        applies_to=ACCOUNT,
        segment__isnull=True,
        versions__isnull=True,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("health", "0003_frozen_components_keep_their_label"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
