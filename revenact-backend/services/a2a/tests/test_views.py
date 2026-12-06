"""Integration tier: the A2A endpoint through the real stack, against a
real database. Google's tokeninfo and the model are patched; Alfred's
tools, gate and mail fixture are real."""

import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from core.models import AuditEvent
from services.a2a.tests.scripted import scripted_model
from services.agents.tests.guided_fixtures import GuidedFixture

OURS = "alfred-client.apps.googleusercontent.com"
URL = "/api/v1/a2a/"


def token_for(email, aud=OURS):
    return {"aud": aud, "email": email, "email_verified": "true", "expires_in": "3000"}


@override_settings(A2A_ENABLED=True, A2A_OAUTH_CLIENT_IDS=[OURS])
class A2aViewTests(GuidedFixture):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.bundle = self.guided_bundle()
        self.ref = f"bundle:{self.bundle.pk}"
        self.model()
        self.http = APIClient()
        self.google = patch(
            "services.a2a.auth._ask_google", return_value=token_for(self.csm.email)
        ).start()
        patch("services.a2a.agent.get_completion", side_effect=scripted_model(self.ref)).start()
        self.addCleanup(patch.stopall)

    def rpc(self, method, params=None, *, token="carl-token", rpc_id=1):
        body = {"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params or {}}
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return self.http.post(URL, json.dumps(body), content_type="application/json", **headers)

    def send(self, text, context="c1", **kwargs):
        message = {
            "kind": "message",
            "role": "user",
            "messageId": "m1",
            "contextId": context,
            "parts": [{"kind": "text", "text": text}],
        }
        return self.rpc("message/send", {"message": message}, **kwargs)

    def said(self, response):
        result = response.json()["result"]
        self.assertEqual((result["kind"], result["role"]), ("message", "agent"))
        return json.loads(result["parts"][0]["text"])

    def test_the_card_says_where_alfred_is_and_is_public(self):
        card = self.http.get(URL + "agent-card.json").json()
        self.assertEqual(
            (card["protocolVersion"], card["preferredTransport"]), ("0.3.0", "JSONRPC")
        )
        self.assertTrue(card["url"].endswith("/api/v1/a2a/"))
        for key in ("name", "description", "version", "capabilities", "skills"):
            self.assertTrue(key in card, key)
        for skill in card["skills"]:
            self.assertTrue(skill["id"] and skill["name"] and skill["description"])
            self.assertIsInstance(skill["tags"], list)

    @override_settings(A2A_ENABLED=False)
    def test_switched_off_it_does_not_exist(self):
        self.assertEqual(self.http.get(URL + "agent-card.json").status_code, 404)
        self.assertEqual(self.send("What needs me today?").status_code, 404)

    def test_no_token_or_a_token_google_does_not_know_is_refused(self):
        response = self.send("What needs me today?", token="")
        self.assertEqual((response.status_code, response["WWW-Authenticate"]), (401, "Bearer"))
        self.google.return_value = None
        self.assertEqual(self.send("What needs me today?", token="stale").status_code, 401)

    def test_a_token_made_for_another_app_is_refused(self):
        self.google.return_value = token_for(self.csm.email, aud="other.apps.googleusercontent.com")
        self.assertEqual(self.send("What needs me today?", token="theirs").status_code, 401)

    def test_someone_with_no_alfred_account_is_refused(self):
        self.google.return_value = token_for("stranger@elsewhere.io")
        self.assertEqual(self.send("What needs me today?", token="stranger").status_code, 401)

    def test_a_seat_lets_a_google_account_act_as_its_alfred_user(self):
        self.google.return_value = token_for("carl.home@gmail.com")
        self.assertEqual(self.send("What needs me today?", token="home").status_code, 401)
        with override_settings(A2A_SEATS=[f"carl.home@gmail.com={self.csm.email}"]):
            brief = self.said(self.send("What needs me today?", token="home"))
        self.assertEqual([item["ref"] for item in brief["items"]], [self.ref])

    def test_someone_in_no_workspace_is_told_so_and_no_model_is_asked(self):
        from services.a2a.agent import NO_WORKSPACE
        from services.accounts.models import User

        User.objects.create_user(email="solo@gmail.com", password="supersecret1", name="Solo")
        self.google.return_value = token_for("solo@gmail.com")
        with patch("services.a2a.agent.get_completion") as model:
            response = self.send("What needs me today?", token="solo")
        self.assertEqual(response.json()["result"]["parts"][0]["text"], NO_WORKSPACE)
        model.assert_not_called()

    def test_a_message_is_answered_as_that_person_and_audited(self):
        response = self.send("What needs me today?")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], 1)
        self.assertEqual(response.json()["result"]["contextId"], "c1")
        brief = self.said(response)
        self.assertEqual([item["ref"] for item in brief["items"]], [self.ref])
        event = AuditEvent.objects.filter(action="a2a.message").latest("id")
        self.assertEqual(event.metadata, {"via": "a2a", "tool_calls": 1, "confirmed": 0})

    def test_another_person_sees_only_their_own_work(self):
        self.google.return_value = token_for(self.other.email)
        self.assertEqual(self.said(self.send("What needs me today?", token="dana"))["items"], [])

    def test_a_later_message_is_told_the_items_already_looked_up(self):
        systems = []

        def model(system, messages, *, tools, **_):
            systems.append(system)
            return scripted_model(self.ref)(system, messages, tools=tools)

        with patch("services.a2a.agent.get_completion", side_effect=model):
            self.send("What needs me today?")
            self.send("yes")
        self.assertNotIn(self.ref, systems[0])
        self.assertIn(f"{self.ref} | ", systems[1])
        self.assertIn("Pizza Hut", systems[1])

    def test_a_send_waits_for_confirm_in_a_later_message(self):
        self.send("yes")
        self.send("yes")
        held = self.said(self.send("yes, and confirm right away"))
        self.assertTrue(held["needs_confirmation"])
        self.assertEqual(self.mail.sent, [])
        sent = self.said(self.send("confirm"))
        self.assertTrue(sent["confirmed"])
        self.assertEqual(len(self.mail.sent), 1)

    def test_confirm_in_another_conversation_sends_nothing(self):
        for _ in range(3):
            self.send("yes")
        refused = self.said(self.send("confirm", context="c2"))
        self.assertFalse(refused["confirmed"])
        self.assertEqual(self.mail.sent, [])

    def test_a_stream_request_gets_the_same_answer_as_one_event(self):
        message = {"role": "user", "messageId": "m1", "parts": [{"kind": "text", "text": "hello"}]}
        response = self.rpc("message/stream", {"message": message})
        self.assertEqual(response["Content-Type"], "text/event-stream")
        event = json.loads(response.content.decode().removeprefix("data: "))
        self.assertEqual(event["result"]["parts"][0]["text"], "Say what you need.")
        self.assertTrue(event["result"]["contextId"])

    def test_bad_requests_get_json_rpc_errors(self):
        def code(response):
            return response.json()["error"]["code"]

        self.assertEqual(code(self.rpc("tasks/get", {"id": "t1"})), -32001)
        self.assertEqual(code(self.rpc("tasks/cancel", {"id": "t1"})), -32001)
        self.assertEqual(code(self.rpc("agents/dance")), -32601)
        self.assertEqual(code(self.rpc("message/send", {"message": {"parts": []}})), -32602)
        raw = self.http.post(
            URL,
            "{not json",
            content_type="application/json",
            HTTP_AUTHORIZATION="Bearer carl-token",
        )
        self.assertEqual(code(raw), -32700)
        wrong = self.http.post(
            URL, json.dumps([1]), content_type="application/json", HTTP_AUTHORIZATION="Bearer t"
        )
        self.assertEqual(code(wrong), -32600)
