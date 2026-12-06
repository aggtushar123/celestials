"""Unit tier: the sentences behind a health drop (services/health/drops.py).
No database: figures in, a reason (or none) out."""

from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from services.health import drops


def D(value):
    return Decimal(str(value))


class HealthReasonTests(SimpleTestCase):
    def reason(self, score, readings, **extra):
        params = {"drop": D(1.5), "window_days": 14, **extra}
        return drops.health_reason(D(score), [D(r) for r in readings], **params)

    def test_a_fall_of_the_drop_against_the_median(self):
        sentence, fall = self.reason(8.0, [9.5, 9.5, 9.9])
        self.assertEqual(sentence, "Health fell from 9.5 to 8.0, against its 14-day median")
        self.assertEqual(fall, D(1.5))
        self.assertEqual(self.reason(8.1, [9.5, 9.5, 9.9]), (None, D(0)))

    def test_a_lower_band_is_a_reason_whatever_the_size(self):
        sentence, fall = self.reason(6.9, [7.0, 7.0, 7.0])
        self.assertEqual(
            sentence, "Health fell from Good (7.0) to Average (6.9), against its 14-day median"
        )
        self.assertEqual(fall, D("0.1"))

    def test_the_bands_are_the_scorecards_own(self):
        # With Good from 8.0 up, 7.9 has left it; on the defaults it has not.
        sentence, _ = self.reason(7.9, [8.0, 8.0, 8.0], good_min=D(8), average_min=D(5))
        self.assertIn("from Good (8.0) to Average (7.9)", sentence)
        self.assertEqual(self.reason(7.9, [8.0, 8.0, 8.0]), (None, D(0)))

    def test_too_few_readings_a_rise_or_no_score_is_no_reason(self):
        self.assertEqual(self.reason(1.0, [9.0, 9.0]), (None, D(0)))
        self.assertEqual(self.reason(9.0, [1.0, 1.0, 1.0]), (None, D(0)))
        self.assertEqual(
            drops.health_reason(None, [D(9)] * 3, drop=D(1), window_days=14), (None, D(0))
        )

    def test_a_volatile_record_is_measured_against_its_own_middle(self):
        # Swings between 4 and 8 every day: 5.0 is ordinary for it.
        self.assertEqual(self.reason(5.0, [4, 8, 4, 8, 4, 8]), (None, D(0)))


class QuietReasonTests(SimpleTestCase):
    def test_the_week_it_goes_quiet_and_no_other(self):
        today = date(2026, 11, 28)

        def quiet(last):
            return drops.quiet_reason(last, today=today, quiet_days=30)

        self.assertIsNone(quiet(None))  # never in contact: nothing went quiet
        self.assertIsNone(quiet(date(2026, 10, 30)))  # 29 days
        self.assertEqual(quiet(date(2026, 10, 29)), "Gone quiet: no contact in 30 days")
        self.assertIsNone(quiet(date(2026, 10, 22)))  # 37 days


class RiskReasonTests(SimpleTestCase):
    def test_one_sentence_per_flag_and_kind_in_a_fixed_order(self):
        flagged = [
            ("ticket", ["p1_ticket"]),
            ("email", ["negative", "cancellation_intent"]),
            ("email", ["cancellation_intent"]),
            ("call", ["champion_left"]),
            ("activity", ["escalation"]),
        ]
        self.assertEqual(
            drops.risk_reasons(flagged),
            [
                "Cancellation language in an email",
                "Their champion may be leaving, from a call",
                "An escalation was logged",
                "A critical ticket is open",
            ],
        )

    def test_a_negative_tone_alone_is_no_reason(self):
        self.assertEqual(drops.risk_reasons([("email", ["negative"])]), [])
        self.assertNotIn("negative", drops.ALERT_FLAGS)
