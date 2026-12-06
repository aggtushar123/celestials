"""Guided diagnose demo D2 (GD-18 to GD-24): after a ticket-led diagnosis the
planner proposes the next steps from what it found; each is checked on the
server and asked one at a time. The model, Slack, Jira and mail are fakes."""

import json
from unittest.mock import patch

from core.models import AuditEvent
from services.agents import diagnose_plan as planner
from services.agents.models import AgentPolicy
from services.agents.policy import policy_for
from services.agents.tests.slack_bundle_fixtures import BUNDLE
from services.agents.tests.test_guided_kinds import private_mail
from services.agents.tests.ticket_led_fixtures import PLAN_MODEL, TicketLedFixture
from services.copilot.anthropic_client import CopilotRequestFailed
from services.customers.models import Ticket
from services.knowledge.models import FunctionOwner

JIRA, REPLY, SLACK = "jira.create", "mail.send_reply", "slack.reply"
TASK, NOTE, COMMENT = "task.create", "note.create", "jira.comment"
COMPOSE, SEND = "mail.compose", "mail.send_draft"
NO_KEY = "Pizza Hut is unhappy: their SSO logins loop after the password reset. Please diagnose."


class OfferTests(TicketLedFixture):
    def offered(self, facts, user=None):
        bundle = self.led_bundle()
        ctx = planner.plan_context(bundle, user or self.csm, self.pizza, facts)
        return ctx, planner.offered(ctx, facts, policy_for(self.org), "cs")

    def test_tasks_and_notes_are_always_offered(self):
        _, kinds = self.offered(self.facts(needed=False))
        self.assertEqual(kinds, [COMPOSE, TASK, NOTE])

    def test_a_jira_issue_only_when_needed_and_jira_is_connected(self):
        self.assertNotIn(JIRA, self.offered(self.facts())[1])
        self.jira_connector(department="")
        self.assertIn(JIRA, self.offered(self.facts())[1])
        self.assertNotIn(JIRA, self.offered(self.facts(needed=False))[1])

    def test_the_reply_only_to_the_runners_own_unanswered_email(self):
        email = self.received(days=2)
        ctx, kinds = self.offered(self.facts(email=self.email_fact(email)))
        self.assertIn(REPLY, kinds)
        self.assertEqual(ctx.thread_email["subject"], "Re: SSO is still broken")
        self.assertEqual(ctx.thread_email["name"], "Ann Lee")
        theirs = self.received(days=2, owner=self.other)
        self.assertNotIn(REPLY, self.offered(self.facts(email=self.email_fact(theirs)))[1])

    def test_no_reply_when_the_runners_mailbox_cannot_send(self):
        email = self.received(days=2)
        self.inbox.delete()
        self.assertNotIn(REPLY, self.offered(self.facts(email=self.email_fact(email)))[1])

    def test_the_slack_reply_only_through_a_usable_slack_connection(self):
        self.assertNotIn(SLACK, self.offered(self.facts(needed=False))[1])
        self.slack_connector()
        self.assertIn(SLACK, self.offered(self.facts(needed=False))[1])

    def test_a_comment_only_on_a_covering_issue_that_came_through_jira(self):
        covered = {"id": self.twin.pk, "key": "PH-4099", "url": None}
        self.assertNotIn(COMMENT, self.offered(self.facts(needed=False, covered=covered))[1])
        jira = self.jira_connector(department="")
        Ticket.objects.filter(pk=self.twin.pk).update(connector=jira, external_id="SUP-12")
        ctx, kinds = self.offered(self.facts(needed=False, covered=covered))
        self.assertIn(COMMENT, kinds)
        self.assertEqual(ctx.thread_ticket["external_id"], "SUP-12")

    def test_a_kind_on_never_is_not_offered(self):
        AgentPolicy.objects.update_or_create(
            organisation=self.org, defaults={"levels": {"cs": {NOTE: "never"}}}
        )
        self.assertNotIn(NOTE, self.offered(self.facts(needed=False))[1])

    def test_a_new_email_only_when_there_is_none_to_answer(self):
        self.assertIn(COMPOSE, self.offered(self.facts())[1])
        email = self.received(days=2)
        kinds = self.offered(self.facts(email=self.email_fact(email)))[1]
        self.assertIn(REPLY, kinds)
        self.assertNotIn(COMPOSE, kinds)

    def test_another_persons_private_mail_never_reaches_the_context(self):
        private_mail(self.pizza, self.other, "SECRET-OF-DANA")
        ctx, _ = self.offered(self.facts())
        self.assertIsNone(ctx.thread_email)


class PlanTests(TicketLedFixture):
    def setUp(self):
        super().setUp()
        self.jira_connector(department="")
        self.slack_connector()
        self.eve = self.engineer()
        # As the demo's engineer: Pizza Hut's Engineering owner, so she may open it.
        FunctionOwner.objects.create(customer=self.pizza, function="engineering", user=self.eve)
        self.email = self.received(days=2)

    def diagnosed(self, plan, **model):
        bundle = self.led_bundle()
        self.model(plan=plan, **model)
        step = bundle.steps.get()
        response = self.run_step(self.csm, bundle, step)
        self.assertEqual(response.status_code, 200, response.content)
        bundle.refresh_from_db()
        return bundle, list(bundle.steps.order_by("position"))

    def test_three_model_calls_and_the_steps_follow_the_diagnosis(self):
        bundle, steps = self.diagnosed(
            [
                self.step_of(
                    JIRA,
                    summary="Pizza Hut: SSO loop",
                    description="Admins loop.",
                    priority="high",
                    assignee_id=self.eve.pk,
                ),
                self.step_of(REPLY, body="Hi Ann, we are on it."),
                self.step_of(
                    SLACK, text="Diagnosed.", text_with_issue="Diagnosed, logged as {issue}."
                ),
            ]
        )
        self.assertEqual(
            (self.search_mock.call_count, self.diagnose_mock.call_count, self.plan_mock.call_count),
            (1, 1, 1),
        )
        self.assertEqual(
            [(s.position, s.kind, s.status) for s in steps],
            [
                (1, "record.diagnose", "applied"),
                (2, JIRA, "proposed"),
                (3, REPLY, "proposed"),
                (4, SLACK, "proposed"),
            ],
        )
        self.assertEqual(bundle.status, "waiting")
        jira, reply, slack = steps[1:]
        self.assertTrue(all(s.payload["planned"] for s in steps[1:]))
        self.assertEqual(jira.payload["assignee_member_id"], self.eve.pk)
        self.assertTrue(jira.payload["unassigned_if_missing"])
        self.assertEqual(
            (reply.payload["email_id"], reply.payload["to"], reply.payload["to_name"]),
            (self.email.pk, ["ann@pizzahut.com"], "Ann Lee"),
        )
        self.assertTrue(reply.payload["quote_if_new"])
        self.assertEqual(
            slack.payload["text"],
            "Diagnosed, logged as {{step 2.ticket_key}} ({{step 2.ticket_url}}).",
        )
        self.assertEqual(self.plan_mock.call_args.kwargs["purpose"], "agent_plan")

    def test_the_prompt_holds_the_findings_related_tags_and_members(self):
        self.diagnosed([])
        prompt = self.plan_mock.call_args.args[1][0]["content"]
        self.assertIn(f"[ticket {self.named.pk}]", prompt)
        self.assertIn(f"{self.eve.pk}: ", prompt)
        self.assertIn("Unanswered email:", prompt)

    def test_a_kind_not_offered_or_over_the_caps_is_left_out(self):
        _, steps = self.diagnosed(
            [
                self.step_of(COMMENT, body="No covering issue to comment on."),
                self.step_of(NOTE, title="One", body="First."),
                self.step_of(NOTE, title="Two", body="Second note is one too many."),
                self.step_of(
                    TASK, title="Call Ann", assignee_id=None, due_in_days=1, priority="high"
                ),
                self.step_of(
                    TASK,
                    title="Check the fix",
                    assignee_id=self.eve.pk,
                    due_in_days=2,
                    priority="medium",
                ),
                self.step_of(
                    TASK, title="A third to-do", assignee_id=None, due_in_days=3, priority="low"
                ),
            ]
        )
        self.assertEqual([s.kind for s in steps[1:]], [NOTE, TASK, TASK, SLACK])
        self.assertEqual(steps[2].payload["assignee_id"], self.csm.pk)

    def test_at_most_five_steps(self):
        _, steps = self.diagnosed(
            [
                self.step_of(
                    JIRA,
                    summary="Pizza Hut: SSO loop",
                    description="",
                    priority="high",
                    assignee_id=None,
                ),
                self.step_of(REPLY, body="Hi Ann."),
                self.step_of(SLACK, text="Done.", text_with_issue="Done: {issue}."),
                self.step_of(
                    TASK, title="Call Ann", assignee_id=None, due_in_days=1, priority="high"
                ),
                self.step_of(NOTE, title="SSO", body="Kept."),
                self.step_of(TASK, title="Sixth", assignee_id=None, due_in_days=1, priority="low"),
            ]
        )
        self.assertEqual(len(steps), 1 + planner.MOST)

    def test_a_member_who_may_not_open_the_record_drops_the_step(self):
        _, steps = self.diagnosed(
            [
                self.step_of(
                    JIRA,
                    summary="Pizza Hut: SSO loop",
                    description="",
                    priority="high",
                    assignee_id=self.other.pk,
                )
            ]
        )
        # CH-11: the colleague still hears back in Slack.
        self.assertEqual([s.kind for s in steps[1:]], [SLACK])

    def test_a_cite_the_diagnosis_did_not_relate_drops_the_step(self):
        _, steps = self.diagnosed(
            [
                self.step_of(
                    NOTE, title="Bad", body="x", cites=[{"kind": "ticket", "ref": self.stranger.pk}]
                ),
                self.step_of(
                    NOTE, title="Good", body="y", cites=[{"kind": "ticket", "ref": self.named.pk}]
                ),
            ]
        )
        self.assertEqual([s.payload["title"] for s in steps[1:] if s.kind == NOTE], ["Good"])

    def test_no_jira_issue_when_one_already_covers_it(self):
        jira = self.jira_connector(department="")
        Ticket.objects.filter(pk=self.twin.pk).update(connector=jira, external_id="SUP-12")
        _, steps = self.diagnosed(
            [
                self.step_of(
                    JIRA,
                    summary="Pizza Hut: SSO loop",
                    description="",
                    priority="high",
                    assignee_id=None,
                ),
                self.step_of(COMMENT, body="Pizza Hut is hit too."),
            ],
            jira={"needed": False, "covered_by": self.twin.pk, "reason": "SUP-12 covers it."},
        )
        self.assertEqual([s.kind for s in steps[1:]], [COMMENT, SLACK])
        self.assertEqual(
            (steps[1].payload["issue"], steps[1].payload["issue_key"]), ("SUP-12", "PH-4099")
        )

    def test_a_failed_planner_leaves_the_diagnosis_and_ends_the_bundle(self):
        bundle = self.led_bundle()
        self.model()
        with patch(PLAN_MODEL, side_effect=CopilotRequestFailed("down")):
            step = bundle.steps.get()
            self.assertEqual(self.run_step(self.csm, bundle, step).status_code, 200)
        bundle.refresh_from_db()
        self.assertEqual([s.status for s in bundle.steps.all()], ["applied"])
        self.assertEqual(bundle.status, "done")
        self.assertFalse(AuditEvent.objects.filter(action="agent_plan.made").exists())

    def test_the_plan_is_appended_once(self):
        bundle, steps = self.diagnosed([self.step_of(NOTE, title="SSO", body="Kept.")])
        diagnose = steps[0]
        self.assertEqual(planner.plan(diagnose, self.csm, self.pizza, diagnose.result), [])
        self.assertEqual(bundle.steps.count(), 3)

    def test_the_audit_holds_kinds_and_counts_only(self):
        self.diagnosed(
            [
                self.step_of(NOTE, title="SSO secret plan", body="Kept."),
                self.step_of(COMMENT, body="x"),
            ]
        )
        meta = AuditEvent.objects.get(action="agent_plan.made").metadata
        self.assertEqual(
            (meta["proposed"], meta["added"], meta["dropped"], meta["kinds"]),
            (2, 2, 1, [NOTE, SLACK]),
        )
        self.assertIn(NOTE, meta["offered"])
        self.assertNotIn("secret", str(meta))

    def test_todays_diagnosis_never_plans(self):
        bundle = self.guided_bundle()
        self.model(
            findings=[self.finding("health", self.pizza.pk)],
            plan=[self.step_of(NOTE, title="x", body="y")],
        )
        step = self.steps_of(bundle)["record.diagnose"]
        self.assertEqual(self.run_step(self.csm, bundle, step).status_code, 200)
        self.assertEqual(self.plan_mock.call_count, 0)


class MessageLedTests(PlanTests):
    """A Slack message that names no ticket: the message itself leads the
    diagnosis, and what follows is planned from what it finds."""

    def said_bundle(self):
        from services.agents.actions.diagnose import new_key

        self.row = self.slack_row(self.csm, self.pizza, text=NO_KEY)
        payload = {"key": new_key(), "message_led": True}
        return self.slack_bundle(self.row, ("record.diagnose", payload))

    def run_diagnosis(self, plan, **model):
        bundle = self.said_bundle()
        self.model(plan=plan, **model)
        response = self.run_step(self.csm, bundle, bundle.steps.get())
        self.assertEqual(response.status_code, 200, response.content)
        return bundle, list(bundle.steps.order_by("position"))

    def test_the_plan_follows_a_diagnosis_with_no_named_ticket(self):
        bundle, steps = self.run_diagnosis(
            [
                self.step_of(JIRA, summary="Pizza Hut: SSO loop", description="Admins loop."),
                self.step_of(SLACK, text="Diagnosed.", text_with_issue="Logged as {issue}."),
            ]
        )
        self.assertEqual(
            [(s.kind, s.status) for s in steps],
            [("record.diagnose", "applied"), (JIRA, "proposed"), (SLACK, "proposed")],
        )
        self.assertEqual(self.search_mock.call_args.args[1][0]["content"].count(NO_KEY), 1)
        facts = steps[0].result["facts"]
        self.assertTrue(facts["jira"]["needed"])
        # Nothing was named, so no related item is marked as the named one.
        related = [item for rows in steps[0].result["related"].values() for item in rows]
        self.assertFalse(any(item["named"] for item in related))

    def test_the_slack_reply_is_asked_last_whatever_order_the_model_gave(self):
        _, steps = self.run_diagnosis(
            [
                self.step_of(SLACK, text="Diagnosed.", text_with_issue="Logged as {issue}."),
                self.step_of(NOTE, title="SSO loop", body="Admins loop."),
                self.step_of(JIRA, summary="Pizza Hut: SSO loop", description="Admins loop."),
            ]
        )
        self.assertEqual([s.kind for s in steps[1:]], [NOTE, JIRA, SLACK])
        # Placed after the issue, so it can name it.
        self.assertIn("{{step 3.ticket_key}}", steps[3].payload["text"])

    def test_a_plan_that_left_the_slack_reply_out_still_answers_in_slack(self):
        # CH-11 (owner, 2026-12-06: the Jira issue was made, nobody heard back in Slack).
        _, steps = self.run_diagnosis(
            [self.step_of(JIRA, summary="Pizza Hut: SSO loop", description="Admins loop.")]
        )
        self.assertEqual([s.kind for s in steps], ["record.diagnose", JIRA, SLACK])
        # The card's own draft, naming the issue the step before it makes.
        self.assertEqual(
            steps[2].payload["text"],
            "Thanks Faiz, logged as {{step 2.ticket_key}} ({{step 2.ticket_url}}).",
        )

    def test_a_new_email_is_written_then_sent_each_on_its_own_yes(self):
        self.email.delete()
        bundle, steps = self.run_diagnosis([self.step_of(COMPOSE)])
        self.assertEqual([s.kind for s in steps], ["record.diagnose", COMPOSE, SEND, SLACK])
        self.assertTrue(all(s.payload["planned"] for s in steps[1:]))
        self.assertEqual(self.mail.sent, [])
        # The same model writes the email on its own Yes.
        self.diagnose_mock.return_value = json.dumps(
            {"subject": "Your SSO logins", "body": "Hi Ann, we found the cause."}
        )
        self.assertEqual(self.run_step(self.csm, bundle, steps[1]).status_code, 200)
        self.assertEqual(self.mail.sent, [])
        steps[2].refresh_from_db()
        self.assertTrue(steps[2].payload.get("draft_id"))

    def test_past_the_cap_the_email_stays_and_a_to_do_gives_way(self):
        self.email.delete()
        notes = [self.step_of(TASK, title=f"Call {n}") for n in range(2)]
        _, steps = self.run_diagnosis(
            [
                *notes,
                self.step_of(NOTE, title="t", body="b"),
                self.step_of(JIRA, summary="Pizza Hut: SSO loop", description="Admins loop."),
                self.step_of(COMPOSE),
            ]
        )
        self.assertEqual([s.kind for s in steps[1:]], [JIRA, COMPOSE, SEND, TASK, SLACK])

    def test_the_customers_email_is_kept_ahead_of_a_to_do_and_a_note(self):
        # Production, 2026-12-06: an issue, a note and a to-do left the email no room.
        self.email.delete()
        _, steps = self.run_diagnosis(
            [
                self.step_of(JIRA, summary="Pizza Hut: SSO loop", description="Admins loop."),
                self.step_of(NOTE, title="t", body="b"),
                self.step_of(TASK, title="Call them"),
                self.step_of(COMPOSE),
            ]
        )
        self.assertEqual([s.kind for s in steps[1:]], [JIRA, COMPOSE, SEND, NOTE, SLACK])

    def test_only_a_message_bundle_leads_a_diagnosis(self):
        from services.agents.actions import diagnose
        from services.agents.kinds import Invalid

        class Ctx:
            thread_ref, slack_message = None, None

        row = {"kind": "customer", "ref": f"customer:{self.pizza.pk}"}
        with self.assertRaises(Invalid):
            diagnose.validate({"message_led": True}, row, Ctx(), [])


class QuestionTests(PlanTests):
    def questions(self, plan, **model):
        bundle, _ = self.diagnosed(plan, **model)
        body = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()
        return [step["question"] for step in body["steps"][1:]]

    def test_the_demos_questions(self):
        self.assertEqual(
            self.questions(
                [
                    self.step_of(
                        JIRA,
                        summary="Pizza Hut: SSO loop",
                        description="",
                        priority="high",
                        assignee_id=self.eve.pk,
                    ),
                    self.step_of(REPLY, body="Hi Ann, we are on it."),
                    self.step_of(SLACK, text="Done.", text_with_issue="Done: {issue}."),
                ]
            ),
            [
                "Create a SUP issue and assign it to Eve Engineer?",
                "Reply to Ann Lee's email from 2 days ago?",
                "Tell Faiz in Slack what's done?",
            ],
        )

    def test_the_other_kinds_questions(self):
        self.assertEqual(
            self.questions(
                [
                    self.step_of(
                        JIRA,
                        summary="Pizza Hut: SSO loop",
                        description="",
                        priority="high",
                        assignee_id=None,
                    ),
                    self.step_of(
                        TASK,
                        title="Call Ann",
                        assignee_id=self.eve.pk,
                        due_in_days=1,
                        priority="high",
                    ),
                    self.step_of(NOTE, title="SSO history", body="Kept."),
                ]
            ),
            [
                "Create a SUP issue?",
                "Add a to-do for Eve Engineer: Call Ann?",
                "File a note on Pizza Hut: SSO history?",
                # CH-11: the reply the plan left out.
                "Tell Faiz in Slack what's done?",
            ],
        )

    def test_the_slack_question_names_who_handed_it_over(self):
        from services.work.models import SlackSuggestion

        bundle = self.led_bundle()
        SlackSuggestion.objects.filter(pk=self.row.pk).update(handed_from=self.mona)
        self.model(plan=[self.step_of(SLACK, text="Done.", text_with_issue="Done: {issue}.")])
        self.run_step(self.csm, bundle, bundle.steps.get())
        body = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()
        self.assertEqual(
            body["steps"][1]["question"], f"Tell {self.mona.name.split()[0]} in Slack what's done?"
        )

    def test_days_ago_in_words(self):
        self.assertEqual(
            planner.ago("2026-10-18T08:00:00+00:00", planner.date(2026, 10, 18)), "today"
        )
        self.assertEqual(
            planner.ago("2026-10-17T08:00:00+00:00", planner.date(2026, 10, 18)), "yesterday"
        )
        self.assertEqual(
            planner.ago("2026-10-11T08:00:00+00:00", planner.date(2026, 10, 18)), "7 days ago"
        )


class JiraUnassignedTests(PlanTests):
    def jira_step(self, member):
        bundle, steps = self.diagnosed(
            [
                self.step_of(
                    JIRA,
                    summary="Pizza Hut: SSO loop",
                    description="Admins loop.",
                    priority="high",
                    assignee_id=member.pk,
                )
            ]
        )
        return bundle, steps[1]

    def test_no_jira_account_makes_the_issue_unassigned_with_a_note(self):
        bundle, step = self.jira_step(self.eve)
        response = self.run_step(self.csm, bundle, step)
        self.assertEqual(response.status_code, 200, response.content)
        step.refresh_from_db()
        self.assertEqual(step.status, "applied")
        self.assertNotIn("assignee", self.jira.issues[self.jira.created[-1]]["fields"])
        self.assertEqual(
            step.result["note"], "Eve has no account in Jira, so the issue is unassigned."
        )

    def test_a_jira_account_is_assigned(self):
        self.jira.users["eve@acme.io"] = {"id": "acc-eve", "name": "Eve Engineer"}
        bundle, step = self.jira_step(self.eve)
        self.run_step(self.csm, bundle, step)
        step.refresh_from_db()
        self.assertEqual(
            self.jira.issues[self.jira.created[-1]]["fields"]["assignee"], {"accountId": "acc-eve"}
        )
        self.assertNotIn("note", step.result)

    def test_without_the_flag_the_create_still_fails(self):
        from services.agents.actions.jira_issues import NoJiraAccount

        self.assertTrue(issubclass(NoJiraAccount, Exception))
        bundle, step = self.jira_step(self.eve)
        payload = {**step.payload}
        payload.pop("unassigned_if_missing")
        type(step).objects.filter(pk=step.pk).update(payload=payload)
        self.run_step(self.csm, bundle, step)
        step.refresh_from_db()
        self.assertEqual(step.status, "failed")


class ReplyQuoteTests(PlanTests):
    def reply_step(self):
        bundle, steps = self.diagnosed([self.step_of(REPLY, body="Hi Ann, we are on it.")])
        return bundle, steps[1]

    def test_a_reply_that_cannot_thread_quotes_the_original(self):
        bundle, step = self.reply_step()
        response = self.run_step(self.csm, bundle, step)
        self.assertEqual(response.status_code, 200, response.content)
        body = self.mail.sent[-1]["body"]
        when = f"{self.email.sent_at.day} {self.email.sent_at:%b %Y}"
        self.assertTrue(body.startswith("Hi Ann, we are on it.\n\n"), body)
        self.assertIn(f"On {when}, Ann Lee wrote:\n> Admins still can't sign in", body)
        self.assertEqual(self.mail.sent[-1]["subject"], "Re: SSO is still broken")

    def test_a_reply_that_threads_quotes_nothing(self):
        type(self.email).objects.filter(pk=self.email.pk).update(
            provider_message_id="<abc123@mail.example>"
        )
        bundle, step = self.reply_step()
        self.run_step(self.csm, bundle, step)
        self.assertEqual(self.mail.sent[-1]["body"], "Hi Ann, we are on it.")

    def test_the_quote_is_cut_to_1500_characters(self):
        from services.agents.actions.mail_replies import QUOTE_CHARS, quoted

        type(self.email).objects.filter(pk=self.email.pk).update(body="x" * 5000)
        self.email.refresh_from_db()
        self.assertEqual(quoted(self.email).count("x"), QUOTE_CHARS)


class DemoPlanTests(PlanTests):
    """GD-18: the demo's plan (Jira for the engineer, the reply, Slack to the
    colleague) comes out of the seeded data with a stubbed planner, and each
    step runs on its own Yes."""

    def test_diagnose_then_jira_then_reply_then_slack(self):
        self.jira.users["eve@acme.io"] = {"id": "acc-eve", "name": "Eve Engineer"}
        bundle, steps = self.diagnosed(
            [
                self.step_of(
                    JIRA,
                    summary="Pizza Hut: SSO logins loop after the reset",
                    description="Admins loop.",
                    priority="high",
                    assignee_id=self.eve.pk,
                    cites=[{"kind": "ticket", "ref": self.named.pk}],
                ),
                self.step_of(REPLY, body="Hi Ann, we found the cause and are fixing it."),
                self.step_of(
                    SLACK,
                    text="Diagnosed Pizza Hut.",
                    text_with_issue="Diagnosed Pizza Hut: logged as {issue} and replied to Ann.",
                ),
            ]
        )
        self.assertEqual(steps[0].result["facts"]["engineering"]["id"], self.eve.pk)
        for step in steps[1:]:
            response = self.run_step(self.csm, bundle, step)
            self.assertEqual(response.status_code, 200, response.content)
        bundle.refresh_from_db()
        self.assertEqual([s.status for s in bundle.steps.order_by("position")], ["applied"] * 4)
        self.assertEqual(bundle.status, "done")
        key = self.jira.created[-1]
        self.assertIn(key, self.slack.posts[-1]["text"])
        self.assertEqual(len(self.mail.sent), 1)
