"""Integration tier: the news scout's A2A endpoint through the real stack.
Google's tokeninfo and the search are patched."""

import json
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import AuditEvent

URL = "/api/v1/scout/"
AUDIENCE = "https://alfred.test/api/v1/scout/"
ALFRED = "run-web@revenact-test.iam.gserviceaccount.com"
ITEM = {"text": "On 1 May 2026, Twilio grew.", "source": "twilio.com", "url": "https://x.test/a"}


def token_for(email=ALFRED, aud=AUDIENCE, verified="true"):
    return {"aud": aud, "email": email, "email_verified": verified}


@override_settings(SCOUT_ENABLED=True, SCOUT_AUDIENCE=AUDIENCE, SCOUT_CALLERS=[ALFRED])
class ScoutViewTests(TestCase):
    def setUp(self):
        cache.clear()
        self.http = APIClient()
        self.google = patch("services.scout.auth._ask_google", return_value=token_for()).start()
        self.search = patch("services.scout.agent.news", return_value=[ITEM]).start()
        self.addCleanup(patch.stopall)

    def rpc(self, method, params=None, *, token="alfred-token"):
        body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params or {}}
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return self.http.post(URL, json.dumps(body), content_type="application/json", **headers)

    def ask(self, text="Twilio", **kwargs):
        message = {"kind": "message", "role": "user", "messageId": "m", "parts": [{"text": text}]}
        return self.rpc("message/send", {"message": message}, **kwargs)

    def test_the_card_is_public_and_points_at_the_agent(self):
        card = self.http.get(URL + "agent-card.json").json()
        self.assertEqual(card["name"], "News scout")
        self.assertTrue(card["url"].endswith("/api/v1/scout/"))
        self.assertEqual(card["skills"][0]["id"], "company-news")

    @override_settings(SCOUT_ENABLED=False)
    def test_switched_off_there_is_nothing_here(self):
        self.assertEqual(self.http.get(URL + "agent-card.json").status_code, 404)
        self.assertEqual(self.ask().status_code, 404)

    def test_a_listed_service_gets_the_items_as_text_and_as_data(self):
        response = self.ask()
        self.assertEqual(response.status_code, 200)
        result = response.json()["result"]
        self.assertEqual((result["kind"], result["role"]), ("message", "agent"))
        text, data = result["parts"]
        self.assertEqual(text["text"], "- On 1 May 2026, Twilio grew. (twilio.com)")
        self.assertEqual(data, {"kind": "data", "data": {"company": "Twilio", "items": [ITEM]}})
        self.search.assert_called_once_with("Twilio")

    def test_it_is_audited_without_the_company(self):
        self.ask()
        event = AuditEvent.objects.get(action="scout.asked")
        self.assertEqual(event.metadata, {"caller": ALFRED, "items": 1})
        self.assertNotIn("Twilio", json.dumps(event.metadata))

    def test_no_token_and_any_other_caller_are_refused(self):
        self.assertEqual(self.ask(token="").status_code, 401)
        for info in (
            None,
            token_for(email="someone@gmail.com"),
            token_for(aud="https://elsewhere.test/"),
            token_for(verified="false"),
        ):
            cache.clear()
            self.google.return_value = info
            self.assertEqual(self.ask().status_code, 401, info)
        self.search.assert_not_called()

    def test_a_message_without_text_and_other_methods(self):
        self.assertEqual(self.ask(text="").json()["error"]["code"], -32602)
        self.assertEqual(self.rpc("message/stream").json()["error"]["code"], -32601)
        self.assertEqual(self.rpc("tasks/get").json()["error"]["code"], -32001)
