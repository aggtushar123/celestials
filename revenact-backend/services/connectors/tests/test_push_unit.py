"""Unit tier: the pieces of "a source tells us something changed" that need
no database (live health spec, delivery 4): proving a push, when the poll is
still due, and reading one inbound signal."""

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from django.test import SimpleTestCase

from services.connectors import push
from services.connectors.models import Connector
from services.connectors.providers.webhook import parse_signal
from services.health import live

SECRET = "s3cret-push-token"
BODY = b'{"webhookEvent": "jira:issue_updated"}'
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def request(**headers):
    return SimpleNamespace(headers=headers)


def signed(body=BODY, secret=SECRET):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class AuthenticTests(SimpleTestCase):
    def proves(self, **headers):
        return push.authentic(request(**headers), BODY, SECRET)

    def test_a_bearer_token_or_our_own_header(self):
        self.assertTrue(self.proves(Authorization=f"Bearer {SECRET}"))
        self.assertTrue(self.proves(Authorization=f"bearer {SECRET}"))
        self.assertTrue(self.proves(**{"X-Alfred-Token": SECRET}))
        self.assertTrue(self.proves(**{"X-Revenact-Token": SECRET}))

    def test_a_signature_of_the_body_as_jira_sends_it(self):
        self.assertTrue(self.proves(**{"X-Hub-Signature": f"sha256={signed()}"}))
        self.assertTrue(self.proves(**{"X-Alfred-Signature": signed()}))
        self.assertTrue(self.proves(**{"X-Hub-Signature": signed().upper()}))

    def test_anything_else_is_refused(self):
        self.assertFalse(self.proves())
        self.assertFalse(self.proves(Authorization="Bearer wrong"))
        self.assertFalse(self.proves(Authorization=f"Basic {SECRET}"))
        self.assertFalse(self.proves(**{"X-Alfred-Token": SECRET + "x"}))
        self.assertFalse(self.proves(**{"X-Hub-Signature": f"sha256={signed(b'other body')}"}))
        self.assertFalse(self.proves(**{"X-Hub-Signature": f"sha256={signed(secret='other')}"}))

    def test_a_connector_with_no_secret_proves_nothing(self):
        self.assertFalse(push.authentic(request(Authorization="Bearer "), BODY, ""))
        self.assertFalse(push.authentic(request(**{"X-Alfred-Token": ""}), BODY, ""))


class DueTests(SimpleTestCase):
    def connector(self, **fields):
        base = {"push_enabled": True, "last_push_at": NOW, "last_synced_at": NOW}
        return Connector(provider="jira", **{**base, **fields})

    def test_a_source_without_push_is_polled_every_pass(self):
        self.assertTrue(push.due(self.connector(push_enabled=False), NOW))

    def test_a_push_fed_source_is_polled_only_as_the_safety_net(self):
        self.assertFalse(push.due(self.connector(), NOW + timedelta(minutes=54)))
        self.assertTrue(push.due(self.connector(), NOW + timedelta(minutes=56)))

    def test_pushes_that_stopped_arriving_bring_the_poll_back(self):
        stale = self.connector(last_push_at=NOW - timedelta(hours=25))
        self.assertTrue(push.due(stale, NOW + timedelta(minutes=1)))
        self.assertTrue(push.due(self.connector(last_push_at=None), NOW))

    def test_a_push_nobody_acted_on_is_due_at_once(self):
        self.assertTrue(push.due(self.connector(sync_requested_at=NOW), NOW))

    def test_only_the_three_ticket_sources_can_push(self):
        for provider, can in (("jira", True), ("zendesk", True), ("freshdesk", True)):
            self.assertEqual(push.supported(Connector(provider=provider)), can)
        for provider in ("webhook", "slack", "gmail"):
            self.assertFalse(push.supported(Connector(provider=provider)))


class ParseSignalTests(SimpleTestCase):
    def parse(self, **fields):
        base = {"external_id": "evt-1", "kind": "usage", "customer_email": "Sam@PizzaHut.com"}
        return parse_signal(
            {**base, **fields}, kinds=live.INBOUND_KINDS, flags=live.RISK_FLAGS, now=NOW
        )

    def refused(self, message, **fields):
        with self.assertRaisesMessage(ValueError, message):
            self.parse(**fields)

    def test_the_least_a_signal_needs(self):
        signal = self.parse()
        self.assertEqual(
            (signal.external_id, signal.kind, signal.requester_email, signal.occurred_at),
            ("evt-1", "usage", "sam@pizzahut.com", NOW),
        )
        self.assertEqual((signal.sentiment, signal.severity, signal.risk_flags), (None, "", ()))

    def test_everything_it_may_carry(self):
        signal = self.parse(
            occurred_at="2026-11-28T09:30:00Z",
            sentiment="Negative",
            severity="High",
            risk_flags=["escalation", "escalation", "p1_ticket"],
        )
        self.assertEqual(signal.occurred_at, datetime(2026, 11, 28, 9, 30, tzinfo=timezone.utc))
        self.assertEqual((signal.sentiment, signal.severity), (-1, "high"))
        self.assertEqual(signal.risk_flags, ("escalation", "p1_ticket"))
        self.assertEqual(self.parse(sentiment=1).sentiment, 1)

    def test_no_text_is_ever_read(self):
        signal = self.parse(title="They are furious", body="Cancel us", note="x")
        self.assertNotIn("furious", repr(signal))
        self.assertNotIn("Cancel", repr(signal))

    def test_each_part_is_a_closed_choice(self):
        with self.assertRaisesMessage(ValueError, "each signal must be an object"):
            parse_signal("evt-1", kinds=live.INBOUND_KINDS, flags=live.RISK_FLAGS, now=NOW)
        self.refused("a signal needs an external_id", external_id=" ")
        self.refused("kind must be one of: usage, email, call, message, activity", kind="ticket")
        self.refused("a signal needs a customer_email", customer_email="")
        self.refused("occurred_at must be an ISO 8601", occurred_at="yesterday")
        self.refused("within the last 13 months", occurred_at="2024-01-01T00:00:00Z")
        self.refused("within the last 13 months", occurred_at="2026-12-05T00:00:00Z")
        self.refused("sentiment must be negative, neutral or positive", sentiment="angry")
        self.refused("sentiment must be negative, neutral or positive", sentiment=True)
        self.refused("risk_flags must be a list of", risk_flags=["made_up"])
        self.refused("risk_flags must be a list of", risk_flags="escalation")

    def test_an_unknown_severity_is_dropped_not_refused(self):
        self.assertEqual(self.parse(severity="sev-1").severity, "")
