"""End-to-end tier: real server, real HTTP, real test DB.

Alice signs in on her phone and the app registers its push token. A critical
ticket arrives from Pizza Hut; within one pass of the health tick her phone
is pushed "Something needs your decision" with the item's reference, and
nothing about the customer. The app's feed shows the item with its reason;
she answers Yes, and the task exists, assigned to her, exactly as it would
from the web. Apple itself is the one thing faked: what its push service
would answer."""

import json
import urllib.request
from unittest.mock import patch

from django.test import LiveServerTestCase, override_settings

from core import ticks
from e2e.http import http_get, http_post
from services.accounts.models import User
from services.connectors.models import Connector
from services.copilot.anthropic_client import CopilotNotConfigured
from services.customers.models import Customer, Task
from services.mobile import apns
from services.mobile.models import Device

TOKEN = "e2e0devicetoken0" * 4


@override_settings(
    APNS_KEY_ID="KEY123",
    APNS_TEAM_ID="TEAM456",
    APNS_AUTH_KEY="not-read: Apple is faked",
    APNS_TOPIC="co.tryalfred.app",
)
class MobileFlowTests(LiveServerTestCase):
    def setUp(self):
        no_model = patch(
            "services.customers.classification.get_completion",
            side_effect=CopilotNotConfigured("no model in tests"),
        )
        no_model.start()
        self.addCleanup(no_model.stop)
        apple = patch.object(apns, "send", return_value=(apns.SENT, ""))
        self.apple = apple.start()
        self.addCleanup(apple.stop)

    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def ticket(self, connector):
        request = urllib.request.Request(
            self.api(f"/connectors/{connector.pk}/inbound/"),
            data=json.dumps(
                {
                    "external_id": "T-1",
                    "title": "Nobody can log in",
                    "priority": "critical",
                    "requester_email": "ann@pizzahut.com",
                }
            ).encode(),
            headers={"Content-Type": "application/json", "X-Alfred-Token": "e2e-secret"},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            self.assertEqual(response.status, 202)

    def test_full_flow(self):
        # 1. The same sign-in as the web: the app gets the same tokens.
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
        status, body = http_post(
            self.api("/auth/login/"), {"email": "alice@acme.io", "password": "supersecret1"}
        )
        self.assertEqual(status, 200, body)
        alice = body["access"]
        user = User.objects.get(email="alice@acme.io")
        pizza = Customer.objects.create(
            organisation=user.organisation, name="Pizza Hut", domain="pizzahut.com", owner=user
        )

        # 2. The app registers its push token; nothing waits yet.
        status, device = http_post(
            self.api("/mobile/devices/"),
            {"token": TOKEN, "platform": "ios", "environment": "sandbox"},
            token=alice,
        )
        self.assertEqual((status, device["push_ready"]), (201, True))
        self.assertNotIn(TOKEN, json.dumps(device))
        status, feed = http_get(self.api("/mobile/feed/"), token=alice)
        self.assertEqual((status, feed["items"]), (200, []))

        # 3. A critical ticket arrives; the health tick raises it and pushes.
        connector = Connector.objects.create(
            organisation=user.organisation,
            provider="webhook",
            department="cs",
            name="Support form",
            status=Connector.Status.CONNECTED,
        )
        connector.set_credentials({"token": "e2e-secret"})
        connector.save(update_fields=["credentials"])
        self.ticket(connector)
        ran, summary, _ = ticks.run("health")
        self.assertTrue(ran)
        self.assertIn("1 alert(s)", summary)

        [push] = [call.args[2] for call in self.apple.call_args_list]
        self.assertEqual(push["aps"]["alert"]["body"], "Something needs your decision.")
        self.assertEqual(push["aps"]["category"], "ALFRED_DECIDE")
        self.assertNotIn("Pizza", json.dumps(push))
        ref = push["ref"]
        self.assertTrue(ref.startswith("suggestion:"))

        # 4. The app's feed has it, with its reason, behind the sign-in.
        status, feed = http_get(self.api("/mobile/feed/"), token=alice)
        self.assertEqual(status, 200, feed)
        [item] = feed["items"]
        self.assertEqual((item["ref"], item["title"]), (ref, "Pizza Hut needs attention"))
        self.assertEqual(item["reasons"], ["A critical ticket is open"])
        self.assertEqual(item["confirm"], [])

        # 5. Yes: the task exists, hers, as if she had assigned it on the web.
        status, answer = http_post(
            self.api("/mobile/decide/"), {"ref": ref, "answer": "yes"}, token=alice
        )
        self.assertEqual(status, 200, answer)
        self.assertEqual(
            answer, {"ref": ref, "status": "done", "summary": "Assigned to Alice Admin"}
        )
        task = Task.objects.get(customer=pizza)
        self.assertEqual((task.assignee, task.title), (user, "Pizza Hut needs attention"))
        status, feed = http_get(self.api("/mobile/feed/"), token=alice)
        self.assertEqual(feed["items"], [])

        # 6. Answering again changes nothing.
        status, answer = http_post(
            self.api("/mobile/decide/"), {"ref": ref, "answer": "no"}, token=alice
        )
        self.assertEqual((status, answer["status"]), (200, "already_decided"))
        self.assertEqual(Task.objects.filter(customer=pizza).count(), 1)

        # 7. Signing out unregisters the phone.
        request = urllib.request.Request(
            self.api("/mobile/devices/unregister/"),
            data=json.dumps({"token": TOKEN}).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {alice}"},
            method="POST",
        )
        with urllib.request.urlopen(request) as response:
            self.assertEqual(response.status, 204)
        self.assertFalse(Device.objects.exists())
