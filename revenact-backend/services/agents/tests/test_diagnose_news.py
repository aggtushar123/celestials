"""Integration tier: a diagnosis that asks the news scout (A2A spec A-3).
Alfred's call to the scout is patched at the client's boundary; the step,
its findings and what each reader sees are real."""

from unittest.mock import patch

from django.test import override_settings

from core.models import AuditEvent
from services.agents import diagnosis
from services.agents.tests.guided_fixtures import GuidedFixture
from services.voice.gate import Gate
from services.voice.tools import Voice

URL = "https://alfred.test/api/v1/scout/"
ITEM = {
    "text": "On 1 May 2026, Pizza Hut cut 200 jobs.",
    "source": "reuters.com",
    "url": "https://news.test/pizza",
}
NEWS = "It is in the news: Pizza Hut cut 200 jobs on 1 May."


class DiagnoseNewsTests(GuidedFixture):
    def setUp(self):
        super().setUp()
        self.bundle = self.guided_bundle()
        self.ref = f"bundle:{self.bundle.pk}"
        self.model(
            findings=[
                self.finding("health", self.pizza.pk, "Health is falling."),
                self.finding("news", 1, NEWS),
            ]
        )
        self.asked = patch("services.a2a.client.news", return_value=[ITEM]).start()
        self.addCleanup(patch.stopall)

    def on(self):
        return override_settings(SCOUT_A2A_URL=URL, SCOUT_ORGS=[self.org.name])

    def diagnose(self):
        voice = Voice(self.csm, Gate())
        voice.gate.hear("yes")
        return voice.call("answer", {"ref": self.ref, "answer": "yes"})

    def test_the_scouts_news_becomes_a_finding_with_its_page(self):
        with self.on():
            answer = self.diagnose()
        self.asked.assert_called_once_with(self.org, "Pizza Hut", actor=self.csm)
        self.assertEqual(answer["ran"]["findings"], ["Health is falling.", NEWS])
        self.assertEqual(answer["ran"]["news_from_scout"], [NEWS])
        step = self.steps_of(self.bundle)["record.diagnose"]
        self.assertEqual(
            step.result["findings"][1]["source"],
            {
                "kind": "news",
                "ref": 1,
                "label": "News, reuters.com",
                "url": "https://news.test/pizza",
            },
        )
        self.assertEqual(step.result["counts"]["news"], 1)
        event = AuditEvent.objects.filter(action="agent_diagnose.ran").latest("id")
        self.assertEqual(event.metadata["news"], 1)

    def test_the_model_is_told_the_news_is_from_outside_and_quoted(self):
        with (
            self.on(),
            patch(
                "services.agents.diagnosis.get_completion", wraps=diagnosis.get_completion
            ) as model,
        ):
            self.diagnose()
        system = model.call_args_list[0].args[0]
        lines = model.call_args_list[0].args[1][0]["content"]
        self.assertIn("news scout", system)
        self.assertIn("[news 1] Public news found on the web by the news scout", lines)

    def test_another_reader_of_the_record_sees_the_news_finding(self):
        with self.on():
            self.diagnose()
        step = self.steps_of(self.bundle)["record.diagnose"]
        self.assertTrue(diagnosis.may_open(self.csm, self.pizza, "news", 1))
        self.assertFalse(diagnosis.may_open(self.other, self.pizza, "news", 1))
        self.assertEqual(step.status, "applied")

    def test_a_workspace_that_did_not_switch_it_on_asks_nobody(self):
        patch.stopall()
        self.model()
        with patch("services.a2a.client.httpx.post") as post:
            answer = self.diagnose()
        post.assert_not_called()
        self.assertEqual(answer["ran"]["news_from_scout"], [])
        self.assertNotIn("news", self.steps_of(self.bundle)["record.diagnose"].result["counts"])

    def test_no_news_changes_nothing_else(self):
        self.asked.return_value = []
        self.model()
        with self.on():
            answer = self.diagnose()
        self.assertEqual(answer["ran"]["findings"], ["Health is falling."])

    def test_a_finding_citing_news_that_was_not_given_is_dropped(self):
        self.asked.return_value = []
        with self.on():
            answer = self.diagnose()
        self.assertEqual(answer["ran"]["findings"], ["Health is falling."])
