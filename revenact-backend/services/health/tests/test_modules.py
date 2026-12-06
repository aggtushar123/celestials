"""Unit tier: a health module's definition and arithmetic
(services/health/modules.py). No database: definitions and signal rows in,
a cleaned definition, a value or a ratio out."""

from datetime import date, timedelta
from types import SimpleNamespace

from django.test import SimpleTestCase

from services.health import catalogue, modules

TODAY = date(2026, 11, 29)


def signals(*rows):
    """One signal each, (source, kind, days_ago, sentiment, flags), as the
    daily rollup row it would be alone on its day."""
    return modules.Signals(
        TODAY,
        tuple(
            (
                source,
                kind,
                TODAY - timedelta(days=ago),
                1,
                sentiment or 0,
                0 if sentiment is None else 1,
                dict.fromkeys(flags, 1),
            )
            for source, kind, ago, sentiment, flags in rows
        ),
    )


def definition(**fields):
    base = {
        "name": "Tickets opened",
        "source": "jira",
        "kind": "ticket",
        "measure": "count",
        "window_days": 30,
        "bad_at": 10,
        "good_at": 0,
    }
    return {**base, **fields}


BOOK = signals(
    ("jira", "ticket", 1, -1, ["p1_ticket", "negative"]),
    ("jira", "ticket", 10, 0, []),
    ("jira", "ticket", 40, 1, []),
    ("gmail", "email", 3, 1, []),
    ("gmail", "email", 20, None, ["cancellation_intent"]),
)


class CleanTests(SimpleTestCase):
    def refused(self, message, **fields):
        with self.assertRaisesMessage(ValueError, message):
            modules.clean(definition(**fields))

    def test_a_good_definition_comes_back_canonical(self):
        cleaned = modules.clean(definition(name="  Tickets   opened ", bad_at=10.0))
        self.assertEqual(cleaned, definition())
        self.assertIsInstance(cleaned["bad_at"], int)

    def test_every_part_is_a_closed_choice_or_a_bounded_number(self):
        self.refused("Give the module a name.", name=" ")
        self.refused("Keep the name to 80 characters.", name="x" * 81)
        self.refused("Choose a source from the list.", source="salesforce")
        self.refused("Choose a kind from the list.", kind="tweet")
        self.refused("Choose what to measure from the list.", measure="sum(arr) / 2")
        self.refused("The window must be between 1 and 365.", window_days=366)
        self.refused("The window must be a whole number.", window_days=7.5)
        self.refused("The value that scores 0 must be a number.", bad_at="many")
        self.refused("The value that scores 0 must be between 0 and 1000.", bad_at=-1)
        self.refused("The two values must differ", bad_at=3, good_at=3)
        self.refused("A module has no setting named formula.", formula="1 + 1")

    def test_a_flag_is_for_counting_flagged_signals_and_only_that(self):
        self.refused("Choose which risk flag to count.", measure="flagged")
        self.refused("A risk flag is only for counting flagged signals.", flag="p1_ticket")
        cleaned = modules.clean(definition(measure="flagged", flag="p1_ticket"))
        self.assertEqual(cleaned["flag"], "p1_ticket")

    def test_sentiment_takes_decimals_and_recency_takes_no_window(self):
        cleaned = modules.clean(definition(measure="avg_sentiment", bad_at=-0.5, good_at=0.5))
        self.assertEqual((cleaned["bad_at"], cleaned["good_at"]), (-0.5, 0.5))
        self.refused("between -1 and 1", measure="avg_sentiment", bad_at=-2, good_at=1)
        self.refused(
            "Days since the last one has no window.",
            measure="days_since_last",
            bad_at=45,
            good_at=7,
        )
        recency = definition(measure="days_since_last", bad_at=45, good_at=7)
        del recency["window_days"]
        self.assertNotIn("window_days", modules.clean(recency))


class ValueTests(SimpleTestCase):
    def value(self, **fields):
        return modules.value_of(BOOK, definition(**fields))

    def test_count_is_of_the_source_and_kind_inside_the_window(self):
        self.assertEqual(self.value(), 2)
        self.assertEqual(self.value(window_days=60), 3)
        self.assertEqual(self.value(source="", kind=""), 4)

    def test_flagged_counts_the_ones_carrying_the_flag(self):
        self.assertEqual(self.value(measure="flagged", flag="p1_ticket"), 1)
        self.assertEqual(self.value(measure="flagged", flag="escalation"), 0)

    def test_average_sentiment_is_of_the_classified_ones(self):
        self.assertEqual(self.value(measure="avg_sentiment"), -0.5)
        # One of the two emails has not been read: the mean is of the other.
        self.assertEqual(self.value(measure="avg_sentiment", source="gmail", kind="email"), 1)

    def test_days_since_the_last_one(self):
        self.assertEqual(self.value(measure="days_since_last"), 1)
        self.assertEqual(self.value(measure="days_since_last", source="", kind="email"), 3)
        # Any source, and none of that kind in the horizon: at least the horizon.
        self.assertEqual(self.value(measure="days_since_last", source="", kind="call"), 365)

    def test_a_named_source_with_nothing_in_the_horizon_is_unmeasurable(self):
        self.assertIsNone(self.value(source="zendesk"))
        self.assertIsNone(self.value(source="zendesk", measure="days_since_last"))
        # Any source at all is a real zero, not a gap.
        self.assertEqual(modules.value_of(signals(), definition(source="")), 0)

    def test_nothing_classified_is_no_average(self):
        unread = signals(("jira", "ticket", 1, None, []))
        self.assertIsNone(modules.value_of(unread, definition(measure="avg_sentiment")))


class RatioTests(SimpleTestCase):
    def ratio(self, **fields):
        return modules.ratio({"signals": BOOK}, definition(**fields))

    def test_linear_between_the_two_values_and_clamped_outside(self):
        self.assertEqual(self.ratio(), 0.8)  # 2 of 10, fewer is better
        self.assertEqual(self.ratio(bad_at=1, good_at=0), 0.0)
        self.assertEqual(self.ratio(bad_at=0, good_at=2), 1.0)  # more is better
        self.assertEqual(self.ratio(bad_at=0, good_at=4), 0.5)

    def test_unmeasurable_not_loaded_or_stored_bare_is_none(self):
        self.assertIsNone(self.ratio(source="zendesk"))
        self.assertIsNone(modules.ratio({}, definition()))
        self.assertIsNone(modules.ratio({"signals": BOOK}, {}))


class CatalogueTests(SimpleTestCase):
    def test_every_signal_key_is_the_module_entry(self):
        entry = catalogue.entry_for("signal:jira_ticket_volume")
        self.assertIs(entry, modules.ENTRY)
        self.assertTrue(entry.available and entry.applies(catalogue.ACCOUNT))
        self.assertIsNone(catalogue.entry_for("signals"))
        self.assertEqual(entry.inputs, ("signals",))

    def test_a_module_is_called_what_its_workspace_named_it(self):
        component = SimpleNamespace(key="signal:c1", settings={"name": "Renewal chatter"})
        self.assertEqual(catalogue.label_of(component), "Renewal chatter")
        frozen = SimpleNamespace(key="signal:c1", settings={"name": "New"}, label="Old")
        self.assertEqual(catalogue.label_of(frozen), "Old")
        bare = SimpleNamespace(key="signal:c1", settings={})
        self.assertEqual(catalogue.label_of(bare), "Custom module")

    def test_a_scorecard_with_a_module_asks_for_signals(self):
        components = [
            catalogue.ScoringComponent("ai_pulse", 1),
            catalogue.ScoringComponent("signal:c1", 1, settings=definition()),
        ]
        self.assertEqual(catalogue.inputs_for(components), {"ai_pulse_value", "signals"})

    def test_every_connector_module_is_a_valid_definition_with_a_storable_key(self):
        keys = [preset.key for preset in modules.PRESETS]
        self.assertEqual(len(keys), len(set(keys)))
        for preset in modules.PRESETS:
            self.assertRegex(preset.key, modules.KEY)
            self.assertLessEqual(len(preset.key), 40)
            self.assertEqual(modules.clean(preset.definition), preset.definition)
            self.assertTrue(set(preset.requires) <= set(modules.SOURCES))


class RollupRowTests(SimpleTestCase):
    """A day with several signals is one row: the sums are what count."""

    def test_counts_flags_and_sentiment_add_up_across_rows(self):
        day = TODAY - timedelta(days=2)
        book = modules.Signals(
            TODAY,
            (
                ("jira", "ticket", day, 4, -3, 3, {"p1_ticket": 2}),
                ("jira", "ticket", TODAY, 1, 1, 1, {}),
            ),
        )
        self.assertEqual(modules.value_of(book, definition()), 5)
        flagged = definition(measure="flagged", flag="p1_ticket")
        self.assertEqual(modules.value_of(book, flagged), 2)
        self.assertEqual(modules.value_of(book, definition(measure="avg_sentiment")), -0.5)
        self.assertEqual(modules.value_of(book, definition(measure="days_since_last")), 0)
