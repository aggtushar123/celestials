"""Slack message choices (owner, 2026-10-19,
docs/superpowers/specs/2026-10-19-slack-message-choices-design.md): every Slack
message bundle opens with "What should I do?": do what was asked, diagnose
first, chat (the Ask pane) or not now. Both tracks are placed up front; the
choice keeps one and skips the other. The model is a fake."""

import json
from datetime import date
from unittest.mock import patch

from django.test import override_settings

from core.models import AuditEvent
from services.agents import guided, slack_bundles
from services.agents.tests.slack_bundle_fixtures import BUNDLE, MODEL, SlackBundleFixture

STEP_RUN = "/api/v1/agents/bundles/{}/steps/{}/run/"
TRIO = ["record.diagnose", "mail.compose", "mail.send_draft"]
JIRA = {
    "title": "Pizza Hut: SSO fails after 2.4",
    "reason": "Faiz asks for a Jira issue about the SSO failure.",
    "jira": {
        "use": True,
        "summary": "Pizza Hut: SSO fails after 2.4",
        "description": "Admins are locked out since the 2.4 release.",
        "priority": "high",
    },
}
NOTHING = {"title": "Pizza Hut: question", "reason": "Faiz asks how Pizza Hut is doing."}


@override_settings(SLACK_JIRA_PROJECT="KAN")
class MessageChoiceTests(SlackBundleFixture):
    def setUp(self):
        super().setUp()
        self.chat = self.slack_connector()
        self.tracker = self.jira_connector(project="")

    def propose(self, text, answer):
        row = self.slack_row(self.csm, self.pizza, text=text)
        with patch(MODEL, return_value=json.dumps(answer)):
            return slack_bundles.propose(row, self.csm).bundle

    def steps(self, bundle):
        return list(bundle.steps.order_by("position"))

    def choose(self, bundle, choice):
        step = bundle.steps.get(kind="message.choose")
        return self.client_for(self.csm).post(
            STEP_RUN.format(bundle.pk, step.pk), {"fields": {"choice": choice}}, format="json"
        )

    def test_a_task_message_asks_what_to_do_with_both_tracks_doing_it_first(self):
        bundle = self.propose("Can you create a Jira ticket for the SSO failure?", JIRA)
        steps = self.steps(bundle)
        self.assertEqual(
            [s.kind for s in steps], ["message.choose", "jira.create", "record.diagnose"]
        )
        self.assertEqual(
            [s.payload.get("track") for s in steps[1:]],
            ["task", "diagnose"],
        )
        choose = steps[0]
        self.assertEqual(
            choose.payload["options"],
            [
                {"key": "task", "label": "Create the Jira issue"},
                {"key": "diagnose", "label": "Diagnose first"},
            ],
        )
        self.assertEqual(choose.payload["primary"], "task")
        self.assertTrue(guided.is_guided(steps))
        self.assertEqual(guided.question(choose, self.pizza, self.csm), "What should I do?")

    def test_a_problem_puts_diagnosing_first(self):
        bundle = self.propose("Pizza Hut is unhappy, can you look into it?", JIRA)
        self.assertEqual(bundle.steps.get(kind="message.choose").payload["primary"], "diagnose")

    def test_a_question_with_nothing_to_do_still_asks_with_chat_first(self):
        bundle = self.propose("How is Pizza Hut doing these days?", NOTHING)
        steps = self.steps(bundle)
        # Diagnosing is always offered on a matched record; chat leads for a plain question.
        self.assertEqual([s.kind for s in steps], ["message.choose", "record.diagnose"])
        self.assertEqual(steps[0].payload["primary"], "chat")
        self.assertEqual(
            steps[0].payload["options"], [{"key": "diagnose", "label": "Diagnose first"}]
        )

    def test_the_step_json_carries_the_choice(self):
        bundle = self.propose("Can you create a Jira ticket for the SSO failure?", JIRA)
        body = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()
        first = body["steps"][0]
        self.assertEqual(first["kind"], "message.choose")
        self.assertEqual(first["question"], "What should I do?")
        self.assertEqual(first["preview"]["choose"]["primary"], "task")
        self.assertIsNone(first["preview"]["choose"]["chosen"])
        self.assertEqual(body["next_step"], first["id"])

    def test_choosing_the_task_skips_the_diagnosis(self):
        bundle = self.propose("Can you create a Jira ticket for the SSO failure?", JIRA)
        response = self.choose(bundle, "task")
        self.assertEqual(response.status_code, 200, response.content)
        steps = self.steps(bundle)
        self.assertEqual(
            [(s.kind, s.status) for s in steps],
            [
                ("message.choose", "applied"),
                ("jira.create", "proposed"),
                ("record.diagnose", "skipped"),
            ],
        )
        self.assertEqual(steps[2].result["note"], "Not chosen.")
        body = response.json()["bundle"]
        self.assertEqual(body["next_step"], steps[1].pk)
        self.assertEqual(body["steps"][0]["preview"]["choose"]["chosen"], "task")
        event = AuditEvent.objects.get(action="agent_bundle.chosen")
        self.assertEqual((event.metadata["choice"], event.metadata["skipped"]), ("task", 1))

    def test_choosing_to_diagnose_skips_the_task(self):
        bundle = self.propose("Can you create a Jira ticket for the SSO failure?", JIRA)
        self.assertEqual(self.choose(bundle, "diagnose").status_code, 200)
        steps = self.steps(bundle)
        self.assertEqual(steps[1].status, "skipped")
        self.assertEqual([s.status for s in steps[2:]], ["proposed"])

    def test_a_choice_not_offered_is_refused(self):
        bundle = self.propose("How is Pizza Hut doing these days?", NOTHING)
        response = self.choose(bundle, "task")
        self.assertEqual(response.status_code, 400)
        choose = bundle.steps.get(kind="message.choose")
        self.assertEqual(
            response.json()["steps"][str(choose.pk)]["choice"], ["Choose one of the options."]
        )
        self.assertEqual(choose.status, "proposed")

    def test_without_the_diagnosis_offered_only_the_task_is(self):
        from services.agents.models import AgentPolicy

        AgentPolicy.objects.update_or_create(
            organisation=self.org, defaults={"levels": {"cs": {"record.diagnose": "never"}}}
        )
        bundle = self.propose("Can you create a Jira ticket for the SSO failure?", JIRA)
        steps = self.steps(bundle)
        self.assertEqual([s.kind for s in steps], ["message.choose", "jira.create"])
        self.assertEqual(
            steps[0].payload["options"], [{"key": "task", "label": "Create the Jira issue"}]
        )

    def test_the_choice_is_always_ask_and_never_in_the_grid(self):
        from services.agents import policy
        from services.agents.models import AgentPolicy

        prefs, _ = AgentPolicy.objects.update_or_create(
            organisation=self.org, defaults={"levels": {"cs": {"message.choose": "never"}}}
        )
        self.assertEqual(policy.level(prefs, "cs", "message.choose"), "ask")
        self.assertNotIn("message.choose", policy.grid(prefs)["cs"])
        bundle = self.propose("Can you create a Jira ticket for the SSO failure?", JIRA)
        self.assertEqual(self.choose(bundle, "task").status_code, 200)


class TaggedCopyTests(SlackBundleFixture):
    """Owner report (2026-10-19): a tag gave Jesh a to-do and, apart from it, an
    item; the to-do never said so, and the item proposed a second to-do."""

    TASK = {
        "title": "Pizza Hut: health check",
        "reason": "Mona asks for a health check.",
        "task": {"use": True, "title": "Call Pizza Hut", "due_in_days": 1},
    }

    def tagged(self):
        from services.customers.models import Task

        task = Task.objects.create(
            title="Give a health check for Pizza Hut",
            customer=self.pizza,
            assignee=self.csm,
            created_by=self.mona,
            due_date=date(2026, 10, 26),
        )
        row = self.slack_row(
            self.csm,
            self.pizza,
            text="Can you give a health check?",
            handed_from=self.mona,
            task=task,
        )
        return task, row

    def test_a_tagged_copy_is_never_offered_a_second_to_do(self):
        _, row = self.tagged()
        with patch(MODEL, return_value=json.dumps(self.TASK)) as model:
            bundle = slack_bundles.propose(row, self.csm).bundle
        self.assertNotIn("task", model.call_args.kwargs["response_schema"]["properties"])
        self.assertNotIn("task.create", bundle.steps.values_list("kind", flat=True))

    def test_the_to_do_points_to_its_item_for_its_assignee_alone(self):
        task, row = self.tagged()
        with patch(MODEL, return_value=json.dumps(self.TASK)):
            bundle = slack_bundles.propose(row, self.csm).bundle
        body = self.client_for(self.csm).get(f"/api/v1/tasks/{task.pk}/").json()
        self.assertEqual(
            body["agent_item"],
            {"bundle_id": bundle.pk, "title": bundle.title, "question": "What should I do?"},
        )
        # Anyone else who reads the to-do sees no item: it is Carl's alone.
        other = self.client_for(self.admin).get(f"/api/v1/tasks/{task.pk}/").json()
        self.assertIsNone(other["agent_item"])
        # Once the item is decided, the to-do points nowhere.
        type(bundle).objects.filter(pk=bundle.pk).update(status="rejected")
        body = self.client_for(self.csm).get(f"/api/v1/tasks/{task.pk}/").json()
        self.assertIsNone(body["agent_item"])
