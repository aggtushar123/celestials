"""The catalogue, and the promise that the five ported entries did not drift.

No database and no Django models are touched here, so `SimpleTestCase`. The
most important class in the file is `PortedEntriesMatchTodayTests`, which makes
HR-11 ("no score moves on deploy") something proved rather than hoped.

**It used to call the old private functions in `services/customers/health.py`
and compare.** Task 5 deleted those functions — the catalogue is the rubric
now — so the tables below are the values those functions returned, captured
from `HEAD:services/customers/health.py` at full float precision before the
deletion. That is the stronger test of the two: two live code paths can drift
together, and a frozen table cannot drift at all. The awkward literals
(`0.011111111111111072`, `0.050000000000000044`) are deliberate — they are what
the floating-point arithmetic actually produced, and rounding them here would
hide exactly the kind of change this class exists to catch.
"""

from decimal import Decimal

from django.test import SimpleTestCase

from services.health import catalogue

# --- What the rubric returned before it was configurable --------------------
# Captured from HEAD:services/customers/health.py (commit 83e76ee's parent).
# Do not regenerate these from the catalogue; that would make the test circular.

CUSTOMER_TOUCH = {
    0: 1.0,
    1: 0.9888888888888889,
    30: 0.6666666666666667,
    45: 0.5,
    89: 0.011111111111111072,
    90: 0.0,
    91: 0.0,
    400: 0.0,
}
AI_PULSE = {1: 0.0, 2: 0.25, 3: 0.5, 4: 0.75, 5: 1.0}
LICENCE = {
    (0, 10): 0.0,
    (5, 10): 0.5,
    (10, 10): 1.0,
    (12, 10): 1.0,
    (3, 0): None,
    (None, 10): None,
}
ADOPTION = {
    (None, None): None,
    ("Core", None): 0.25,
    ("Core", 0): 0.25,
    ("Core", 2): 0.75,
    (None, 3): 0.75,
    ("Core", 9): 1.0,
}
SUPPORT_TICKETS = {
    0: 1.0,
    1: 0.95,
    10: 0.5,
    19: 0.050000000000000044,
    20: 0.0,
    21: 0.0,
    100: 0.0,
}


def ratio_of(key, inputs, **overrides):
    """One entry's ratio, with its own settings defaults unless overridden."""
    entry = catalogue.BY_KEY[key]
    settings = {**entry.defaults(), **overrides}
    return entry.ratio(inputs, settings)


class PortedEntriesMatchTodayTests(SimpleTestCase):
    """The five that exist today score exactly what they scored before."""

    def test_customer_touch_matches(self):
        for days, expected in CUSTOMER_TOUCH.items():
            with self.subTest(days=days):
                self.assertEqual(ratio_of("customer_touch", {"days_since_touch": days}), expected)

    def test_ai_pulse_matches(self):
        for value, expected in AI_PULSE.items():
            with self.subTest(value=value):
                self.assertEqual(ratio_of("ai_pulse", {"ai_pulse_value": value}), expected)

    def test_licence_utilization_matches(self):
        for (active, contracted), expected in LICENCE.items():
            with self.subTest(active=active, contracted=contracted):
                self.assertEqual(
                    ratio_of(
                        "licence_utilization",
                        {"active_seats": active, "contracted_seats": contracted},
                    ),
                    expected,
                )

    def test_adoption_matches(self):
        for (primary, additional), expected in ADOPTION.items():
            with self.subTest(primary=primary, additional=additional):
                self.assertEqual(
                    ratio_of(
                        "adoption",
                        {"primary_product": primary, "additional_products_count": additional},
                    ),
                    expected,
                )

    def test_support_tickets_matches(self):
        for count, expected in SUPPORT_TICKETS.items():
            with self.subTest(count=count):
                self.assertEqual(
                    ratio_of("support_tickets", {"open_ticket_count": count}), expected
                )

    def test_the_thresholds_are_still_the_ones_those_values_came_from(self):
        # The tables above were produced at horizon 90, ceiling 20, target 4.
        # A changed default would make them a test of nothing.
        self.assertEqual(catalogue.BY_KEY["customer_touch"].defaults()["horizon_days"], 90)
        self.assertEqual(catalogue.BY_KEY["support_tickets"].defaults()["ticket_ceiling"], 20)
        self.assertEqual(catalogue.BY_KEY["adoption"].defaults()["target_products"], 4)

    def test_the_default_set_still_totals_ten(self):
        """The weights an Organization rubric is seeded with are today's."""
        total = sum(weight for _, weight, _ in catalogue.seed_components(catalogue.ORGANIZATION))
        self.assertEqual(total, Decimal("10.0"))

    def test_the_default_set_is_the_five_that_exist_today(self):
        keys = [key for key, _, _ in catalogue.seed_components(catalogue.ORGANIZATION)]
        self.assertEqual(
            keys,
            [
                "customer_touch",
                "ai_pulse",
                "licence_utilization",
                "adoption",
                "support_tickets",
            ],
        )


class UnmeasurableTests(SimpleTestCase):
    """Nothing to measure is None, which is not the same as zero."""

    def test_every_entry_returns_none_for_empty_inputs(self):
        for entry in catalogue.CATALOGUE:
            if not entry.available:
                continue
            with self.subTest(key=entry.key):
                self.assertIsNone(entry.ratio({}, entry.defaults()))

    def test_a_recorded_zero_is_not_unmeasurable(self):
        self.assertEqual(ratio_of("support_tickets", {"open_ticket_count": 0}), 1.0)
        self.assertEqual(
            ratio_of("adoption", {"primary_product": None, "additional_products_count": 0}), 0.0
        )


class ClampingTests(SimpleTestCase):
    def test_ratios_stay_inside_zero_and_one(self):
        self.assertEqual(ratio_of("customer_touch", {"days_since_touch": 10_000}), 0.0)
        self.assertEqual(
            ratio_of("licence_utilization", {"active_seats": 99, "contracted_seats": 10}), 1.0
        )
        self.assertEqual(ratio_of("support_tickets", {"open_ticket_count": 10_000}), 0.0)
        self.assertEqual(ratio_of("renewal_proximity", {"days_to_renewal": -40}), 0.0)
        self.assertEqual(ratio_of("renewal_proximity", {"days_to_renewal": 10_000}), 1.0)


class NewEntryTests(SimpleTestCase):
    def test_nps_spans_minus_one_hundred_to_one_hundred(self):
        self.assertEqual(ratio_of("nps", {"nps_score": -100}), 0.0)
        self.assertEqual(ratio_of("nps", {"nps_score": 0}), 0.5)
        self.assertEqual(ratio_of("nps", {"nps_score": 100}), 1.0)

    def test_csat_is_a_percentage(self):
        self.assertEqual(ratio_of("csat", {"csat_score": Decimal("0")}), 0.0)
        self.assertEqual(ratio_of("csat", {"csat_score": Decimal("72.5")}), 0.725)
        self.assertEqual(ratio_of("csat", {"csat_score": Decimal("100")}), 1.0)

    def test_csm_pulse_shares_the_ai_pulse_scale(self):
        for value in (1, 3, 5):
            with self.subTest(value=value):
                self.assertEqual(
                    ratio_of("csm_pulse", {"csm_pulse_score": value}),
                    ratio_of("ai_pulse", {"ai_pulse_value": value}),
                )

    def test_renewal_proximity_honours_its_horizon(self):
        self.assertEqual(
            ratio_of("renewal_proximity", {"days_to_renewal": 180}, horizon_days=360), 0.5
        )


class CesTests(SimpleTestCase):
    """CES ships visible and unusable until its polarity is settled."""

    def test_ces_is_unavailable_and_says_why(self):
        entry = catalogue.BY_KEY["ces"]
        self.assertFalse(entry.available)
        self.assertTrue(entry.unavailable_reason)

    def test_ces_is_not_in_the_seeded_set(self):
        keys = [key for key, _, _ in catalogue.seed_components(catalogue.ORGANIZATION)]
        self.assertNotIn("ces", keys)

    def test_scoring_ces_raises_rather_than_guessing(self):
        entry = catalogue.BY_KEY["ces"]
        with self.assertRaises(NotImplementedError):
            entry.ratio({"ces_percentage": Decimal("50")}, {})


class AppliesToTests(SimpleTestCase):
    def test_entries_needing_organization_only_fields_are_organization_only(self):
        for key in ("licence_utilization", "adoption", "ces"):
            with self.subTest(key=key):
                self.assertEqual(catalogue.BY_KEY[key].applies_to, (catalogue.ORGANIZATION,))

    def test_accounts_get_the_entries_whose_fields_they_carry(self):
        keys = {entry.key for entry in catalogue.entries_for(catalogue.ACCOUNT)}
        self.assertEqual(
            keys,
            {
                "customer_touch",
                "ai_pulse",
                "support_tickets",
                "csm_pulse",
                "nps",
                "csat",
                "renewal_proximity",
            },
        )

    def test_every_entry_applies_to_something_known(self):
        for entry in catalogue.CATALOGUE:
            with self.subTest(key=entry.key):
                self.assertTrue(entry.applies_to)
                for record_type in entry.applies_to:
                    self.assertIn(record_type, catalogue.RECORD_TYPES)


class SettingFieldTests(SimpleTestCase):
    def setUp(self):
        self.field = catalogue.SettingField("horizon_days", "Days to zero", 90, 7, 730)

    def test_a_value_inside_the_bounds_is_kept(self):
        self.assertEqual(self.field.clean(120), 120)

    def test_the_bounds_are_inclusive(self):
        self.assertEqual(self.field.clean(7), 7)
        self.assertEqual(self.field.clean(730), 730)

    def test_a_value_outside_the_bounds_is_refused(self):
        for value in (6, 731, 0, -1):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.field.clean(value)

    def test_a_boolean_is_not_a_whole_number(self):
        # isinstance(True, int) is True, so this needs its own guard.
        with self.assertRaises(ValueError):
            self.field.clean(True)

    def test_text_and_floats_are_refused(self):
        for value in ("90", 90.5, None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.field.clean(value)


class CleanSettingsTests(SimpleTestCase):
    def test_missing_settings_fall_back_to_their_defaults(self):
        entry = catalogue.BY_KEY["customer_touch"]
        self.assertEqual(entry.clean_settings({}), {"horizon_days": 90})

    def test_a_supplied_setting_is_validated(self):
        entry = catalogue.BY_KEY["customer_touch"]
        self.assertEqual(entry.clean_settings({"horizon_days": 30}), {"horizon_days": 30})
        with self.assertRaises(ValueError):
            entry.clean_settings({"horizon_days": 5000})

    def test_an_unknown_setting_is_refused_rather_than_ignored(self):
        entry = catalogue.BY_KEY["customer_touch"]
        with self.assertRaises(ValueError):
            entry.clean_settings({"horizen_days": 30})

    def test_an_entry_with_no_settings_takes_none(self):
        entry = catalogue.BY_KEY["ai_pulse"]
        self.assertEqual(entry.clean_settings({}), {})
        with self.assertRaises(ValueError):
            entry.clean_settings({"anything": 1})


class LookupTests(SimpleTestCase):
    def test_an_unknown_key_is_none_rather_than_an_error(self):
        self.assertIsNone(catalogue.entry_for("nope"))

    def test_keys_are_unique(self):
        keys = [entry.key for entry in catalogue.CATALOGUE]
        self.assertEqual(len(keys), len(set(keys)))

    def test_entries_for_keeps_catalogue_order(self):
        entries = catalogue.entries_for(catalogue.ORGANIZATION)
        order = [
            entry.key for entry in catalogue.CATALOGUE if entry.applies(catalogue.ORGANIZATION)
        ]
        self.assertEqual([entry.key for entry in entries], order)
