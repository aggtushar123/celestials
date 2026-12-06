"""Integration tier: Alfred asking the news scout (A2A spec A-3). The HTTP
call and the identity token are patched; the workspace and audit are real."""

from unittest.mock import MagicMock, patch

import httpx
from django.test import TestCase, override_settings

from core.models import AuditEvent
from services.a2a import client
from services.accounts.models import Organisation

URL = "https://alfred.test/api/v1/scout/"
ITEM = {"text": "On 1 May 2026, Twilio grew.", "source": "twilio.com", "url": "https://x.test/a"}


def answer(*items, parts=None):
    data = {"kind": "data", "data": {"company": "Twilio", "items": list(items)}}
    body = {"jsonrpc": "2.0", "id": "1", "result": {"kind": "message", "parts": parts or [data]}}
    return MagicMock(json=lambda: body, raise_for_status=lambda: None)


@override_settings(SCOUT_A2A_URL=URL, SCOUT_AUDIENCE=URL, SCOUT_ORGS=["Acme Inc"])
class AskTheScoutTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme Inc")
        patch("services.a2a.client._token", return_value="id-token").start()
        self.post = patch("services.a2a.client.httpx.post", return_value=answer(ITEM)).start()
        self.addCleanup(patch.stopall)

    def test_only_the_company_name_is_sent_as_alfreds_own_service(self):
        self.assertEqual(client.news(self.org, " Twilio "), [ITEM])
        (url,), kwargs = self.post.call_args
        self.assertEqual(url, URL)
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer id-token"})
        body = kwargs["json"]
        self.assertEqual(body["method"], "message/send")
        self.assertEqual(body["params"]["message"]["parts"], [{"kind": "text", "text": "Twilio"}])

    def test_a_workspace_that_did_not_switch_it_on_asks_nobody(self):
        other = Organisation.objects.create(name="Other Co")
        self.assertEqual(client.news(other, "Twilio"), [])
        with override_settings(SCOUT_A2A_URL=""):
            self.assertEqual(client.news(self.org, "Twilio"), [])
        self.post.assert_not_called()

    def test_only_checked_items_are_kept(self):
        self.post.return_value = answer(
            ITEM,
            {"text": "No page", "source": "x"},
            {"text": "Bad page", "source": "x", "url": "javascript:alert(1)"},
            {"text": "", "url": "https://x.test/b"},
            "not an item",
        )
        self.assertEqual(client.news(self.org, "Twilio"), [ITEM])

    def test_an_answer_with_no_data_is_no_news(self):
        self.post.return_value = answer(parts=[{"kind": "text", "text": "Do this instead."}])
        self.assertEqual(client.news(self.org, "Twilio"), [])

    def test_a_scout_that_does_not_answer_is_no_news_and_is_audited(self):
        self.post.side_effect = httpx.ReadTimeout("slow")
        self.assertEqual(client.news(self.org, "Twilio"), [])
        event = AuditEvent.objects.get(action="a2a.asked")
        self.assertEqual(event.metadata, {"agent": "News scout", "outcome": "failed", "items": 0})

    def test_asking_is_audited_without_the_name(self):
        client.news(self.org, "Twilio")
        event = AuditEvent.objects.get(action="a2a.asked")
        self.assertEqual(event.metadata, {"agent": "News scout", "outcome": "ok", "items": 1})
        self.assertEqual(event.organisation, self.org)
