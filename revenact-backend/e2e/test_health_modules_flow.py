"""End-to-end tier: real server, real HTTP, real test DB.

Alice's workspace connects a webhook ticket source, so its catalogue now
offers that connector's modules. Three tickets arrive from Pizza Hut over
HTTP. Alice adds "tickets opened" to the workspace's scorecard beside what
it already measures, previews it, and publishes; Pizza Hut's breakdown then
names the module and its score moved, and a later ticket moves it again
within one pass of the health tick. No real model is called."""

import json
import urllib.request
from decimal import Decimal
from unittest.mock import patch

from django.test import LiveServerTestCase

from core import ticks
from e2e.http import http_get, http_post, http_put
from services.accounts.models import User
from services.connectors.models import Connector
from services.copilot.anthropic_client import CopilotNotConfigured
from services.customers.models import Customer

MODULE = "signal:webhook_ticket_volume"


class HealthModulesFlowTests(LiveServerTestCase):
    def setUp(self):
        no_model = patch(
            "services.customers.classification.get_completion",
            side_effect=CopilotNotConfigured("no model in tests"),
        )
        no_model.start()
        self.addCleanup(no_model.stop)

    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def ticket(self, connector, number):
        request = urllib.request.Request(
            self.api(f"/connectors/{connector.pk}/inbound/"),
            data=json.dumps(
                {
                    "external_id": f"T-{number}",
                    "title": "Export is slow",
                    "priority": "medium",
                    "requester_email": "ann@pizzahut.com",
                    "requester_name": "Ann Lee",
                }
            ).encode(),
            headers={"Content-Type": "application/json", "X-Revenact-Token": "e2e-secret"},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            self.assertEqual(response.status, 202)

    def preset(self, token):
        status, body = http_get(self.api("/health/catalogue/"), token=token)
        self.assertEqual(status, 200, body)
        [found] = [p for p in body["modules"]["presets"] if p["key"] == MODULE]
        return found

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

        # 1. Not connected yet: the module is listed and says what to connect.
        before = self.preset(alice)
        self.assertEqual(
            (before["available"], before["unavailable_reason"]),
            (False, "Connect Inbound webhook first"),
        )

        # 2. Connected: it is on offer, and tickets start arriving.
        connector = Connector.objects.create(
            organisation=org,
            provider="webhook",
            department="cs",
            name="Support form",
            status=Connector.Status.CONNECTED,
        )
        connector.set_credentials({"token": "e2e-secret"})
        connector.save(update_fields=["credentials"])
        offered = self.preset(alice)
        self.assertTrue(offered["available"])
        for number in (1, 2, 3):
            self.ticket(connector, number)

        # 3. Alice adds it to the scorecard the workspace already has.
        status, body = http_get(self.api("/health/rubrics/?applies_to=organization"), token=alice)
        self.assertEqual(status, 200, body)
        rubric_id = body["results"][0]["id"]
        status, rubric = http_get(self.api(f"/health/rubrics/{rubric_id}/"), token=alice)
        self.assertEqual(status, 200, rubric)
        rows = [
            {k: row[k] for k in ("key", "weight", "when_missing", "settings")}
            for row in rubric["components"]
        ]
        rows.append({"key": MODULE, "weight": "10.0", "settings": offered["settings"]})
        status, body = http_put(
            self.api(f"/health/rubrics/{rubric_id}/components/"), {"components": rows}, token=alice
        )
        self.assertEqual(status, 200, body)
        self.assertIn("Inbound webhook: tickets opened", [c["label"] for c in body["components"]])

        # 4. Preview, then publish: only now does the score move.
        status, preview = http_post(
            self.api(f"/health/rubrics/{rubric_id}/preview/"), {}, token=alice
        )
        self.assertEqual(status, 200, preview)
        status, published = http_post(
            self.api(f"/health/rubrics/{rubric_id}/publish/"),
            {"note": "Tickets are what health means here"},
            token=alice,
        )
        self.assertEqual(status, 200, published)

        status, row = http_get(self.api(f"/customers/{pizza.pk}/"), token=alice)
        self.assertEqual(status, 200, row)
        [module] = [c for c in row["health_breakdown"] if c["key"] == MODULE]
        self.assertEqual(module["label"], "Inbound webhook: tickets opened")
        first = Decimal(str(row["health_score"]))

        # 5. Seven more tickets: ten in the window scores the module zero,
        #    within one pass of the health tick.
        for number in range(4, 11):
            self.ticket(connector, number)
        ran, _summary, _seconds = ticks.run("health")
        self.assertTrue(ran)
        status, row = http_get(self.api(f"/customers/{pizza.pk}/"), token=alice)
        self.assertEqual(status, 200, row)
        self.assertLess(Decimal(str(row["health_score"])), first)
