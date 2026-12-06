"""End-to-end tier: real server, real HTTP, real test DB.

Alfred asks the news scout over the Agent2Agent protocol: his client
(services/a2a/client.py) posts a real JSON-RPC message to the scout's
endpoint on the running server, the scout signs him in, searches and
answers, and Alfred reads the items back. Only Google is stood in for: the
identity token and its check, and the grounded search itself."""

from unittest.mock import patch

from django.core.cache import cache
from django.test import LiveServerTestCase, override_settings

from core.models import AuditEvent
from e2e.http import http_get, http_post
from services.a2a import client
from services.accounts.models import Organisation

ALFRED = "run-web@revenact-test.iam.gserviceaccount.com"
TEXT = "- On 1 May 2026, Twilio raised its guidance.\n- On 2 May 2026, Twilio hired a CFO."
LINE = "On 1 May 2026, Twilio raised its guidance."


def grounded(system, messages, **kwargs):
    start = TEXT.encode().index(LINE.encode())
    kwargs["grounding"].append(
        {
            "start": start,
            "end": start + len(LINE.encode()),
            "sources": [{"title": "twilio.com", "url": "https://news.test/twilio"}],
        }
    )
    return TEXT


class NewsScoutFlowTests(LiveServerTestCase):
    def setUp(self):
        cache.clear()
        self.org = Organisation.objects.create(name="Acme Inc")
        self.url = f"{self.live_server_url}/api/v1/scout/"
        settings = override_settings(
            SCOUT_ENABLED=True,
            SCOUT_AUDIENCE=self.url,
            SCOUT_CALLERS=[ALFRED],
            SCOUT_A2A_URL=self.url,
            SCOUT_ORGS=["Acme Inc"],
        )
        settings.enable()
        self.addCleanup(settings.disable)
        patch("services.a2a.client._token", return_value="alfreds-identity-token").start()
        self.google = patch(
            "services.scout.auth._ask_google",
            return_value={"aud": self.url, "email": ALFRED, "email_verified": "true"},
        ).start()
        self.search = patch("services.scout.agent.get_completion", side_effect=grounded).start()
        self.addCleanup(patch.stopall)

    def test_alfred_asks_the_scout_and_keeps_only_what_a_page_supports(self):
        status, card = http_get(self.url + "agent-card.json")
        self.assertEqual((status, card["name"]), (200, "News scout"))

        found = client.news(self.org, "Twilio")
        self.assertEqual(
            found, [{"text": LINE, "source": "twilio.com", "url": "https://news.test/twilio"}]
        )
        # The scout was given the company's name and nothing else.
        self.assertEqual(
            self.search.call_args.args[1], [{"role": "user", "content": "Company: Twilio"}]
        )
        self.google.assert_called_once_with("alfreds-identity-token")
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        self.assertLessEqual({"a2a.asked", "scout.asked"}, actions)

    def test_a_stranger_is_refused_and_alfred_gets_no_news(self):
        body = {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {}}
        status, _ = http_post(self.url, body)
        self.assertEqual(status, 401)
        self.google.return_value = {"aud": self.url, "email": "x@y.z", "email_verified": "true"}
        self.assertEqual(client.news(self.org, "Twilio"), [])
        self.search.assert_not_called()
