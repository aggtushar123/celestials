"""Ask Alfred on a task (owner, 2026-12-06): a person asks Alfred to work on a
task on their list. It makes their own waiting item: one diagnosis led by the
task, whose next steps are planned from what it finds. Nothing runs until
they say Yes. The model is a fake."""

from datetime import timedelta

from core.models import AuditEvent
from services.agents import task_bundles
from services.agents.models import AgentBundle, AgentPolicy
from services.agents.tests.ticket_led_fixtures import TicketLedFixture
from services.customers.models import Task

ASK = "/api/v1/tasks/{}/ask-alfred/"
NOTE = "note.create"
SLACK = "slack.reply"


class AskAlfredTests(TicketLedFixture):
    def setUp(self):
        super().setUp()
        self.task = Task.objects.create(
            title="Find out why SSO logins loop",
            description="Admins say they are locked out since the reset.",
            customer=self.pizza,
            assignee=self.csm,
            created_by=self.csm,
            due_date=self.today + timedelta(days=2),
        )

    def ask(self, user=None, task=None):
        return self.client_for(user or self.csm).post(ASK.format((task or self.task).pk))

    def test_it_makes_the_askers_own_item_with_one_diagnosis_waiting(self):
        response = self.ask()
        self.assertEqual(response.status_code, 201, response.content)
        bundle = AgentBundle.objects.get()
        self.assertEqual(
            (bundle.source, bundle.task_id, bundle.routed_to, bundle.routed_user_id),
            ("task", self.task.pk, "person", self.csm.pk),
        )
        self.assertEqual(bundle.title, "Pizza Hut: Find out why SSO logins loop")
        self.assertEqual(bundle.customer_id, self.pizza.pk)
        [step] = bundle.steps.all()
        self.assertEqual((step.kind, step.status), ("record.diagnose", "proposed"))
        self.assertTrue(step.payload["message_led"])
        self.assertEqual(response.json()["bundle_id"], bundle.pk)
        # It asks about the task itself, not the record at large.
        self.assertEqual(
            response.json()["question"],
            'Should I look into "Find out why SSO logins loop" for Pizza Hut?',
        )
        self.assertEqual(step.title, "Look into: Find out why SSO logins loop")
        # The to-do now points to it.
        detail = self.client_for(self.csm).get(f"/api/v1/tasks/{self.task.pk}/").json()
        self.assertEqual(detail["agent_item"]["bundle_id"], bundle.pk)
        meta = AuditEvent.objects.get(action="agent_bundle.made").metadata
        self.assertEqual((meta["source"], meta["kinds"]), ("task", ["record.diagnose"]))
        self.assertNotIn("SSO", str(meta))

    def test_an_item_made_before_the_step_kept_the_task_asks_about_it_too(self):
        from services.metrics.models import AgentAction

        pk = self.ask().json()["bundle_id"]
        step = AgentAction.objects.get(bundle_id=pk)
        AgentAction.objects.filter(pk=step.pk).update(
            payload={k: v for k, v in step.payload.items() if k != "about"}
        )
        detail = self.client_for(self.csm).get(f"/api/v1/tasks/{self.task.pk}/").json()
        self.assertEqual(
            detail["agent_item"]["question"],
            'Should I look into "Find out why SSO logins loop" for Pizza Hut?',
        )

    def test_asking_twice_returns_the_one_waiting(self):
        first = self.ask().json()
        again = self.ask()
        self.assertEqual((again.status_code, again.json()["bundle_id"]), (200, first["bundle_id"]))
        self.assertEqual(AgentBundle.objects.count(), 1)

    def test_the_item_is_the_askers_alone(self):
        pk = self.ask().json()["bundle_id"]
        self.assertEqual(
            self.client_for(self.csm).get(f"/api/v1/agents/bundles/{pk}/").status_code, 200
        )
        # Not their manager's, nor an admin's.
        for other in (self.mona, self.admin):
            self.assertEqual(
                self.client_for(other).get(f"/api/v1/agents/bundles/{pk}/").status_code, 404
            )

    def test_its_source_names_the_task(self):
        pk = self.ask().json()["bundle_id"]
        source = self.client_for(self.csm).get(f"/api/v1/agents/bundles/{pk}/").json()["source"]
        self.assertEqual(
            (source["kind"], source["label"], source["task_id"], source["title"]),
            ("task", "Task", self.task.pk, "Find out why SSO logins loop"),
        )

    def test_yes_diagnoses_from_the_tasks_words_and_plans_what_follows(self):
        pk = self.ask().json()["bundle_id"]
        bundle = AgentBundle.objects.get(pk=pk)
        self.model(plan=[self.step_of(NOTE, title="SSO loop", body="Admins loop.")])
        response = self.run_step(self.csm, bundle, bundle.steps.get())
        self.assertEqual(response.status_code, 200, response.content)
        steps = list(bundle.steps.order_by("position"))
        self.assertEqual([s.kind for s in steps], ["record.diagnose", NOTE])
        self.assertEqual(steps[0].status, "applied")
        self.assertTrue(steps[1].payload["planned"])
        # The task's own words are what was diagnosed and planned from.
        self.assertIn(
            "Find out why SSO logins loop", self.plan_mock.call_args.args[1][0]["content"]
        )
        # No Slack message to answer: no reply is added.
        self.assertNotIn(SLACK, [s.kind for s in steps])

    def test_a_task_with_no_record_a_done_one_and_one_they_cannot_read_are_refused(self):
        todo = Task.objects.create(
            title="Buy milk", assignee=self.csm, created_by=self.csm, due_date=self.today
        )
        response = self.ask(task=todo)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], task_bundles.NO_RECORD)
        Task.objects.filter(pk=self.task.pk).update(status="completed")
        self.assertEqual(self.ask().json()["detail"], task_bundles.DONE)
        Task.objects.filter(pk=self.task.pk).update(status="pending")
        # Dana can't open Pizza Hut: the task reads as missing.
        self.assertEqual(self.ask(user=self.other).status_code, 404)
        self.assertFalse(AgentBundle.objects.exists())

    def test_with_the_diagnosis_on_never_alfred_says_so(self):
        AgentPolicy.objects.update_or_create(
            organisation=self.org, defaults={"levels": {"cs": {"record.diagnose": "never"}}}
        )
        response = self.ask()
        self.assertEqual((response.status_code, response.json()["detail"]), (400, task_bundles.OFF))

    def test_deleting_the_task_keeps_the_item(self):
        pk = self.ask().json()["bundle_id"]
        self.task.delete()
        bundle = AgentBundle.objects.get(pk=pk)
        self.assertIsNone(bundle.task_id)
        source = self.client_for(self.csm).get(f"/api/v1/agents/bundles/{pk}/").json()["source"]
        self.assertEqual((source["kind"], source["task_id"], source["title"]), ("task", None, ""))
