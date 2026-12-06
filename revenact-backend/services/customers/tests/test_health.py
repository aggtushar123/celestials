"""Unit tier: the health rubric's arithmetic in isolation, no DB and no HTTP.

`health.py` runs no queries by design, so everything here is plain values in,
scores out — the model/API wiring is covered in test_models.py and test_views.py.

Two halves. **Today's rubric**, driven through `catalogue.default_components()`,
which is the same five components at the same weights that this module used to
hard-code: every one of those tests is the one that existed before rubrics were
configurable, so a change in maths shows up here as a failure rather than as a
tenant's score moving. Then **what configurability added**: arbitrary weights,
the three `when_missing` policies, moved thresholds, and the rows a stored
rubric can hold that a hard-coded one never could.
"""

from decimal import Decimal

from django.test import SimpleTestCase

from services.customers.health import MAX_SCORE, breakdown_from, score_from
from services.health.catalogue import BY_KEY, ScoringComponent, default_components
from services.health.models import RubricComponent, RubricVersionComponent

TOUCH_HORIZON_DAYS = BY_KEY["customer_touch"].defaults()["horizon_days"]
TICKET_CEILING = BY_KEY["support_tickets"].defaults()["ticket_ceiling"]
ADOPTION_TARGET_PRODUCTS = BY_KEY["adoption"].defaults()["target_products"]

#: Inputs that score full marks on every component, so a test can vary one.
PERFECT = {
    "days_since_touch": 0,
    "ai_pulse_value": 5,
    "active_seats": 100,
    "contracted_seats": 100,
    "primary_product": "Product A",
    "additional_products_count": ADOPTION_TARGET_PRODUCTS - 1,
    "open_ticket_count": 0,
}


def component(breakdown, key):
    return next(c for c in breakdown if c.key == key)


def breakdown(components=None, **overrides):
    """Today's rubric by default; any components when a test supplies them."""
    return breakdown_from(
        default_components() if components is None else components, {**PERFECT, **overrides}
    )


def score(**overrides):
    return score_from(breakdown(**overrides))


def ratio(key, **overrides):
    return component(breakdown(**overrides), key).ratio


def one(key, weight="1.0", **extra):
    return ScoringComponent(key=key, weight=Decimal(weight), **extra)


# --- Today's rubric ---------------------------------------------------------


class WeightTests(SimpleTestCase):
    def test_the_shipped_weights_total_ten(self):
        self.assertEqual(sum(c.weight for c in default_components()), MAX_SCORE)

    def test_customer_touch_carries_the_most(self):
        # The popover's own split, which the rubric was built to match.
        weights = {c.key: c.weight for c in default_components()}
        self.assertEqual(weights["customer_touch"], Decimal("4.0"))
        self.assertEqual(max(weights.values()), weights["customer_touch"])


class CustomerTouchTests(SimpleTestCase):
    def test_decays_linearly_to_the_horizon(self):
        self.assertEqual(ratio("customer_touch", days_since_touch=0), 1.0)
        self.assertAlmostEqual(
            ratio("customer_touch", days_since_touch=TOUCH_HORIZON_DAYS // 2), 0.5, places=2
        )
        self.assertEqual(ratio("customer_touch", days_since_touch=TOUCH_HORIZON_DAYS), 0.0)

    def test_does_not_go_negative_past_the_horizon(self):
        self.assertEqual(ratio("customer_touch", days_since_touch=TOUCH_HORIZON_DAYS * 4), 0.0)

    def test_is_unmeasurable_without_a_date(self):
        self.assertIsNone(ratio("customer_touch", days_since_touch=None))


class AIPulseTests(SimpleTestCase):
    def test_maps_the_scale_onto_zero_to_one(self):
        self.assertEqual(ratio("ai_pulse", ai_pulse_value=5), 1.0)
        self.assertEqual(ratio("ai_pulse", ai_pulse_value=3), 0.5)
        # 1 is the bottom of the scale, so it earns nothing — but it is a real
        # reading, unlike None below.
        self.assertEqual(ratio("ai_pulse", ai_pulse_value=1), 0.0)

    def test_unscored_is_unmeasurable_not_zero(self):
        self.assertIsNone(ratio("ai_pulse", ai_pulse_value=None))


class LicenceUtilizationTests(SimpleTestCase):
    def test_is_the_share_of_contracted_seats_in_use(self):
        self.assertEqual(ratio("licence_utilization", active_seats=50, contracted_seats=100), 0.5)

    def test_over_subscription_is_not_extra_credit(self):
        self.assertEqual(ratio("licence_utilization", active_seats=200, contracted_seats=100), 1.0)

    def test_is_unmeasurable_without_both_figures(self):
        self.assertIsNone(ratio("licence_utilization", contracted_seats=None))
        self.assertIsNone(ratio("licence_utilization", active_seats=None))
        # Zero contracted seats can't be a denominator either.
        self.assertIsNone(ratio("licence_utilization", contracted_seats=0))

    def test_zero_seats_in_use_is_a_real_zero(self):
        self.assertEqual(ratio("licence_utilization", active_seats=0, contracted_seats=100), 0.0)


class AdoptionTests(SimpleTestCase):
    def test_counts_the_primary_product_plus_the_extras(self):
        self.assertEqual(
            ratio("adoption", primary_product="A", additional_products_count=1),
            2 / ADOPTION_TARGET_PRODUCTS,
        )

    def test_caps_at_the_target_breadth(self):
        self.assertEqual(ratio("adoption", primary_product="A", additional_products_count=99), 1.0)

    def test_is_unmeasurable_only_when_neither_field_is_filled_in(self):
        self.assertIsNone(ratio("adoption", primary_product="", additional_products_count=None))
        # A recorded zero really does mean no extra products, so it scores.
        self.assertEqual(ratio("adoption", primary_product="", additional_products_count=0), 0.0)


class SupportTicketTests(SimpleTestCase):
    def test_fewer_open_tickets_scores_higher(self):
        self.assertEqual(ratio("support_tickets", open_ticket_count=0), 1.0)
        self.assertEqual(ratio("support_tickets", open_ticket_count=TICKET_CEILING // 2), 0.5)
        self.assertEqual(ratio("support_tickets", open_ticket_count=TICKET_CEILING), 0.0)

    def test_does_not_go_negative(self):
        self.assertEqual(ratio("support_tickets", open_ticket_count=TICKET_CEILING * 3), 0.0)


class ScoreTests(SimpleTestCase):
    def test_full_marks_everywhere_is_ten(self):
        self.assertEqual(score(), Decimal("10.0"))

    def test_nothing_anywhere_is_zero(self):
        self.assertEqual(
            score(
                days_since_touch=TOUCH_HORIZON_DAYS,
                ai_pulse_value=1,
                active_seats=0,
                primary_product="",
                additional_products_count=0,
                open_ticket_count=TICKET_CEILING,
            ),
            Decimal("0.0"),
        )

    def test_a_component_contributes_its_own_weight(self):
        # AI Pulse is worth 2.0; halving it should cost exactly 1.0.
        self.assertEqual(score(ai_pulse_value=3), Decimal("9.0"))

    def test_customer_touch_moves_the_score_most(self):
        touch = MAX_SCORE - score(days_since_touch=TOUCH_HORIZON_DAYS)
        tickets = MAX_SCORE - score(open_ticket_count=TICKET_CEILING)
        self.assertGreater(touch, tickets)
        self.assertEqual(touch, Decimal("4.0"))
        self.assertEqual(tickets, Decimal("0.5"))

    def test_an_unmeasurable_component_is_excluded_not_scored_zero(self):
        # A customer with no seat figures is not a customer with no seats in
        # use. Dropping the component keeps the rest marked out of what's left,
        # so the score stays 10 rather than falling to 8.
        self.assertEqual(score(contracted_seats=None), Decimal("10.0"))

    def test_rescales_to_the_weight_actually_measured(self):
        # Only Customer Touch (4.0) and Support Tickets (0.5) are measurable;
        # touch is perfect and tickets are at the floor, so the score is
        # 10 * 4.0 / 4.5.
        result = score(
            ai_pulse_value=None,
            contracted_seats=None,
            primary_product="",
            additional_products_count=None,
            open_ticket_count=TICKET_CEILING,
        )
        self.assertEqual(result, Decimal("8.9"))

    def test_is_none_when_nothing_can_be_measured(self):
        self.assertIsNone(
            score(
                days_since_touch=None,
                ai_pulse_value=None,
                contracted_seats=None,
                primary_product="",
                additional_products_count=None,
                open_ticket_count=None,
            )
        )


class BreakdownShapeTests(SimpleTestCase):
    def test_returns_every_component_in_the_rubrics_own_order(self):
        self.assertEqual([c.key for c in breakdown()], [c.key for c in default_components()])

    def test_points_are_out_of_the_components_own_weight(self):
        rows = breakdown(ai_pulse_value=3)
        self.assertEqual(component(rows, "ai_pulse").points, Decimal("1.0"))
        self.assertEqual(component(rows, "ai_pulse").weight, Decimal("2.0"))

    def test_an_unavailable_component_reports_no_points_and_says_so(self):
        licence = component(breakdown(contracted_seats=None), "licence_utilization")
        self.assertFalse(licence.available)
        self.assertEqual(licence.points, Decimal("0.0"))

    def test_labels_come_from_the_catalogue(self):
        self.assertEqual(component(breakdown(), "customer_touch").label, "Customer Touch")

    def test_nothing_is_imputed_under_the_shipped_defaults(self):
        # They all ship as `exclude`, which is what today's behaviour is.
        self.assertFalse(any(c.imputed for c in breakdown(ai_pulse_value=None)))

    def test_the_points_of_a_fully_measured_breakdown_sum_to_its_score(self):
        # The property the old popover could never have: the parts add up to
        # the total, because the total is computed from the parts.
        rows = breakdown(ai_pulse_value=4, open_ticket_count=5, active_seats=80)
        self.assertEqual(sum(c.points for c in rows), score_from(rows))

    def test_points_still_sum_when_every_component_rounds_up(self):
        # Regression: this exact customer rendered five components summing to
        # 5.5 under a headline of 5.4, because each was rounded on its own.
        rows = breakdown(
            days_since_touch=55,
            ai_pulse_value=4,
            active_seats=790,
            contracted_seats=1000,
            primary_product="Product A",
            additional_products_count=0,
            open_ticket_count=5,
        )
        self.assertEqual(sum(c.points for c in rows), score_from(rows))

    def test_points_sum_across_a_wide_sweep_of_inputs(self):
        # Rounding drift only shows up on particular combinations, so sweep
        # rather than trust a handful of hand-picked cases.
        for touch in range(0, 91, 7):
            for seats in range(0, 101, 11):
                for tickets in range(0, 21, 3):
                    rows = breakdown(
                        days_since_touch=touch,
                        ai_pulse_value=(touch % 5) + 1,
                        active_seats=seats,
                        contracted_seats=100,
                        primary_product="Product A",
                        additional_products_count=seats % 4,
                        open_ticket_count=tickets,
                    )
                    self.assertEqual(
                        sum(c.points for c in rows),
                        score_from(rows),
                        msg=f"touch={touch} seats={seats} tickets={tickets}",
                    )

    def test_an_unmeasured_component_makes_the_score_exceed_the_visible_points(self):
        # Deliberate, not drift: the score is marked out of the weight that
        # could be measured, so the rows on screen total less than the headline.
        rows = breakdown(contracted_seats=None)
        self.assertEqual(sum(c.points for c in rows), Decimal("8.0"))
        self.assertEqual(score_from(rows), Decimal("10.0"))


# --- What configurability added ---------------------------------------------


class ArbitraryWeightTests(SimpleTestCase):
    """HR-4: weights are relative and no total is required."""

    def test_weights_that_total_three_still_score_out_of_ten(self):
        rows = breakdown([one("customer_touch"), one("ai_pulse"), one("support_tickets")])
        self.assertEqual(score_from(rows), MAX_SCORE)

    def test_only_the_proportions_matter(self):
        small = breakdown([one("customer_touch", "3.0"), one("ai_pulse", "7.0")], ai_pulse_value=1)
        large = breakdown(
            [one("customer_touch", "30.0"), one("ai_pulse", "70.0")], ai_pulse_value=1
        )
        self.assertEqual(score_from(small), Decimal("3.0"))
        self.assertEqual(score_from(large), score_from(small))

    def test_a_single_component_is_scored_out_of_itself(self):
        # Weight 0.5, ratio 0.5: the score is 10 * 0.5 * 0.5 / 0.5, not 0.25.
        rows = breakdown([one("ai_pulse", "0.5")], ai_pulse_value=3)
        self.assertEqual(score_from(rows), Decimal("5.0"))

    def test_a_fractional_weight_does_not_round_a_component_away(self):
        rows = breakdown([one("ai_pulse", "0.01"), one("customer_touch", "0.01")])
        self.assertEqual(score_from(rows), MAX_SCORE)

    def test_an_empty_rubric_scores_nothing_rather_than_dividing_by_zero(self):
        rows = breakdown([])
        self.assertEqual(rows, [])
        self.assertIsNone(score_from(rows))


class WhenMissingTests(SimpleTestCase):
    """HR-5: the rubric decides what no data means, not the component."""

    def rows(self, policy):
        return breakdown(
            [one("customer_touch", "1.0"), one("ai_pulse", "1.0", when_missing=policy)],
            ai_pulse_value=None,
        )

    def test_exclude_drops_it_from_both_sides(self):
        rows = self.rows("exclude")
        pulse = component(rows, "ai_pulse")
        self.assertIsNone(pulse.ratio)
        self.assertFalse(pulse.available)
        self.assertFalse(pulse.imputed)
        # Marked out of Customer Touch alone, which is perfect.
        self.assertEqual(score_from(rows), MAX_SCORE)

    def test_zero_counts_it_as_measured_and_worth_nothing(self):
        rows = self.rows("zero")
        pulse = component(rows, "ai_pulse")
        self.assertEqual(pulse.ratio, 0.0)
        self.assertTrue(pulse.available)
        self.assertTrue(pulse.imputed)
        # In the denominator now, so a perfect touch is halved.
        self.assertEqual(score_from(rows), Decimal("5.0"))

    def test_neutral_counts_it_as_measured_and_half(self):
        rows = self.rows("neutral")
        pulse = component(rows, "ai_pulse")
        self.assertEqual(pulse.ratio, 0.5)
        self.assertTrue(pulse.available)
        self.assertTrue(pulse.imputed)
        self.assertEqual(score_from(rows), Decimal("7.5"))

    def test_a_policy_only_applies_when_there_is_no_reading(self):
        rows = breakdown([one("ai_pulse", when_missing="zero")], ai_pulse_value=5)
        self.assertEqual(component(rows, "ai_pulse").ratio, 1.0)
        self.assertFalse(component(rows, "ai_pulse").imputed)

    def test_an_unrecognised_policy_falls_back_to_excluding(self):
        rows = breakdown([one("ai_pulse", when_missing="shrug")], ai_pulse_value=None)
        self.assertIsNone(component(rows, "ai_pulse").ratio)


class SettingsTests(SimpleTestCase):
    """Thresholds come from the stored component, defaults from the entry."""

    def test_a_moved_horizon_changes_the_ratio(self):
        rows = breakdown(
            [one("customer_touch", settings={"horizon_days": 30})], days_since_touch=15
        )
        self.assertAlmostEqual(component(rows, "customer_touch").ratio, 0.5, places=6)

    def test_an_absent_setting_uses_the_entrys_default(self):
        rows = breakdown([one("customer_touch")], days_since_touch=TOUCH_HORIZON_DAYS // 2)
        self.assertAlmostEqual(component(rows, "customer_touch").ratio, 0.5, places=2)

    def test_a_partial_settings_dict_is_filled_in_rather_than_failing(self):
        # A row stored before a second threshold existed must still score.
        rows = breakdown([one("support_tickets", settings={})], open_ticket_count=TICKET_CEILING)
        self.assertEqual(component(rows, "support_tickets").ratio, 0.0)

    def test_a_moved_ticket_ceiling_changes_the_ratio(self):
        rows = breakdown(
            [one("support_tickets", settings={"ticket_ceiling": 4})], open_ticket_count=2
        )
        self.assertEqual(component(rows, "support_tickets").ratio, 0.5)


class StoredRowTests(SimpleTestCase):
    """Rows a configured rubric can hold that a hard-coded one never could.

    `SimpleTestCase` forbids database access, so these double as the named
    proof of the query-free invariant: the model instances below are unsaved
    and scoring them touches nothing.
    """

    def test_a_published_versions_rows_score_without_a_query(self):
        rows = breakdown(
            [
                RubricVersionComponent(key="customer_touch", weight=Decimal("4.0")),
                RubricVersionComponent(key="ai_pulse", weight=Decimal("2.0")),
            ]
        )
        self.assertEqual(score_from(rows), MAX_SCORE)

    def test_the_working_definitions_rows_score_the_same_way(self):
        # What Preview needs: the draft, not a published version.
        rows = breakdown(
            [
                RubricComponent(key="customer_touch", weight=Decimal("4.0")),
                RubricComponent(key="ai_pulse", weight=Decimal("2.0")),
            ]
        )
        self.assertEqual(score_from(rows), MAX_SCORE)

    def test_a_retired_key_is_unmeasurable_rather_than_fatal(self):
        rows = breakdown([one("customer_touch"), one("something_we_dropped")])
        retired = component(rows, "something_we_dropped")
        self.assertIsNone(retired.ratio)
        self.assertEqual(retired.points, Decimal("0.0"))
        # Labelled by its key, since there is no entry left to name it.
        self.assertEqual(retired.label, "something_we_dropped")
        self.assertEqual(score_from(rows), MAX_SCORE)

    def test_a_retired_key_is_excluded_whatever_its_policy_says(self):
        # Counting it as zero or neutral would invent a number for a component
        # nobody can compute any more.
        for policy in ("zero", "neutral"):
            with self.subTest(policy=policy):
                rows = breakdown([one("gone", when_missing=policy)])
                self.assertIsNone(component(rows, "gone").ratio)

    def test_an_unavailable_entry_is_skipped_rather_than_raising(self):
        # `ces` raises when called on purpose (spec 13.1). A stored row must
        # not turn that trip-wire into a nightly job that dies per tenant.
        rows = breakdown([one("customer_touch"), one("ces")])
        self.assertIsNone(component(rows, "ces").ratio)
        self.assertEqual(score_from(rows), MAX_SCORE)
