"""End-to-end tier: real server, real HTTP, real test DB.

Two ways a change reaches Alfred within minutes (live health, delivery 4).

**A push.** Alice turns on "tell us when a ticket changes" for her Jira
connection and gets a URL and a secret, once. Jira calls the URL: without
the secret nothing happens; with it, the connection syncs at once and the
critical ticket Jira now holds is filed on Pizza Hut. The health tick then
raises it as a To-Do item. Jira itself is the one thing faked (a third
party): what its API would answer.

**Any signal.** Acme's own product posts usage events to its inbound
webhook. Alice's scorecard measures them with a module, so Pizza Hut's
score moves on the next health tick."""

import json
import urllib.error
import urllib.request
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.test import LiveServerTestCase

from core import ticks
from e2e.http import http_get, http_post, http_put
from services.accounts.models import User
from services.connectors.models import Connector
from services.connectors.providers.base import RemoteTicket
from services.copilot.anthropic_client import CopilotNotConfigured
from services.customers.models import Customer, Ticket
from services.health.models import Signal

USAGE = "signal:c_product_usage"


class FakeJira:
    """What Jira's API answers the incremental sync."""

    key = "jira"

    def fetch_tickets(self, config, creds, cursor):
        ticket = RemoteTicket(
            external_id="10001",
            number="SUP-1",
            title="Nobody can log in",
            priority="critical",
            requester_email="ann@pizzahut.com",
            requester_name="Ann Lee",
            opened_at=date.today(),
        )
        return [ticket], "cursor-1", creds


class ConnectorPushFlowTests(LiveServerTestCase):
    def setUp(self):
        for target, value in (
            (
                "services.customers.classification.get_completion",
                {"side_effect": CopilotNotConfigured("no model in tests")},
            ),
            ("services.connectors.sync.get_provider", {"return_value": FakeJira()}),
        ):
            patcher = patch(target, **value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def post_as_source(self, url, payload, headers):
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", **headers},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            return exc.code, {}

    def score(self, token, customer):
        status, row = http_get(self.api(f"/customers/{customer.pk}/"), token=token)
        self.assertEqual(status, 200, row)
        return Decimal(str(row["health_score"]))

    def test_full_flow(self):
        status, body = http_post(
            self.api("/auth/signup/"),
            {
                "organisation_name": "Acme Inc",
                "name": "Alice Admin",
                "email": "alice@acme.io",
                "password": "supersecret1",
            },
        )
        self.assertEqual(status, 201, body)
        alice = body["access"]
        org = User.objects.get(email="alice@acme.io").organisation
        pizza = Customer.objects.create(organisation=org, name="Pizza Hut", domain="pizzahut.com")

        # --- A push -------------------------------------------------------
        jira = Connector.objects.create(
            organisation=org,
            provider="jira",
            department="cs",
            name="Jira",
            status=Connector.Status.CONNECTED,
            config={"host": "acme.atlassian.net"},
        )
        jira.set_credentials({"email": "bot@acme.io", "api_token": "jira-api-token"})
        jira.save(update_fields=["credentials"])

        # 1. Alice turns it on: a URL and a secret, shown once.
        status, setup = http_post(self.api(f"/connectors/{jira.pk}/push-secret/"), {}, token=alice)
        self.assertEqual(status, 201, setup)
        self.assertTrue(setup["url"].endswith(f"/api/v1/connectors/{jira.pk}/push/"))
        status, row = http_get(self.api(f"/connectors/{jira.pk}/"), token=alice)
        self.assertEqual(status, 200, row)
        self.assertEqual((row["push"]["enabled"], row["push"]["last_push_at"]), (True, None))
        self.assertNotIn(setup["token"], json.dumps(row))

        # 2. A call without the secret does nothing and confirms nothing.
        push_url = self.api(f"/connectors/{jira.pk}/push/")
        status, _ = self.post_as_source(push_url, {"webhookEvent": "jira:issue_created"}, {})
        self.assertEqual(status, 404)
        self.assertFalse(Ticket.objects.exists())

        # 3. Jira calls with it: the connection syncs now and files the ticket.
        status, answer = self.post_as_source(
            push_url,
            {"webhookEvent": "jira:issue_created"},
            {"Authorization": f"Bearer {setup['token']}"},
        )
        self.assertEqual((status, answer["synced"], answer["created"]), (200, True, 1))
        ticket = Ticket.objects.get()
        self.assertEqual((ticket.customer_id, ticket.priority), (pizza.pk, "critical"))
        status, row = http_get(self.api(f"/connectors/{jira.pk}/"), token=alice)
        self.assertIsNotNone(row["push"]["last_push_at"])

        # 4. The health tick raises the critical ticket as a To-Do item.
        ran, summary, _ = ticks.run("health")
        self.assertTrue(ran)
        self.assertIn("1 alert(s)", summary)
        status, body = http_get(self.api("/work/recommendations/"), token=alice)
        self.assertEqual(status, 200, body)
        self.assertEqual([item["title"] for item in body["items"]], ["Pizza Hut needs attention"])

        # --- Any signal ---------------------------------------------------
        hook = Connector.objects.create(
            organisation=org,
            provider="webhook",
            department="cs",
            name="Our product",
            status=Connector.Status.CONNECTED,
        )
        hook.set_credentials({"token": "hook-secret"})
        hook.save(update_fields=["credentials"])

        # 5. Alice's scorecard measures product usage with a module of her own.
        status, body = http_get(self.api("/health/rubrics/?applies_to=organization"), token=alice)
        rubric_id = body["results"][0]["id"]
        module = {
            "key": USAGE,
            "weight": "10.0",
            "settings": {
                "name": "Product usage",
                "source": "webhook",
                "kind": "usage",
                "measure": "count",
                "window_days": 30,
                "bad_at": 0,
                "good_at": 4,
            },
        }
        status, body = http_put(
            self.api(f"/health/rubrics/{rubric_id}/components/"),
            {"components": [module]},
            token=alice,
        )
        self.assertEqual(status, 200, body)
        status, body = http_post(self.api(f"/health/rubrics/{rubric_id}/publish/"), {}, token=alice)
        self.assertEqual(status, 200, body)

        # 6. One usage event arrives: text-free, on Pizza Hut, and the tick scores it.
        def usage(number):
            return {
                "external_id": f"evt-{number}",
                "kind": "usage",
                "customer_email": "ann@pizzahut.com",
                "feature": "exports",  # not a field: never read, never stored
            }

        status, answer = self.post_as_source(
            self.api(f"/connectors/{hook.pk}/inbound/"),
            {"signals": [usage(1)]},
            {"X-Alfred-Token": "hook-secret"},
        )
        self.assertEqual((status, answer["signals"]), (202, 1))
        signal = Signal.objects.get(kind="usage")
        self.assertEqual((signal.customer_id, signal.source), (pizza.pk, "webhook"))
        ticks.run("health")
        self.assertEqual(self.score(alice, pizza), Decimal("2.5"))  # 1 of 4

        # 7. Three more, and it is at full marks within the next pass.
        status, answer = self.post_as_source(
            self.api(f"/connectors/{hook.pk}/inbound/"),
            {"signals": [usage(n) for n in (2, 3, 4)]},
            {"X-Alfred-Token": "hook-secret"},
        )
        self.assertEqual((status, answer["signals"]), (202, 3))
        ticks.run("health")
        self.assertEqual(self.score(alice, pizza), Decimal("10.0"))
