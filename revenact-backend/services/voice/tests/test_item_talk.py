"""Owner report, 2026-12-06: by voice Alfred could not say what an item was,
answered a question with "answer yes or no", took a bare Yes as a choice, took
"gas" as yes, and asked for "confirm" on a Slack reply nobody had heard.

Integration tier: a Slack message's bundle through the spoken tools. The
model is patched."""

import json
from unittest.mock import patch

from django.test import override_settings

from services.agents import slack_bundles
from services.agents.tests.slack_bundle_fixtures import MODEL, SlackBundleFixture
from services.voice.gate import Gate
from services.voice.tools import WHICH, YES_OR_NO, Voice

ASK = "Can you create a Jira ticket for the SSO failure and tell me when it is done?"
PLAN = {
    "title": "Pizza Hut: SSO fails after 2.4",
    "reason": "Faiz asks for a Jira issue about the SSO failure.",
    "jira": {
        "use": True,
        "summary": "Pizza Hut: SSO fails after 2.4",
        "description": "Admins are locked out since the 2.4 release.",
        "priority": "high",
    },
    "reply": {
        "use": True,
        "text": "Thanks Faiz, looking now.",
        "text_with_issue": "Thanks Faiz, logged as {issue}.",
    },
}


@override_settings(SLACK_JIRA_PROJECT="KAN")
class ItemTalkTests(SlackBundleFixture):
    def setUp(self):
        super().setUp()
        self.slack_connector()
        self.jira_connector(project="")
        row = self.slack_row(self.csm, self.pizza, text=ASK)
        with patch(MODEL, return_value=json.dumps(PLAN)):
            self.bundle = slack_bundles.propose(row, self.csm).bundle
        self.ref = f"bundle:{self.bundle.pk}"
        self.gate = Gate()
        self.voice = Voice(self.csm, self.gate)

    def say(self, text):
        self.gate.answered()
        self.gate.hear(text)

    def answer(self, word="yes", **more):
        return self.voice.call("answer", {"ref": self.ref, "answer": word, **more})

    def test_an_item_says_what_it_is_who_asked_and_where_each_option_leads(self):
        state = self.voice.call("open_item", {"ref": self.ref})
        self.assertEqual(state["question"], "What should I do?")
        self.assertEqual(state["about"], "Faiz asks for a Jira issue about the SSO failure.")
        self.assertEqual((state["asked"]["in"], state["asked"]["said"]), ("Slack", ASK))
        options = {option["key"]: option for option in state["options"]}
        self.assertEqual(sorted(options), ["diagnose", "task"])
        self.assertEqual(len(options["task"]["then"]), 2)
        self.assertTrue(options["diagnose"]["then"])

    def test_a_question_is_not_an_answer_and_runs_nothing(self):
        self.say("What is supposed to be done?")
        refused = self.answer("what is supposed to be done")
        self.assertEqual(refused, {"error": YES_OR_NO})
        self.assertIn("answer it", YES_OR_NO)
        self.assertEqual(self.bundle.steps.get(kind="message.choose").status, "proposed")

    def test_a_bare_yes_to_what_should_i_do_picks_nothing(self):
        self.say("Yes.")
        asked = self.answer()
        self.assertTrue(asked["which"])
        self.assertEqual(asked["note"], WHICH)
        self.assertEqual(len(asked["options"]), 2)
        self.assertEqual(self.bundle.steps.get(kind="message.choose").status, "proposed")

    def test_a_choice_says_what_was_chosen_and_what_the_step_would_do(self):
        self.say("Create the Jira issue.")
        chosen = self.answer(choice="task")
        self.assertEqual(chosen["chose"], "Create the Jira issue")
        self.assertEqual(chosen["this_step"]["about"], "Pizza Hut: SSO fails after 2.4")
        self.assertEqual(
            chosen["this_step"]["words"], "Admins are locked out since the 2.4 release."
        )
        self.assertEqual(len(chosen["after_it"]), 1)

    def test_a_misheard_word_is_never_a_yes(self):
        self.say("Create the Jira issue.")
        self.answer(choice="task")
        self.say("gas")
        heard = self.answer()
        self.assertTrue(heard["unclear"])
        self.assertIn('"gas"', heard["note"])
        self.assertIsNone(self.gate.pending)
        self.assertEqual(self.bundle.steps.get(kind="jira.create").status, "proposed")
        for said in ("Yes.", "haan", "yes please", "go ahead and create that one", "हाँ"):
            with self.subTest(said):
                self.say(said)
                self.assertTrue(self.answer()["needs_confirmation"])

    def test_what_leaves_alfred_is_heard_before_confirm_is_asked(self):
        self.say("Create the Jira issue.")
        self.answer(choice="task")
        self.say("yes")
        held = self.answer()
        self.assertTrue(held["needs_confirmation"])
        self.assertEqual(held["what"]["about"], "Pizza Hut: SSO fails after 2.4")
        self.assertEqual(held["what"]["words"], "Admins are locked out since the 2.4 release.")
        self.assertNotIn("draft", held)
