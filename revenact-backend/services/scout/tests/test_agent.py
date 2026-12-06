"""Unit tier: what the news scout keeps of a grounded answer. No database,
no model: `get_completion` is patched at the agent's boundary."""

from unittest.mock import patch

from django.test import SimpleTestCase

from services.copilot.anthropic_client import CopilotRequestFailed
from services.scout import agent

PAGE = {"title": "twilio.com", "url": "https://example.com/a"}
OTHER = {"title": "fool.com", "url": "https://example.com/b"}
TEXT = "- On 1 May 2026, Twilio raised guidance.\n- On 2 May 2026, Twilio hired a CFO."


def span(text, line, *pages):
    start = text.encode().index(line.encode())
    return {"start": start, "end": start + len(line.encode()), "sources": list(pages)}


class ItemsTests(SimpleTestCase):
    def test_each_line_takes_the_page_google_ties_it_to(self):
        grounding = [
            span(TEXT, "On 1 May 2026, Twilio raised guidance.", PAGE, OTHER),
            span(TEXT, "On 2 May 2026, Twilio hired a CFO.", OTHER),
        ]
        self.assertEqual(
            agent.items(TEXT, grounding),
            [
                {
                    "text": "On 1 May 2026, Twilio raised guidance.",
                    "source": "twilio.com",
                    "url": "https://example.com/a",
                },
                {
                    "text": "On 2 May 2026, Twilio hired a CFO.",
                    "source": "fool.com",
                    "url": "https://example.com/b",
                },
            ],
        )

    def test_a_line_no_page_supports_is_dropped(self):
        grounding = [span(TEXT, "On 2 May 2026, Twilio hired a CFO.", OTHER)]
        self.assertEqual([i["source"] for i in agent.items(TEXT, grounding)], ["fool.com"])
        self.assertEqual(agent.items(TEXT, []), [])

    def test_a_page_that_is_not_https_is_no_page(self):
        bad = {"title": "x", "url": "javascript:alert(1)"}
        grounding = [span(TEXT, "On 1 May 2026, Twilio raised guidance.", bad)]
        self.assertEqual(agent.items(TEXT, grounding), [])

    def test_offsets_are_bytes_so_other_scripts_still_line_up(self):
        text = "- On 1 May 2026, Zürich Café grew.\n- On 2 May 2026, it hired a CFO."
        grounding = [span(text, "On 2 May 2026, it hired a CFO.", PAGE)]
        self.assertEqual(
            [i["text"] for i in agent.items(text, grounding)], ["On 2 May 2026, it hired a CFO."]
        )

    def test_at_most_three_and_prose_is_ignored(self):
        text = "Here you go:\n" + "\n".join(f"- On {n} May 2026, item {n}." for n in range(1, 6))
        grounding = [{"start": 0, "end": len(text.encode()), "sources": [PAGE]}]
        self.assertEqual(len(agent.items(text, grounding)), 3)


class NewsTests(SimpleTestCase):
    def ask(self, text, grounding=()):
        def model(system, messages, **kwargs):
            self.seen = (messages, kwargs)
            kwargs["grounding"].extend(grounding)
            return text

        with patch("services.scout.agent.get_completion", side_effect=model):
            return agent.news("  Twilio   Inc ")

    def test_only_the_name_is_sent_and_the_search_is_grounded(self):
        found = self.ask(TEXT, [span(TEXT, "On 1 May 2026, Twilio raised guidance.", PAGE)])
        messages, kwargs = self.seen
        self.assertEqual(messages, [{"role": "user", "content": "Company: Twilio Inc"}])
        self.assertEqual(kwargs["purpose"], "news_scout")
        self.assertEqual(len(found), 1)

    def test_none_is_no_news(self):
        self.assertEqual(self.ask("NONE"), [])

    def test_a_search_that_fails_is_no_news(self):
        with patch("services.scout.agent.get_completion", side_effect=CopilotRequestFailed("x")):
            self.assertEqual(agent.news("Twilio"), [])

    def test_no_name_is_refused(self):
        with self.assertRaises(ValueError):
            agent.news("   ")

    def test_the_words_name_each_source(self):
        self.assertEqual(agent.words("Twilio", []), "No recent news found about Twilio.")
        item = {"text": "On 1 May 2026, it grew.", "source": "twilio.com", "url": "https://x"}
        self.assertEqual(agent.words("Twilio", [item]), "- On 1 May 2026, it grew. (twilio.com)")
