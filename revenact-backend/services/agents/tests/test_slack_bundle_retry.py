"""A Slack message whose first model answer is not JSON is asked about once
more (owner, 2026-12-06): in production one such answer left a bug report
with no item at all."""

import json
from unittest.mock import patch

from django.test import override_settings

from services.agents import slack_bundles
from services.agents.tests.slack_bundle_fixtures import MODEL, SlackBundleFixture
from services.metrics.models import AgentAction

ANSWER = {
    "title": "Pizza Hut: renewal summary",
    "reason": "Faiz asks for the renewal summary.",
    "reply": {"use": True, "text": "On it.", "text_with_issue": "Logged as {issue}."},
}


class RetryTests(SlackBundleFixture):
    def setUp(self):
        super().setUp()
        self.slack_connector()
        self.row = self.slack_row(self.csm, self.pizza, text="Can you reply to this?")

    def test_an_answer_that_is_not_json_is_asked_for_again(self):
        with patch(MODEL, side_effect=["", json.dumps(ANSWER)]) as model:
            outcome = slack_bundles.propose(self.row, self.csm)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(outcome.state, "made")
        self.assertIsNotNone(outcome.bundle)

    def test_twice_not_json_is_a_failure_and_no_third_ask(self):
        with patch(MODEL, side_effect=['{"title": "cut o', "", json.dumps(ANSWER)]) as model:
            with self.assertLogs("services.agents.slack_bundles", level="WARNING") as logs:
                outcome = slack_bundles.propose(self.row, self.csm)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(outcome.state, "failed")
        # SOC2:LOG-01 the size of the answer, never its words
        self.assertIn("(16 characters)", logs.output[0])
        self.assertNotIn("cut o", " ".join(logs.output))


LONG = "Webhook deliveries to Pizza Hut are failing. " * 400
RAN_ON = {
    "title": "Pizza Hut: webhook failures",
    "reason": "Faiz reports failing webhooks.",
    "jira": {
        "use": True,
        "summary": "Pizza Hut: webhook deliveries failing " + "since yesterday evening " * 12,
        "description": LONG,
        "priority": "High",
    },
    "reply": {"use": True, "text": "On it.", "text_with_issue": "Logged as {issue}."},
}


@override_settings(SLACK_JIRA_PROJECT="KAN")
class MendedIssueTests(SlackBundleFixture):
    """An answer that broke a Jira limit keeps its Jira step (2026-12-06)."""

    def setUp(self):
        super().setUp()
        self.slack_connector()
        self.jira_connector(project="")
        self.row = self.slack_row(self.csm, self.pizza, text="Webhooks are failing, log it.")

    def test_a_jira_answer_that_ran_on_is_cut_and_kept(self):
        with patch(MODEL, return_value=json.dumps(RAN_ON)):
            with self.assertLogs("services.agents.slack_bundles", level="WARNING") as logs:
                bundle = slack_bundles.propose(self.row, self.csm).bundle
        issue = AgentAction.objects.get(bundle=bundle, kind="jira.create")
        self.assertLessEqual(len(issue.payload["summary"]), 200)
        self.assertFalse(issue.payload["summary"].endswith(" "))
        description = issue.payload["description"]
        self.assertLessEqual(len(description), slack_bundles.ISSUE_DESCRIPTION)
        self.assertTrue(description.endswith("failing."))
        self.assertEqual(issue.payload["priority"]["name"], "High")
        # SOC2:LOG-01 which fields were mended, never their words
        self.assertIn("priority, summary, description", logs.output[0])
        self.assertNotIn("Webhook", logs.output[0])

    def test_a_priority_that_is_none_of_the_three_is_left_out(self):
        answer = {**RAN_ON, "jira": {"use": True, "summary": "Webhooks fail", "priority": "P1"}}
        with patch(MODEL, return_value=json.dumps(answer)):
            bundle = slack_bundles.propose(self.row, self.csm).bundle
        issue = AgentAction.objects.get(bundle=bundle, kind="jira.create")
        self.assertIsNone(issue.payload["priority"])

    def test_the_model_is_held_to_the_three_priorities(self):
        with patch(MODEL, return_value=json.dumps(RAN_ON)) as model:
            slack_bundles.propose(self.row, self.csm)
        jira = model.call_args.kwargs["response_schema"]["properties"]["jira"]["properties"]
        self.assertEqual(jira["priority"]["enum"], ["high", "medium", "low"])

    def test_the_answers_shape_is_ordered_and_its_text_is_limited(self):
        with patch(MODEL, return_value=json.dumps(RAN_ON)) as model:
            slack_bundles.propose(self.row, self.csm)
        shape = model.call_args.kwargs["response_schema"]
        self.assertEqual(shape["propertyOrdering"][:3], ["title", "reason", "urgent"])
        jira = shape["properties"]["jira"]
        # The title is written before the description, never after it.
        self.assertEqual(jira["propertyOrdering"], ["use", "summary", "description", "priority"])
        self.assertEqual(
            (
                jira["properties"]["summary"]["maxLength"],
                jira["properties"]["description"]["maxLength"],
            ),
            (120, 1200),
        )
        reply = shape["properties"]["reply"]
        self.assertEqual(reply["propertyOrdering"], ["use", "text", "text_with_issue"])


class PlanShapeTests(SlackBundleFixture):
    """The plan after a diagnosis is held to an order and to lengths too."""

    def test_the_plans_shape_is_ordered_and_limited(self):
        from services.agents import diagnose_plan

        K = AgentAction.Kind
        shape = diagnose_plan.schema([K.JIRA_CREATE, K.SLACK_REPLY, K.TASK_CREATE])
        steps = shape["properties"]["steps"]
        self.assertEqual(steps["maxItems"], diagnose_plan.MOST + 3)
        step = steps["items"]
        self.assertEqual(
            step["propertyOrdering"][:4], ["kind", "summary", "description", "priority"]
        )
        self.assertEqual(step["propertyOrdering"][-1], "cites")
        self.assertEqual(step["properties"]["summary"]["maxLength"], 200)
        self.assertEqual(step["properties"]["text"]["maxLength"], 600)
        self.assertEqual(step["properties"]["priority"]["enum"], ["high", "medium", "low"])
