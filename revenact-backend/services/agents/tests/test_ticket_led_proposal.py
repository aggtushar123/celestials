"""Guided diagnose demo D1 (GD-1 to GD-4): a Slack message naming a ticket
is titled from it; one that also asks for a diagnosis gets the lone
ticket-led diagnosis, asked as "Should I diagnose?" with the health drop as
its context. The model is a fake."""

import json
from types import SimpleNamespace
from unittest.mock import patch

from services.agents import slack_bundles
from services.agents.registry import REGISTRY
from services.agents.tests.slack_bundle_fixtures import BUNDLE
from services.agents.tests.slack_bundle_fixtures import MODEL as SLACK_MODEL
from services.agents.tests.test_guided_proposals import fell
from services.agents.tests.ticket_led_fixtures import ASK, TITLE, TicketLedFixture

TRIO = ["record.diagnose", "mail.compose", "mail.send_draft"]
ANSWER = {
    "title": "Pizza Hut: SSO is broken",
    "reason": "Carl is asked to look into Pizza Hut's SSO.",
    "urgent": True,
    "rescue": {"use": True},
    "task": {"use": True, "title": "Call Pizza Hut", "due_in_days": 1},
}
CHOOSE = "message.choose"


class TicketLedTitleTests(TicketLedFixture):
    def propose(self, text, answer=ANSWER):
        row = self.slack_row(self.csm, self.pizza, text=text)
        with patch(SLACK_MODEL, return_value=json.dumps(answer)):
            return slack_bundles.propose(row, self.csm).bundle

    def test_a_named_ticket_titles_the_bundle(self):
        self.assertEqual(self.propose(ASK).title, TITLE)

    def test_without_a_named_ticket_the_model_titles_it_as_before(self):
        bundle = self.propose("Pizza Hut is unhappy, can you please diagnose?")
        self.assertEqual(bundle.title, "Pizza Hut: SSO is broken")

    def test_a_ticket_the_sender_may_not_read_titles_nothing(self):
        type(self.named).objects.filter(pk=self.named.pk).update(department="analytics")
        self.assertEqual(self.propose(ASK).title, "Pizza Hut: SSO is broken")


class TicketLedProposalTests(TicketLedFixture):
    """With Slack message choices (2026-10-19) the model's steps (the task
    track) and the diagnosis (the diagnose track) both follow the choice."""

    def propose(self, text, answer=ANSWER):
        row = self.slack_row(self.csm, self.pizza, text=text)
        with patch(SLACK_MODEL, return_value=json.dumps(answer)):
            return slack_bundles.propose(row, self.csm).bundle

    def kinds(self, bundle):
        return [s.kind for s in bundle.steps.order_by("position")]

    def diagnose_json(self, bundle):
        body = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()
        return next(s for s in body["steps"] if s["kind"] == "record.diagnose")

    def test_a_named_ticket_and_a_diagnosis_place_the_lone_diagnosis(self):
        fell(self.pizza)
        bundle = self.propose(ASK)
        self.assertEqual(self.kinds(bundle), [CHOOSE, "task.create", "record.diagnose"])
        step = bundle.steps.get(kind="record.diagnose")
        self.assertEqual(step.payload["named_ticket_id"], self.named.pk)
        self.assertEqual(bundle.steps.get(kind=CHOOSE).payload["primary"], "diagnose")
        self.assertEqual(bundle.priority, "high")

    def test_the_word_alone_asks_for_it_when_the_model_did_not(self):
        answer = {**ANSWER, "rescue": {"use": False}}
        bundle = self.propose(ASK, answer)
        self.assertEqual(self.kinds(bundle), [CHOOSE, "task.create", "record.diagnose"])
        self.assertEqual(bundle.steps.get(kind=CHOOSE).payload["primary"], "diagnose")

    def test_without_a_named_ticket_the_trio_stands_as_before(self):
        bundle = self.propose("Pizza Hut is unhappy, can you please diagnose?")
        self.assertEqual(self.kinds(bundle), [CHOOSE, "task.create", "record.diagnose"])

    def test_a_named_ticket_without_a_diagnosis_puts_the_task_first(self):
        answer = {**ANSWER, "rescue": {"use": False}}
        bundle = self.propose("Can you call them about PH-4101?", answer)
        self.assertEqual(self.kinds(bundle), [CHOOSE, "task.create", "record.diagnose"])
        self.assertEqual(bundle.steps.get(kind=CHOOSE).payload["primary"], "task")
        self.assertEqual(bundle.title, TITLE)

    def test_it_asks_should_i_diagnose_with_the_health_drop_as_context(self):
        fell(self.pizza)
        bundle = self.propose(ASK)
        step = self.diagnose_json(bundle)
        self.assertEqual(step["question"], "Should I diagnose?")
        self.assertEqual(
            step["preview"]["diagnose"]["context"], "Pizza Hut's health dropped from 7.8 to 6.1."
        )
        self.assertIsNone(step["preview"]["diagnose"]["related"])
        self.assertIsNone(step["preview"]["diagnose"]["facts"])

    def test_todays_question_and_no_context_without_a_named_ticket(self):
        fell(self.pizza)
        bundle = self.propose("Pizza Hut is unhappy, can you please diagnose?")
        step = self.diagnose_json(bundle)
        self.assertEqual(
            step["question"], "Pizza Hut's health dropped from 7.8 to 6.1. Should I diagnose?"
        )
        self.assertIsNone(step["preview"]["diagnose"]["context"])

    def test_validate_keeps_only_a_ticket_on_the_steps_own_record(self):
        validate = REGISTRY["record.diagnose"].validate
        ctx = SimpleNamespace(thread_ref=None, slack_message={"id": 1})
        row = {"ref": f"customer:{self.pizza.pk}", "kind": "customer"}
        self.assertEqual(
            validate({"named_ticket_id": self.named.pk}, row, ctx, [])["named_ticket_id"],
            self.named.pk,
        )
        elsewhere = {"ref": f"customer:{self.globex.pk}", "kind": "customer"}
        self.assertNotIn(
            "named_ticket_id", validate({"named_ticket_id": self.named.pk}, elsewhere, ctx, [])
        )
        self.assertNotIn("named_ticket_id", validate({"named_ticket_id": True}, row, ctx, []))
