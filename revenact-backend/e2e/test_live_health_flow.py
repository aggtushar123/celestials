"""End-to-end tier: real server, real HTTP, real test DB.

Alice's workspace has a webhook ticket source. Pizza Hut's stored health is
stale (0.0). A critical ticket from Pizza Hut's support address arrives over
HTTP, signed with the connector's secret: it becomes a live health signal
flagged as a P1, and Pizza Hut is marked for re-scoring. The `health` tick
re-scores it within the same pass, and Alice reads the new score over HTTP;
today's reading matches it. In the same pass the P1 became a To-Do item for
Alice (delivery 2): she reads it in her recommendations and was told by
name. No real model is called."""

import json
import urllib.request
from decimal import Decimal
from unittest.mock import patch

from django.test import LiveServerTestCase
from django.utils import timezone

from core import ticks
from e2e.http import http_get, http_post
from services.accounts.models import User
from services.connectors.models import Connector
from services.copilot.anthropic_client import CopilotNotConfigured
from services.customers.models import Customer
from services.health.models import DailyHealth, DirtyRecord, Signal


class LiveHealthFlowTests(LiveServerTestCase):
    def setUp(self):
        # The webhook classifies new tickets with a model call: none in tests.
        no_model = patch(
            "services.customers.classification.get_completion",
            side_effect=CopilotNotConfigured("no model in tests"),
        )
        no_model.start()
        self.addCleanup(no_model.stop)

    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def inbound(self, connector, token, payload):
        request = urllib.request.Request(
            self.api(f"/connectors/{connector.pk}/inbound/"),
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "X-Revenact-Token": token},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            return response.status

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
        Customer.objects.filter(pk=pizza.pk).update(health_score=Decimal("0.0"))
        connector = Connector.objects.create(
            organisation=org, provider="webhook", department="cs", name="Support form"
        )
        connector.set_credentials({"token": "e2e-secret"})
        connector.save(update_fields=["credentials"])

        # 1. A critical ticket arrives over HTTP and becomes a P1 signal.
        ticket = {
            "external_id": "T-1",
            "title": "Nobody can log in",
            "priority": "critical",
            "requester_email": "ann@pizzahut.com",
            "requester_name": "Ann Lee",
        }
        self.assertEqual(self.inbound(connector, "e2e-secret", ticket), 202)
        signal = Signal.objects.get()
        self.assertEqual(
            (signal.customer_id, signal.kind, signal.source, signal.risk_flags),
            (pizza.pk, "ticket", "webhook", ["p1_ticket"]),
        )
        self.assertTrue(DirtyRecord.objects.filter(customer=pizza).exists())

        # 2. The health tick re-scores Pizza Hut and clears its mark.
        ran, summary, _ = ticks.run("health")
        self.assertTrue(ran)
        self.assertIn("1 changed", summary)
        self.assertFalse(DirtyRecord.objects.exists())

        # 3. Alice reads the fresh score; today's reading matches it.
        status, body = http_get(self.api(f"/customers/{pizza.pk}/"), token=alice)
        self.assertEqual(status, 200, body)
        self.assertNotEqual(Decimal(str(body["health_score"])), Decimal("0.0"))
        reading = DailyHealth.objects.get(customer=pizza, day=timezone.localdate())
        self.assertEqual(reading.health_score, Decimal(str(body["health_score"])))

        # 4. The same pass raised the drop: one item waiting for Alice, told by name.
        self.assertIn("1 alert(s)", summary)
        status, body = http_get(self.api("/work/recommendations/"), token=alice)
        self.assertEqual(status, 200, body)
        [item] = body["items"]
        self.assertEqual(
            (item["kind"], item["title"]), ("health_drop", "Pizza Hut needs attention")
        )
        status, body = http_get(self.api("/notifications/"), token=alice)
        self.assertEqual(status, 200, body)
        rows = body["results"] if isinstance(body, dict) else body
        self.assertIn(
            "Pizza Hut needs attention: A critical ticket is open", [n["message"] for n in rows]
        )
