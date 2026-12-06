"""Integration tier: an escalation's Slack reply says what the run did
(live 2026-12-05: "Thanks Tushar. Logged as KAN-4 with Jesh" went out under
Tushar's name with the issue unassigned and Jesh's to-do expired), and a
to-do proposed as "in N days" is still made after its first date passed."""

from datetime import timedelta

from django.test import override_settings

from services.agents.tests.outside_fixtures import OutsideFixture
from services.connectors.tests.test_slack_link_views import ON, slack_link_for
from services.customers.models import Task
from services.work.clock import today_for

LOGGED = "Logged as SUP-1 (https://acme.atlassian.net/browse/SUP-1)"
REPLY = f"Thanks Faiz. {LOGGED} with Carl CSM (Customer Success)."


@override_settings(**ON)
class ReplyAsItWentTests(OutsideFixture):
    def setUp(self):
        super().setUp()
        self.support = self.slack_connector()
        self.conversation, self.thread = self.slack_thread(self.pizza, self.support)
        self.today = today_for(self.csm.organisation)

    def todo(self, **extra):
        return {
            "title": "Pizza Hut: login loop",
            "assignee_id": self.csm.pk,
            "assignee_name": self.csm.name,
            "due_date": (self.today - timedelta(days=1)).isoformat(),
            "priority": "high",
            **extra,
        }

    def run_with(self, todo, text=REPLY):
        bundle = self.outside_bundle(
            self.thread,
            ("task.create", todo),
            ("slack.reply", self.slack_payload(self.conversation, self.support, text=text)),
        )
        response = self.run_all_steps(self.csm, bundle)
        self.assertEqual(response.status_code, 200, response.data)
        return bundle

    def test_a_to_do_due_in_days_is_made_after_its_first_date_passed(self):
        bundle = self.run_with(self.todo(due_in_days=3))
        step = bundle.steps.get(kind="task.create")
        self.assertEqual(step.status, "applied")
        task = Task.objects.get(pk=step.result["task_id"])
        self.assertEqual(task.due_date, self.today + timedelta(days=3))
        self.assertEqual(self.slack.posts[-1]["text"], REPLY)

    def test_a_date_a_person_chose_still_expires(self):
        bundle = self.run_with(self.todo())
        self.assertEqual(bundle.steps.get(kind="task.create").status, "expired")

    def test_the_reply_names_no_owner_when_nothing_gave_them_the_work(self):
        bundle = self.run_with(self.todo())
        self.assertEqual(self.slack.posts[-1]["text"], f"Thanks Faiz. {LOGGED}.")
        # The step keeps what was posted.
        self.assertEqual(
            bundle.steps.get(kind="slack.reply").payload["text"], f"Thanks Faiz. {LOGGED}."
        )

    def test_the_person_who_asked_does_not_thank_themselves(self):
        # The thread's first message is U0FAIZ's; the runner posts as that Slack user.
        slack_link_for(self.csm, slack_user_id="U0FAIZ")
        self.run_with(self.todo(due_in_days=3))
        self.assertEqual(
            self.slack.posts[-1]["text"], f"{LOGGED} with Carl CSM (Customer Success)."
        )

    def test_someone_else_posting_still_thanks_them(self):
        slack_link_for(self.csm, slack_user_id="U0CARL")
        self.run_with(self.todo(due_in_days=3))
        self.assertEqual(self.slack.posts[-1]["text"], REPLY)

    def test_any_other_reply_is_posted_as_written(self):
        self.run_with(self.todo(), text="We're on it: the fix ships Friday.")
        self.assertEqual(self.slack.posts[-1]["text"], "We're on it: the fix ships Friday.")
