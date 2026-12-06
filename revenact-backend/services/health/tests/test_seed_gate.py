"""HR-11: the day this deploys, no score moves.

**This is the test the delivery rests on. Do not weaken it to make it pass.**
If it fails, the feature changed somebody's health score, and the fix is the
code, not the expectation.

The numbers in `PRE_CHANGE` were produced by the *pre-change* scorer —
`services/customers/health.py` as of commit 776ba60, the last state before the
rubric became configurable — run over a book chosen to hit every branch: full
marks, rock bottom, each component unmeasurable in turn, every threshold's
boundary, and the rounding case that once rendered five components summing to
5.5 under a headline of 5.4. They are literals, captured once from that module
and never regenerated from the new code, because a gate computed from the thing
it is gating proves nothing.

The ugly floats are deliberate. `0.011111111111111072` and
`0.050000000000000044` are what the arithmetic actually produced; rounding them
here would hide exactly the drift this file exists to catch.

Three layers, because "nothing moves" has three meanings:

1. the seeded rubric scores identically to the old hard-coded one, breakdown
   row by breakdown row — not just the headline;
2. the migration really produces that rubric, for every tenant, published;
3. the frozen table inside the migration still matches the live catalogue, so
   a seeded tenant and a newly created one cannot diverge.
"""

from decimal import Decimal
from importlib import import_module

from django.test import SimpleTestCase, TestCase

from services.accounts.models import Organisation
from services.customers.health import breakdown_from, score_from
from services.health import catalogue
from services.health.models import Rubric, RubricComponent, RubricVersion

# `import_module` rather than a plain import: the module name starts with a
# digit, so `from ... import 0002_seed_default_rubrics` is a syntax error.
migration = import_module("services.health.migrations.0002_seed_default_rubrics")


# --- Captured from services/customers/health.py at 776ba60 ------------------
# Regenerating these from the current code would make the gate circular.

PRE_CHANGE = {
    "perfect": {
        "inputs": {
            "days_since_touch": 0,
            "ai_pulse_value": 5,
            "active_seats": 100,
            "contracted_seats": 100,
            "primary_product": "Core",
            "additional_products_count": 3,
            "open_ticket_count": 0,
        },
        "score": Decimal("10.0"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 1.0, Decimal("4.0")),
            ("ai_pulse", Decimal("2.0"), 1.0, Decimal("2.0")),
            ("licence_utilization", Decimal("2.0"), 1.0, Decimal("2.0")),
            ("adoption", Decimal("1.5"), 1.0, Decimal("1.5")),
            ("support_tickets", Decimal("0.5"), 1.0, Decimal("0.5")),
        ],
    },
    "rock_bottom": {
        "inputs": {
            "days_since_touch": 90,
            "ai_pulse_value": 1,
            "active_seats": 0,
            "contracted_seats": 100,
            "primary_product": "",
            "additional_products_count": 0,
            "open_ticket_count": 20,
        },
        "score": Decimal("0.0"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 0.0, Decimal("0.0")),
            ("ai_pulse", Decimal("2.0"), 0.0, Decimal("0.0")),
            ("licence_utilization", Decimal("2.0"), 0.0, Decimal("0.0")),
            ("adoption", Decimal("1.5"), 0.0, Decimal("0.0")),
            ("support_tickets", Decimal("0.5"), 0.0, Decimal("0.0")),
        ],
    },
    "the_rounding_case": {
        "inputs": {
            "days_since_touch": 55,
            "ai_pulse_value": 4,
            "active_seats": 790,
            "contracted_seats": 1000,
            "primary_product": "Core",
            "additional_products_count": 0,
            "open_ticket_count": 5,
        },
        "score": Decimal("5.4"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 0.38888888888888884, Decimal("1.5")),
            ("ai_pulse", Decimal("2.0"), 0.75, Decimal("1.5")),
            ("licence_utilization", Decimal("2.0"), 0.79, Decimal("1.6")),
            ("adoption", Decimal("1.5"), 0.25, Decimal("0.4")),
            ("support_tickets", Decimal("0.5"), 0.75, Decimal("0.4")),
        ],
    },
    "middling": {
        "inputs": {
            "days_since_touch": 45,
            "ai_pulse_value": 3,
            "active_seats": 50,
            "contracted_seats": 100,
            "primary_product": "Core",
            "additional_products_count": 1,
            "open_ticket_count": 10,
        },
        "score": Decimal("5.0"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 0.5, Decimal("2.0")),
            ("ai_pulse", Decimal("2.0"), 0.5, Decimal("1.0")),
            ("licence_utilization", Decimal("2.0"), 0.5, Decimal("1.0")),
            ("adoption", Decimal("1.5"), 0.5, Decimal("0.8")),
            ("support_tickets", Decimal("0.5"), 0.5, Decimal("0.2")),
        ],
    },
    "no_seats": {
        "inputs": {
            "days_since_touch": 10,
            "ai_pulse_value": 4,
            "active_seats": None,
            "contracted_seats": None,
            "primary_product": "Core",
            "additional_products_count": 2,
            "open_ticket_count": 3,
        },
        "score": Decimal("8.3"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 0.8888888888888888, Decimal("3.6")),
            ("ai_pulse", Decimal("2.0"), 0.75, Decimal("1.5")),
            ("licence_utilization", Decimal("2.0"), None, Decimal("0.0")),
            ("adoption", Decimal("1.5"), 0.75, Decimal("1.1")),
            ("support_tickets", Decimal("0.5"), 0.85, Decimal("0.4")),
        ],
    },
    "no_pulse": {
        "inputs": {
            "days_since_touch": 10,
            "ai_pulse_value": None,
            "active_seats": 80,
            "contracted_seats": 100,
            "primary_product": "Core",
            "additional_products_count": 2,
            "open_ticket_count": 3,
        },
        "score": Decimal("8.4"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 0.8888888888888888, Decimal("3.6")),
            ("ai_pulse", Decimal("2.0"), None, Decimal("0.0")),
            ("licence_utilization", Decimal("2.0"), 0.8, Decimal("1.6")),
            ("adoption", Decimal("1.5"), 0.75, Decimal("1.1")),
            ("support_tickets", Decimal("0.5"), 0.85, Decimal("0.4")),
        ],
    },
    "no_products": {
        "inputs": {
            "days_since_touch": 30,
            "ai_pulse_value": 2,
            "active_seats": 10,
            "contracted_seats": 100,
            "primary_product": "",
            "additional_products_count": None,
            "open_ticket_count": 1,
        },
        "score": Decimal("4.5"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 0.6666666666666667, Decimal("2.6")),
            ("ai_pulse", Decimal("2.0"), 0.25, Decimal("0.5")),
            ("licence_utilization", Decimal("2.0"), 0.1, Decimal("0.2")),
            ("adoption", Decimal("1.5"), None, Decimal("0.0")),
            ("support_tickets", Decimal("0.5"), 0.95, Decimal("0.5")),
        ],
    },
    "only_touch_and_tickets": {
        "inputs": {
            "days_since_touch": 0,
            "ai_pulse_value": None,
            "active_seats": None,
            "contracted_seats": None,
            "primary_product": "",
            "additional_products_count": None,
            "open_ticket_count": 20,
        },
        "score": Decimal("8.9"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 1.0, Decimal("4.0")),
            ("ai_pulse", Decimal("2.0"), None, Decimal("0.0")),
            ("licence_utilization", Decimal("2.0"), None, Decimal("0.0")),
            ("adoption", Decimal("1.5"), None, Decimal("0.0")),
            ("support_tickets", Decimal("0.5"), 0.0, Decimal("0.0")),
        ],
    },
    "past_every_horizon": {
        "inputs": {
            "days_since_touch": 400,
            "ai_pulse_value": 5,
            "active_seats": 200,
            "contracted_seats": 100,
            "primary_product": "Core",
            "additional_products_count": 99,
            "open_ticket_count": 60,
        },
        "score": Decimal("5.5"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 0.0, Decimal("0.0")),
            ("ai_pulse", Decimal("2.0"), 1.0, Decimal("2.0")),
            ("licence_utilization", Decimal("2.0"), 1.0, Decimal("2.0")),
            ("adoption", Decimal("1.5"), 1.0, Decimal("1.5")),
            ("support_tickets", Decimal("0.5"), 0.0, Decimal("0.0")),
        ],
    },
    "a_recorded_zero": {
        "inputs": {
            "days_since_touch": 89,
            "ai_pulse_value": 1,
            "active_seats": 0,
            "contracted_seats": 1,
            "primary_product": "",
            "additional_products_count": 0,
            "open_ticket_count": 19,
        },
        "score": Decimal("0.1"),
        "breakdown": [
            ("customer_touch", Decimal("4.0"), 0.011111111111111072, Decimal("0.1")),
            ("ai_pulse", Decimal("2.0"), 0.0, Decimal("0.0")),
            ("licence_utilization", Decimal("2.0"), 0.0, Decimal("0.0")),
            ("adoption", Decimal("1.5"), 0.0, Decimal("0.0")),
            ("support_tickets", Decimal("0.5"), 0.050000000000000044, Decimal("0.0")),
        ],
    },
}


def seeded_components():
    """The migration's frozen table, as the scorer reads it."""
    return [
        catalogue.ScoringComponent(key=key, weight=Decimal(weight), settings=settings)
        for key, weight, settings in migration.COMPONENTS
    ]


class ScoringIsUnchangedTests(SimpleTestCase):
    """Layer 1: the seeded rubric scores what the hard-coded one scored."""

    def test_every_score_is_byte_identical(self):
        components = seeded_components()
        for name, expected in PRE_CHANGE.items():
            with self.subTest(customer=name):
                rows = breakdown_from(components, expected["inputs"])
                self.assertEqual(score_from(rows), expected["score"])

    def test_every_breakdown_row_is_byte_identical(self):
        # The headline agreeing is not enough, and this is not a theoretical
        # worry. Changing one seeded weight from 2.0 to 2.1 and running this
        # file fails **this** test for all ten customers but fails the score
        # test for only one of them — because `score_from` rescales by the
        # measured weight, so a uniform change cancels out wherever every
        # component could be measured. The score alone would have waved that
        # through on nine books out of ten while every popover in the product
        # showed different numbers.
        components = seeded_components()
        for name, expected in PRE_CHANGE.items():
            with self.subTest(customer=name):
                rows = breakdown_from(components, expected["inputs"])
                self.assertEqual(
                    [(row.key, row.weight, row.ratio, row.points) for row in rows],
                    expected["breakdown"],
                )

    def test_the_components_come_back_in_the_same_order(self):
        components = seeded_components()
        rows = breakdown_from(components, PRE_CHANGE["perfect"]["inputs"])
        self.assertEqual(
            [row.key for row in rows],
            [key for key, _weight, _ratio, _points in PRE_CHANGE["perfect"]["breakdown"]],
        )

    def test_nothing_is_imputed_so_exclusion_still_rescales(self):
        # The old rubric had no when_missing: an unmeasurable component dropped
        # out and the rest rescaled. The seed must keep that, or `no_seats`
        # above would score 6.6 instead of 8.3.
        components = seeded_components()
        rows = breakdown_from(components, PRE_CHANGE["no_seats"]["inputs"])
        self.assertTrue(all(not row.imputed for row in rows))
        self.assertEqual(score_from(rows), Decimal("8.3"))

    def test_the_bands_are_the_ones_that_were_in_force(self):
        self.assertEqual(migration.BAND_GOOD_MIN, "7.0")
        self.assertEqual(migration.BAND_AVERAGE_MIN, "4.0")


class FrozenTableMatchesCatalogueTests(SimpleTestCase):
    """Layer 3: the migration's frozen copy has not drifted from the live one.

    The migration writes the weights out rather than importing
    `seed_components`, because a data migration must keep meaning what it meant
    the day it ran. The cost of that is a second copy, and this is what keeps
    the two honest: a tenant seeded by the migration and one created from the
    catalogue today get the same scorecard, or this fails naming both sides.
    """

    def test_the_keys_weights_and_settings_all_match(self):
        frozen = [
            (key, Decimal(weight), settings) for key, weight, settings in migration.COMPONENTS
        ]
        live = [
            (key, Decimal(weight), settings)
            for key, weight, settings in catalogue.seed_components(catalogue.ORGANIZATION)
        ]
        self.assertEqual(frozen, live)

    def test_the_frozen_set_still_totals_ten(self):
        total = sum(Decimal(weight) for _key, weight, _settings in migration.COMPONENTS)
        self.assertEqual(total, Decimal("10.0"))

    def test_every_frozen_key_is_still_a_catalogue_entry(self):
        for key, _weight, _settings in migration.COMPONENTS:
            with self.subTest(key=key):
                entry = catalogue.entry_for(key)
                self.assertIsNotNone(entry, f"{key} was retired without updating the seed")
                self.assertTrue(entry.available)
                self.assertTrue(entry.applies(catalogue.ORGANIZATION))


class SeedMigrationTests(TestCase):
    """Layer 2: the migration really produces that rubric, for every tenant.

    The functions are called directly with the live app registry, as
    `accounts/tests` does for 0018: `apps.get_model` behaves the same either
    way, and this tests the function that will actually run rather than a
    reimplementation of it.
    """

    def setUp(self):
        # The migration already ran against the test database, so start from a
        # clean slate and drive it deliberately.
        Rubric.objects.all().delete()
        self.acme = Organisation.objects.create(name="Acme Inc", currency="USD")
        self.globex = Organisation.objects.create(name="Globex", currency="USD")

    def seed(self):
        from django.apps import apps as live_apps

        migration.seed(live_apps, None)

    def test_every_tenant_gets_one(self):
        self.seed()
        self.assertEqual(Rubric.objects.count(), Organisation.objects.count())
        for organisation in (self.acme, self.globex):
            with self.subTest(tenant=organisation.name):
                rubric = Rubric.objects.get(organisation=organisation)
                self.assertEqual(rubric.name, "Revenact default")
                self.assertTrue(rubric.is_default)
                self.assertEqual(rubric.applies_to, Rubric.AppliesTo.ORGANIZATION)

    def test_it_is_published_not_left_a_draft(self):
        # A draft does not resolve, so a tenant left holding one would fall
        # back to the shipped defaults while their settings page described
        # something that was not scoring their book.
        self.seed()
        rubric = Rubric.objects.get(organisation=self.acme)
        self.assertEqual(rubric.status, "published")
        self.assertEqual(rubric.latest_version.number, 1)
        self.assertIsNone(rubric.latest_version.published_by)
        self.assertFalse(rubric.has_unpublished_changes())

    def test_the_working_set_and_the_frozen_copy_agree(self):
        self.seed()
        rubric = Rubric.objects.get(organisation=self.acme)
        working = [(row.key, row.weight, row.settings) for row in rubric.components.all()]
        frozen = [
            (row.key, row.weight, row.settings) for row in rubric.latest_version.components.all()
        ]
        self.assertEqual(working, frozen)
        self.assertEqual(
            [key for key, _w, _s in working], [key for key, _w, _s in migration.COMPONENTS]
        )

    def test_the_bands_are_seven_and_four(self):
        self.seed()
        rubric = Rubric.objects.get(organisation=self.acme)
        self.assertEqual(rubric.band_good_min, Decimal("7.0"))
        self.assertEqual(rubric.band_average_min, Decimal("4.0"))
        self.assertEqual(rubric.latest_version.band_good_min, Decimal("7.0"))

    def test_running_it_twice_does_not_make_a_second_default(self):
        self.seed()
        self.seed()
        self.assertEqual(Rubric.objects.filter(organisation=self.acme).count(), 1)

    def test_a_tenant_that_already_built_its_own_is_left_alone(self):
        mine = Rubric.objects.create(
            organisation=self.acme,
            name="House rules",
            applies_to=Rubric.AppliesTo.ORGANIZATION,
            band_good_min=Decimal("8.0"),
            band_average_min=Decimal("5.0"),
        )
        self.seed()
        self.assertEqual(Rubric.objects.filter(organisation=self.acme).count(), 1)
        mine.refresh_from_db()
        self.assertEqual(mine.name, "House rules")
        self.assertEqual(mine.band_good_min, Decimal("8.0"))

    def test_an_archived_default_does_not_block_seeding(self):
        gone = Rubric.objects.create(
            organisation=self.acme,
            name="Old",
            applies_to=Rubric.AppliesTo.ORGANIZATION,
            is_archived=True,
        )
        self.seed()
        self.assertTrue(
            Rubric.objects.filter(
                organisation=self.acme, name="Revenact default", is_archived=False
            ).exists()
        )
        gone.refresh_from_db()
        self.assertTrue(gone.is_archived)

    def test_it_reverses(self):
        from django.apps import apps as live_apps

        self.seed()
        migration.unseed(live_apps, None)
        self.assertEqual(Rubric.objects.count(), 0)
        self.assertEqual(RubricVersion.objects.count(), 0)

    def test_reversing_leaves_a_rubric_somebody_has_since_republished(self):
        from django.apps import apps as live_apps

        self.seed()
        rubric = Rubric.objects.get(organisation=self.acme)
        RubricComponent.objects.create(rubric=rubric, key="nps", weight=Decimal("1.0"))
        RubricVersion.objects.create(
            rubric=rubric,
            number=2,
            band_good_min=rubric.band_good_min,
            band_average_min=rubric.band_average_min,
        )
        migration.unseed(live_apps, None)
        self.assertTrue(Rubric.objects.filter(pk=rubric.pk).exists())
        self.assertFalse(Rubric.objects.filter(organisation=self.globex).exists())
