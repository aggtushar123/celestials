"""Unit tier: what one filed record says as a live health signal
(services/health/live.py `signal_fields`). No database: unsaved instances."""

from datetime import date, datetime
from datetime import timezone as dt_timezone

from django.test import SimpleTestCase

from services.customers.models import Activity, Call, Email, SlackConversation, Ticket
from services.health import live

WHEN = datetime(2026, 11, 22, 10, 30, tzinfo=dt_timezone.utc)


class SignalFieldsTests(SimpleTestCase):
    def test_an_unclassified_email_is_a_touch_with_no_sentiment_yet(self):
        fields = live.signal_fields(Email(sent_at=WHEN))
        self.assertEqual(
            fields,
            {
                "kind": "email",
                "source": "manual",
                "occurred_at": WHEN,
                "sentiment": None,
                "severity": "",
                "risk_flags": [],
            },
        )

    def test_a_classified_negative_email_carries_the_negative_flag(self):
        email = Email(sent_at=WHEN, sentiment="negative", ai_classified_at=WHEN)
        fields = live.signal_fields(email)
        self.assertEqual((fields["sentiment"], fields["risk_flags"]), (-1, [live.NEGATIVE]))

    def test_a_risk_the_classifier_read_is_a_flag_once_classified(self):
        email = Email(sent_at=WHEN, sentiment="negative", ai_risk="cancellation_intent")
        self.assertEqual(live.signal_fields(email)["risk_flags"], [])  # not read yet
        email.ai_classified_at = WHEN
        self.assertEqual(
            live.signal_fields(email)["risk_flags"], [live.NEGATIVE, live.CANCELLATION_INTENT]
        )
        call = Call(occurred_at=WHEN, ai_classified_at=WHEN, ai_risk="champion_left")
        self.assertEqual(live.signal_fields(call)["risk_flags"], [live.CHAMPION_LEFT])

    def test_a_positive_email_reads_plus_one_and_flags_nothing(self):
        email = Email(sent_at=WHEN, sentiment="positive", ai_classified_at=WHEN)
        self.assertEqual(live.signal_fields(email)["sentiment"], 1)
        self.assertEqual(live.signal_fields(email)["risk_flags"], [])

    def test_an_open_critical_ticket_is_a_p1_with_its_severity(self):
        fields = live.signal_fields(
            Ticket(opened_at=date(2026, 11, 22), priority="critical", status="open")
        )
        self.assertEqual(fields["kind"], "ticket")
        self.assertEqual(fields["severity"], "critical")
        self.assertEqual(fields["risk_flags"], [live.P1_TICKET])
        self.assertEqual(fields["occurred_at"].date(), date(2026, 11, 22))

    def test_a_resolved_critical_ticket_is_no_longer_a_p1(self):
        fields = live.signal_fields(
            Ticket(opened_at=date(2026, 11, 22), priority="critical", status="resolved")
        )
        self.assertEqual(fields["risk_flags"], [])

    def test_a_call_with_nothing_to_judge_has_no_sentiment(self):
        call = Call(occurred_at=WHEN, sentiment="neutral", ai_classified_at=WHEN)
        call.not_analysable = True
        self.assertIsNone(live.signal_fields(call)["sentiment"])

    def test_an_escalation_activity_carries_the_escalation_flag(self):
        fields = live.signal_fields(
            Activity(occurred_at=date(2026, 11, 22), type="escalation_triggered")
        )
        self.assertEqual((fields["kind"], fields["risk_flags"]), ("activity", [live.ESCALATION]))

    def test_a_slack_thread_is_a_touch_but_never_a_sentiment(self):
        fields = live.signal_fields(SlackConversation(last_message_at=WHEN))
        self.assertEqual(
            (fields["kind"], fields["source"], fields["sentiment"]), ("message", "slack", None)
        )

    def test_a_model_it_does_not_read_is_none(self):
        from services.customers.models import Note

        self.assertIsNone(live.signal_fields(Note()))
