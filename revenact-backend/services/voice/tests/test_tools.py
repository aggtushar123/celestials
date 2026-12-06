"""Integration tier: Alfred's spoken tools against a real database, through
the same functions the web and the phone call. The model is patched; mail
goes to the fixture's in-memory Gmail."""

from unittest.mock import patch

from core.models import AuditEvent
from services.agents.tests.guided_fixtures import GuidedFixture
from services.voice.gate import Gate
from services.voice.tools import NO_DRAFT, NO_ITEM, NOT_SENT, TOOLS, YES_OR_NO, Voice

REWRITE = "services.voice.tools.get_completion"


class VoiceToolsTests(GuidedFixture):
    def setUp(self):
        super().setUp()
        self.bundle = self.guided_bundle()
        self.ref = f"bundle:{self.bundle.pk}"
        self.model()
        self.gate = Gate()
        self.voice = Voice(self.csm, self.gate)

    def say(self, text):
        """The person speaks: Alfred's last turn is over and this one is heard."""
        self.gate.answered()
        self.gate.hear(text)

    def yes(self):
        return self.voice.call("answer", {"ref": self.ref, "answer": "yes"})

    def to_the_send(self):
        self.say("yes")
        self.yes()
        self.say("yes")
        self.yes()
        self.say("yes, send it")
        return self.yes()

    def test_the_brief_names_what_is_waiting_on_the_person(self):
        brief = self.voice.call("whats_waiting", {})
        self.assertEqual(brief["waiting"], 1)
        [item] = brief["items"]
        self.assertEqual((item["ref"], item["customer"]), (self.ref, "Pizza Hut"))
        self.assertTrue(item["sends_outside"])

    def test_the_brief_is_three_items_with_the_urgent_one_first(self):
        from services.agents.models import AgentBundle

        for _ in range(4):
            self.guided_bundle()
        AgentBundle.objects.filter(pk=self.bundle.pk).update(priority=AgentBundle.Priority.HIGH)
        brief = self.voice.call("whats_waiting", {})
        self.assertEqual((brief["waiting"], len(brief["items"])), (5, 3))
        self.assertEqual(
            (brief["items"][0]["ref"], brief["items"][0]["priority"]), (self.ref, "high")
        )

    def test_someone_else_finds_nothing_and_cannot_open_it(self):
        dana = Voice(self.other, Gate())
        self.assertEqual(dana.call("whats_waiting", {})["items"], [])
        self.assertEqual(dana.call("open_item", {"ref": self.ref}), {"error": NO_ITEM})
        self.assertEqual(
            dana.call("answer", {"ref": self.ref, "answer": "yes"}), {"error": NO_ITEM}
        )
        self.assertEqual(self.steps_of(self.bundle)["record.diagnose"].status, "proposed")

    def test_opening_it_asks_the_first_question(self):
        state = self.voice.call("open_item", {"ref": self.ref})
        self.assertEqual(state["customer"], "Pizza Hut")
        self.assertIn("diagnose", state["question"].lower())
        self.assertNotIn("sends_outside", state)

    def test_a_plain_bundle_says_what_its_steps_would_write(self):
        _conversation, thread = self.slack_thread(self.pizza, ts="1760339999.000200")
        plain = self.outside_bundle(
            thread, ("note.create", {"title": "Call Ann", "body": "She asked for Friday."})
        )
        state = self.voice.call("open_item", {"ref": f"bundle:{plain.pk}"})
        self.assertEqual(state["question"], "Should I run these steps?")
        self.assertEqual(
            state["steps"],
            [{"does": "File a note", "about": "Call Ann", "words": "She asked for Friday."}],
        )
        self.assertFalse(state["sends_outside"])

    def test_yes_runs_the_diagnosis_and_asks_the_next_question(self):
        self.say("yes, diagnose it")
        answer = self.yes()
        self.assertEqual(answer["ran"]["diagnosis"], "Pizza Hut can't log in and is losing trust.")
        self.assertEqual(answer["ran"]["findings"], ["Health is falling."])
        self.assertEqual(answer["question"], "Should I write an email to save Pizza Hut?")
        self.assertEqual(self.steps_of(self.bundle)["record.diagnose"].status, "applied")

    def test_an_unclear_answer_runs_nothing(self):
        for word in ("", "maybe", "hmm", None):
            self.assertEqual(
                self.voice.call("answer", {"ref": self.ref, "answer": word}),
                {"error": YES_OR_NO},
            )
        self.assertEqual(self.steps_of(self.bundle)["record.diagnose"].status, "proposed")

    def test_yes_to_sending_sends_nothing(self):
        held = self.to_the_send()
        self.assertTrue(held["needs_confirmation"])
        self.assertEqual(held["say"], NOT_SENT)
        self.assertEqual(held["draft"]["subject"], "Our plan for your login issues")
        self.assertEqual(self.mail.sent, [])
        self.assertEqual(self.steps_of(self.bundle)["mail.send_draft"].status, "proposed")

    def test_the_model_cannot_confirm_in_the_turn_that_asked(self):
        self.to_the_send()
        refused = self.voice.call("confirm", {"ref": self.ref})
        self.assertFalse(refused["confirmed"])
        self.assertEqual(self.mail.sent, [])

    def test_a_later_turn_without_the_word_sends_nothing(self):
        self.to_the_send()
        self.say("yes please")
        self.assertFalse(self.voice.call("confirm", {"ref": self.ref})["confirmed"])
        self.assertEqual(self.mail.sent, [])

    def test_saying_confirm_sends_it_once(self):
        self.to_the_send()
        self.say("Confirm.")
        sent = self.voice.call("confirm", {"ref": self.ref})
        self.assertTrue(sent["confirmed"])
        self.assertEqual(sent["ran"], {"sent_to": "Ann Lee"})
        self.assertEqual(len(self.mail.sent), 1)
        self.assertEqual(self.fresh_bundle(self.bundle).status, "done")
        again = self.voice.call("confirm", {"ref": self.ref})
        self.assertFalse(again["confirmed"])
        self.assertEqual(len(self.mail.sent), 1)

    def test_the_confirm_button_sends_without_words(self):
        self.to_the_send()
        sent = self.voice.call("confirm", {"ref": self.ref}, pressed=True)
        self.assertTrue(sent["confirmed"])
        self.assertEqual(len(self.mail.sent), 1)

    def test_what_ran_is_audited_as_the_person(self):
        self.say("yes")
        self.yes()
        event = AuditEvent.objects.filter(action="agent_bundle.run_started").latest("id")
        self.assertEqual(event.actor, self.csm)

    def test_a_draft_is_changed_by_voice_and_must_be_confirmed_again(self):
        self.to_the_send()
        self.say("make it shorter")
        with patch(REWRITE, return_value="Hi Ann,\n\nShort.") as rewrite:
            changed = self.voice.call(
                "change_draft", {"ref": self.ref, "instruction": "make it shorter"}
            )
        self.assertTrue(changed["changed"])
        self.assertEqual(changed["draft"]["body"], "Hi Ann,\n\nShort.")
        self.assertEqual(rewrite.call_args.kwargs["purpose"], "voice_edit")
        self.assertEqual(rewrite.call_args.kwargs["user"], self.csm)
        # The old Yes was for the old words.
        self.assertIsNone(self.gate.pending)
        self.say("confirm")
        self.assertFalse(self.voice.call("confirm", {"ref": self.ref})["confirmed"])
        self.assertEqual(self.mail.sent, [])
        self.say("yes, send it")
        self.yes()
        self.say("confirm")
        self.assertTrue(self.voice.call("confirm", {"ref": self.ref})["confirmed"])
        self.assertEqual(self.mail.sent[0]["body"].strip(), "Hi Ann,\n\nShort.")

    def test_there_is_no_draft_to_change_before_it_is_written(self):
        with patch(REWRITE) as rewrite:
            answer = self.voice.call("change_draft", {"ref": self.ref, "instruction": "shorter"})
        self.assertEqual(answer, {"error": NO_DRAFT})
        rewrite.assert_not_called()

    def test_no_stops_it_and_nothing_else_runs(self):
        self.say("yes")
        self.yes()
        self.say("no, not now")
        stopped = self.voice.call("answer", {"ref": self.ref, "answer": "no"})
        self.assertTrue(stopped["stopped"])
        self.assertEqual(self.fresh_bundle(self.bundle).status, "done")
        self.assertEqual(self.mail.sent, [])

    def test_a_tool_that_breaks_answers_with_a_sentence(self):
        with patch("services.voice.tools.feed.build", side_effect=RuntimeError("ann@pizzahut.com")):
            answer = self.voice.call("whats_waiting", {})
        self.assertEqual(set(answer), {"error"})
        self.assertNotIn("ann@", answer["error"])
        self.assertEqual(set(self.voice.call("nope", {})), {"error"})

    def test_customers_are_found_only_in_the_persons_own_book(self):
        found = self.voice.call("find_customer", {"query": "Pizza"})
        self.assertEqual([row["name"] for row in found["customers"]], ["Pizza Hut"])
        self.assertEqual(
            Voice(self.other, Gate()).call("find_customer", {"query": "Pizza"}), {"customers": []}
        )
        summary = self.voice.call("customer_summary", {"customer_id": str(self.pizza.pk)})
        self.assertEqual(summary["customer"]["name"], "Pizza Hut")
        self.assertIn(
            "error",
            Voice(self.other, Gate()).call("customer_summary", {"customer_id": str(self.pizza.pk)}),
        )

    # --- their tasks (Ask Alfred on a task, TA-5) -------------------------

    def a_task(self, title="Call Ann about SSO", days=2, **fields):
        from datetime import timedelta

        from services.customers.models import Task

        values = {"customer": self.pizza, "assignee": self.csm, "created_by": self.csm, **fields}
        return Task.objects.create(
            title=title, due_date=self.today + timedelta(days=days), **values
        )

    def test_my_tasks_names_their_own_open_tasks_due_this_week_overdue_first(self):
        soon = self.a_task()
        late = self.a_task("Chase the renewal", days=-3)
        self.a_task("Next month", days=30)
        self.a_task("Dana's", assignee=self.other)
        self.a_task("Done already", status="completed")
        todo = self.a_task("Buy milk", customer=None)
        tasks = self.voice.call("my_tasks", {})["tasks"]
        self.assertEqual(
            [t["ref"] for t in tasks], [f"task:{late.pk}", f"task:{soon.pk}", f"task:{todo.pk}"]
        )
        self.assertEqual(
            (tasks[0]["overdue"], tasks[0]["customer"], tasks[0]["alfred_can_work_on_it"]),
            (True, "Pizza Hut", True),
        )
        self.assertFalse(tasks[2]["alfred_can_work_on_it"])

    def test_their_day_is_both_what_alfred_has_ready_and_their_tasks(self):
        # Owner report, 2026-12-06: asked what was on the list, an item went unsaid.
        task = self.a_task()
        day = self.voice.call("whats_waiting", {})
        self.assertEqual([item["ref"] for item in day["items"]], [self.ref])
        self.assertEqual((day["more_items"], day["tasks_due"]), (0, 1))
        self.assertEqual(day["tasks"][0]["ref"], f"task:{task.pk}")
        # Asked about tasks alone, the items are still counted.
        self.assertEqual(self.voice.call("my_tasks", {})["items_waiting"], 1)

    def test_work_on_task_makes_their_item_and_asks_its_first_question(self):
        from services.agents.models import AgentBundle

        task = self.a_task()
        state = self.voice.call("work_on_task", {"ref": f"task:{task.pk}"})
        made = AgentBundle.objects.get(task=task)
        self.assertEqual((made.source, made.routed_user_id), ("task", self.csm.pk))
        self.assertEqual(state["ref"], f"bundle:{made.pk}")
        self.assertTrue(state["question"])
        # Nothing ran: the diagnosis waits for their yes.
        self.assertEqual(made.steps.get().status, "proposed")

    def test_a_task_alfred_cannot_take_is_refused_in_a_sentence(self):
        todo = self.a_task("Buy milk", customer=None)
        answer = self.voice.call("work_on_task", {"ref": f"task:{todo.pk}"})
        self.assertIn("Attach a customer", answer["error"])
        # A colleague's task on a record they read can be taken, as its panel offers.
        theirs = self.a_task("Dana's", assignee=self.other)
        self.assertIn("question", self.voice.call("work_on_task", {"ref": f"task:{theirs.pk}"}))
        for ref in ("task:999999", "bundle:1", ""):
            self.assertEqual(
                self.voice.call("work_on_task", {"ref": ref})["error"],
                "That task is not on your list.",
            )

    def test_complete_task_marks_their_own_task_done_as_them(self):
        from services.customers.models import TaskEvent

        task = self.a_task()
        answer = self.voice.call("complete_task", {"ref": f"task:{task.pk}"})
        self.assertEqual(answer["done"], "Marked done: Call Ann about SSO")
        task.refresh_from_db()
        self.assertEqual(task.status, "completed")
        self.assertTrue(TaskEvent.objects.filter(task=task, kind="status", actor=self.csm).exists())
        event = AuditEvent.objects.filter(action="task.update").latest("id")
        self.assertEqual((event.actor_id, event.metadata["to"]), (self.csm.pk, "completed"))
        theirs = self.a_task("Dana's", assignee=self.other)
        refused = self.voice.call("complete_task", {"ref": f"task:{theirs.pk}"})
        self.assertEqual(refused["error"], "That task is not on your list.")
        theirs.refresh_from_db()
        self.assertNotEqual(theirs.status, "completed")

    def test_every_tool_the_model_is_told_about_exists(self):
        for name, tool in TOOLS.items():
            self.assertTrue(callable(getattr(Voice, name)), name)
            self.assertLessEqual(set(tool["required"]), set(tool["parameters"]), name)
