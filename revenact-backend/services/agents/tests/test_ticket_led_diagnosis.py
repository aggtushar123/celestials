"""Guided diagnose demo D1 (GD-5, GD-9, GD-13 to GD-17, GD-8): a ticket-led
diagnosis searches what its runner may read with the message as the query,
answers in one structured call, groups the related items the model picked
(gathered ones only), states the server's facts, stores it all for D2 and
audits ids and counts. The ranking and the model are fakes."""

from core.models import AuditEvent
from services.agents.registry import REGISTRY
from services.agents.tests.slack_bundle_fixtures import BUNDLE
from services.agents.tests.test_guided_kinds import private_mail
from services.agents.tests.ticket_led_fixtures import TicketLedFixture
from services.customers.models import Ticket
from services.customers.tests.slack_fixtures import conversation
from services.knowledge.models import FunctionOwner


class TicketLedDiagnosisTests(TicketLedFixture):
    def run_diagnosis(self, bundle=None, **model):
        bundle = bundle or self.led_bundle()
        self.model(**model)
        step = bundle.steps.get()
        response = self.run_step(self.csm, bundle, step)
        self.assertEqual(response.status_code, 200, response.content)
        step.refresh_from_db()
        return step

    def prompt(self):
        return self.diagnose_mock.call_args.args[1][0]["content"]

    def test_two_model_calls_search_then_the_structured_answer(self):
        step = self.run_diagnosis()
        self.assertEqual(step.status, "applied")
        self.assertEqual(self.search_mock.call_count, 1)
        self.assertEqual(self.diagnose_mock.call_count, 1)
        schema = self.diagnose_mock.call_args.kwargs["response_schema"]["properties"]
        self.assertIn("related", schema)
        self.assertIn("jira", schema)
        self.assertIn(f"[ticket {self.named.pk}]", self.prompt())
        self.assertIn("(named in the message)", self.prompt())

    def test_related_items_are_the_models_picks_that_were_gathered_named_first(self):
        thread = conversation(self.pizza, title="Admins locked out after the reset")
        email = self.received(days=2)
        step = self.run_diagnosis(
            related=[
                {"kind": "email", "ref": email.pk},
                {"kind": "ticket", "ref": self.twin.pk},
                {"kind": "slack", "ref": thread.pk},
                {"kind": "ticket", "ref": 999999},
            ]
        )
        related = step.result["related"]
        self.assertEqual(
            [(t["id"], t["named"]) for t in related["tickets"]],
            [(self.named.pk, True), (self.twin.pk, False)],
        )
        self.assertEqual([c["id"] for c in related["conversations"]], [thread.pk])
        self.assertEqual(
            [(e["id"], e["unanswered"]) for e in related["emails"]], [(email.pk, True)]
        )
        self.assertEqual(related["notes"], [])

    def test_without_picks_the_findings_sources_stand_in(self):
        step = self.run_diagnosis(findings=[self.finding("ticket", self.twin.pk, "Admins out.")])
        self.assertEqual(
            [t["id"] for t in step.result["related"]["tickets"]], [self.named.pk, self.twin.pk]
        )

    def test_the_facts(self):
        eve = self.engineer()
        FunctionOwner.objects.create(customer=self.pizza, function="engineering", user=eve)
        email = self.received(days=2)
        step = self.run_diagnosis()
        facts = step.result["facts"]
        self.assertEqual(
            facts["jira"],
            {"needed": True, "covered_by": None, "reason": "No open Jira issue covers this yet."},
        )
        self.assertEqual(
            facts["engineering"], {"id": eve.pk, "name": "Eve Engineer", "via": "team"}
        )
        self.assertEqual(
            (facts["unanswered_email"]["id"], facts["unanswered_email"]["address"]),
            (email.pk, "ann@pizzahut.com"),
        )
        self.assertIn("renews_soon", facts["health"])

    def test_a_cited_open_jira_ticket_covers_it(self):
        jira = self.jira_connector(department="")
        Ticket.objects.filter(pk=self.twin.pk).update(
            connector=jira, external_url="https://acme.atlassian.net/browse/SUP-12"
        )
        step = self.run_diagnosis(
            jira={"needed": False, "covered_by": self.twin.pk, "reason": "SUP-12 covers it."}
        )
        self.assertEqual(
            step.result["facts"]["jira"]["covered_by"],
            {
                "id": self.twin.pk,
                "key": "PH-4099",
                "url": "https://acme.atlassian.net/browse/SUP-12",
            },
        )

    def test_another_persons_private_mail_never_reaches_either_prompt(self):
        private_mail(self.pizza, self.other, "SECRET-OF-DANA")
        step = self.run_diagnosis()
        self.assertNotIn("SECRET-OF-DANA", self.prompt())
        self.assertNotIn("SECRET-OF-DANA", self.search_mock.call_args.args[1][0]["content"])
        self.assertIsNone(step.result["facts"]["unanswered_email"])

    def test_a_named_ticket_the_runner_can_no_longer_read_runs_todays_diagnosis(self):
        bundle = self.led_bundle()
        Ticket.objects.filter(pk=self.named.pk).update(department="analytics")
        step = self.run_diagnosis(bundle, findings=[self.finding("health", self.pizza.pk)])
        self.assertEqual(step.status, "applied")
        self.assertIsNone(step.result["related"])
        self.assertIsNone(step.result["facts"])
        self.assertEqual(self.search_mock.call_count, 0)

    def test_the_audit_holds_ids_and_counts_only(self):
        email = self.received(days=2)
        self.run_diagnosis()
        event = AuditEvent.objects.get(action="agent_diagnose.ran")
        meta = event.metadata
        self.assertEqual(meta["named_ticket"], self.named.pk)
        self.assertEqual(meta["unanswered"], email.pk)
        self.assertEqual(meta["jira_needed"], True)
        self.assertEqual(set(meta["related"]), {"tickets", "conversations", "emails", "notes"})
        self.assertGreater(meta["pool"], 0)
        self.assertNotIn("SSO", str(meta))
        self.assertNotIn("ann@", str(meta))

    def test_todays_diagnosis_reads_and_stores_as_before(self):
        bundle = self.guided_bundle()
        self.model(findings=[self.finding("health", self.pizza.pk)])
        step = self.steps_of(bundle)["record.diagnose"]
        self.assertEqual(self.run_step(self.csm, bundle, step).status_code, 200)
        step.refresh_from_db()
        self.assertIsNone(step.result["related"])
        self.assertIsNone(step.result["facts"])
        self.assertEqual(self.search_mock.call_count, 0)
        schema = self.diagnose_mock.call_args.kwargs["response_schema"]["properties"]
        self.assertNotIn("jira", schema)


class TicketLedPreviewTests(TicketLedFixture):
    def ran(self, **model):
        bundle = self.led_bundle()
        self.model(**model)
        step = bundle.steps.get()
        self.assertEqual(self.run_step(self.csm, bundle, step).status_code, 200)
        step.refresh_from_db()
        return bundle, step

    def test_the_runner_sees_the_groups_and_the_facts(self):
        email = self.received(days=2)
        bundle, _ = self.ran(related=[{"kind": "email", "ref": email.pk}])
        shown = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()["steps"][0]
        diagnose = shown["preview"]["diagnose"]
        self.assertEqual(diagnose["related"]["tickets"][0]["named"], True)
        self.assertEqual(
            diagnose["related"]["emails"],
            [
                {
                    "kind": "email",
                    "id": email.pk,
                    "label": "Email: SSO is still broken",
                    "url": f"/organizations/{self.pizza.pk}",
                    "at": email.sent_at.date().isoformat(),
                    "named": False,
                    "unanswered": True,
                }
            ],
        )
        self.assertEqual(diagnose["facts"]["unanswered_email"]["address"], "ann@pizzahut.com")
        self.assertIn("notes", diagnose["reads"])

    def test_another_reader_sees_only_what_they_may_open(self):
        email = self.received(days=2)
        _, step = self.ran(related=[{"kind": "email", "ref": email.pk}])
        diagnose = REGISTRY["record.diagnose"].preview(step, self.mona)["diagnose"]
        self.assertEqual(diagnose["related"]["emails"], [])
        self.assertIsNone(diagnose["facts"]["unanswered_email"])
        self.assertEqual(diagnose["facts"]["jira"]["reason"], "")
        self.assertEqual(diagnose["related"]["tickets"][0]["id"], self.named.pk)

    def test_a_hidden_ticket_is_left_out_for_another_reader(self):
        _, step = self.ran(related=[{"kind": "ticket", "ref": self.twin.pk}])
        Ticket.objects.filter(pk=self.twin.pk).update(department="analytics")
        diagnose = REGISTRY["record.diagnose"].preview(step, self.mona)["diagnose"]
        self.assertNotIn(self.twin.pk, [t["id"] for t in diagnose["related"]["tickets"]])
