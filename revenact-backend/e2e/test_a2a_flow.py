"""End-to-end tier: real server, real HTTP, real test DB.

Another assistant reaches Alfred for Carl over A2A: it reads the card, is
refused without Carl's Google sign-in, then asks what is waiting and gets
Carl's own answer in the conversation it named. Google's tokeninfo and the
model are the two things outside this system, and are scripted. Working an
item through to a confirmed send is covered against the guided fixture in
services/a2a/tests/test_views.py."""

import json
import urllib.error
import urllib.request
from unittest.mock import patch

from django.core.cache import cache
from django.test import LiveServerTestCase, override_settings

from services.a2a.tests.scripted import scripted_model
from services.accounts.models import Organisation, User

OURS = "alfred-client.apps.googleusercontent.com"


@override_settings(A2A_ENABLED=True, A2A_OAUTH_CLIENT_IDS=[OURS])
class A2aFlowTests(LiveServerTestCase):
    def setUp(self):
        cache.clear()
        org = Organisation.objects.create(name="Acme Inc")
        User.objects.create_user(
            email="carl@acme.io", password="supersecret1", name="Carl CSM", organisation=org
        )
        self.info = {
            "aud": OURS,
            "email": "carl@acme.io",
            "email_verified": "true",
            "expires_in": "3000",
        }
        patch("services.a2a.auth._ask_google", side_effect=lambda token: self.info).start()
        patch("services.a2a.agent.get_completion", side_effect=scripted_model("bundle:0")).start()
        self.addCleanup(patch.stopall)

    def call(self, payload=None, *, path="", token="carl-google-token"):
        request = urllib.request.Request(
            f"{self.live_server_url}/api/v1/a2a/{path}",
            data=None if payload is None else json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def send(self, text, context=None, **kwargs):
        message = {"kind": "message", "role": "user", "messageId": "m"}
        message["parts"] = [{"kind": "text", "text": text}]
        if context:
            message["contextId"] = context
        return self.call(
            {"jsonrpc": "2.0", "id": 7, "method": "message/send", "params": {"message": message}},
            **kwargs,
        )

    def test_another_assistant_asks_alfred_what_is_waiting_for_carl(self):
        status, card = self.call(path="agent-card.json", token="")
        self.assertEqual((status, card["name"]), (200, "Alfred"))
        self.assertEqual(card["url"].rsplit("/api/", 1)[1], "v1/a2a/")

        status, _ = self.send("What needs me today?", token="")
        self.assertEqual(status, 401)

        status, body = self.send("What needs me today?", "ctx")
        self.assertEqual((status, body["id"]), (200, 7), body)
        result = body["result"]
        self.assertEqual(
            (result["kind"], result["role"], result["contextId"]), ("message", "agent", "ctx")
        )
        self.assertEqual(
            json.loads(result["parts"][0]["text"]),
            {"waiting": 0, "more_items": 0, "tasks_due": 0, "tasks": [], "items": []},
        )

        # Nothing is waiting to be confirmed, so "confirm" sends nothing.
        status, body = self.send("confirm", "ctx")
        refused = json.loads(body["result"]["parts"][0]["text"])
        self.assertFalse(refused["confirmed"])

        # A message with no conversation starts one.
        status, body = self.send("hello")
        self.assertTrue(body["result"]["contextId"])

        # A Google account with no Alfred user is nobody, on a token not seen before.
        self.info = {**self.info, "email": "stranger@elsewhere.io"}
        status, _ = self.send("What needs me today?", token="stranger-token")
        self.assertEqual(status, 401)
