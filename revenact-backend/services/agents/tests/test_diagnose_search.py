"""Guided diagnose demo D1 (GD-10 to GD-12, GD-17): the evidence pool is one
bounded read per kind of what one reader may read on one record; the search
ranks it against the issue and widens it with tools, within its caps. The
ranking (`by_words`) and the model are fakes."""

from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from services.agents import diagnose_search as search
from services.agents import diagnosis
from services.agents.tests.test_guided_kinds import private_mail
from services.agents.tests.ticket_led_fixtures import ASK, SEARCH_MODEL, TicketLedFixture
from services.copilot.anthropic_client import BudgetExceeded, CopilotRequestFailed
from services.customers.models import Call, Note, Ticket
from services.customers.tests.slack_fixtures import conversation
from services.knowledge.models import Contribution

#: One record, one reader (contract §4): measured; see the plan's Task 5 Step 4.
POOL_QUERIES = 10


class PoolTests(TicketLedFixture):
    def kinds(self, items):
        return sorted({item.kind for item in items})

    def test_every_kind_the_reader_may_read_is_in_the_pool(self):
        bundle = self.led_bundle()
        conversation(self.pizza, title="SSO failed last month")
        Call.objects.create(
            customer=self.pizza,
            title="Pizza Hut - SSO review",
            host_name="Carl",
            occurred_at=timezone.now() - timedelta(days=6),
            duration_minutes=30,
            summary="Ann said admins are locked out.",
        )
        self.received(days=2)
        Note.objects.create(
            customer=self.pizza,
            title="SSO history",
            body="The reset flow broke once before.",
            author=self.csm,
            author_name="Carl CSM",
            logged_at=self.today,
        )
        Contribution.objects.create(
            organisation=self.org,
            customer=self.pizza,
            author=self.csm,
            function=self.csm.function,
            body="Their IdP is Okta.",
        )
        items = search.pool(self.pizza, self.csm, bundle)
        self.assertEqual(
            self.kinds(items), ["call", "contribution", "email", "note", "slack", "ticket"]
        )
        self.assertTrue(all(len(item.line) <= search.LINE for item in items))

    def test_nothing_on_a_record_the_reader_may_not_open(self):
        self.assertEqual(search.pool(self.pizza, self.other, None), [])

    def test_another_persons_private_mail_and_a_hidden_ticket_are_never_in_it(self):
        private_mail(self.pizza, self.other, "SECRET-OF-DANA")
        Ticket.objects.filter(pk=self.twin.pk).update(department="analytics")
        items = search.pool(self.pizza, self.csm, None)
        self.assertNotIn("SECRET-OF-DANA", " ".join(item.line for item in items))
        self.assertNotIn(self.twin.pk, [i.ref for i in items if i.kind == "ticket"])

    def test_the_messages_own_thread_is_never_in_it(self):
        bundle = self.led_bundle()
        own = conversation(self.pizza, channel=self.row.channel, thread_ts=self.row.message_ts)
        other = conversation(self.pizza, title="Admins locked out")
        refs = [i.ref for i in search.pool(self.pizza, self.csm, bundle) if i.kind == "slack"]
        self.assertEqual(refs, [other.pk])
        self.assertNotIn(own.pk, refs)

    def test_old_rows_stay_out_and_each_kind_is_capped(self):
        Ticket.objects.filter(pk=self.stranger.pk).update(
            status=Ticket.Status.RESOLVED, resolved_at=self.today - timedelta(days=91)
        )
        Ticket.objects.filter(pk=self.faint.pk).update(
            status=Ticket.Status.RESOLVED, resolved_at=self.today - timedelta(days=10)
        )
        refs = [i.ref for i in search.pool(self.pizza, self.csm, None) if i.kind == "ticket"]
        self.assertNotIn(self.stranger.pk, refs)
        self.assertIn(self.faint.pk, refs)
        with patch.dict(search.POOL, {"ticket": 2}):
            tickets = [i for i in search.pool(self.pizza, self.csm, None) if i.kind == "ticket"]
        self.assertEqual(len(tickets), 2)

    def test_the_pool_costs_a_fixed_number_of_queries(self):
        bundle = self.led_bundle()
        for n in range(3):
            conversation(self.pizza, title=f"Thread {n}")
            self.received(days=n + 1)
        with self.assertNumQueries(POOL_QUERIES):
            search.pool(self.pizza, self.csm, bundle)

    def test_ranking_puts_the_issue_first(self):
        items = search.pool(self.pizza, self.csm, None)
        ranked = search.rank("admins locked out after a password reset", items, self.pizza)
        self.assertEqual(ranked[0].ref, self.twin.pk)


class MayOpenTests(TicketLedFixture):
    def test_a_note_or_a_colleagues_knowledge_is_checked_for_each_reader(self):
        note = Note.objects.create(
            customer=self.pizza,
            title="SSO history",
            body="Broke before.",
            author=self.csm,
            author_name="Carl CSM",
            logged_at=self.today,
        )
        self.assertTrue(diagnosis.may_open(self.csm, self.pizza, "note", note.pk))
        self.assertFalse(diagnosis.may_open(self.other, self.pizza, "note", note.pk))
        known = Contribution.objects.create(
            organisation=self.org,
            customer=self.pizza,
            author=self.csm,
            function=self.csm.function,
            body="Okta.",
        )
        self.assertTrue(diagnosis.may_open(self.csm, self.pizza, "contribution", known.pk))
        self.assertFalse(diagnosis.may_open(self.other, self.pizza, "contribution", known.pk))


class FakeKnowledge:
    name = "browse_knowledge"
    description = "Read the knowledge bundle."
    parameters = {"path": "A path."}
    required = []

    def __init__(self, organisation, user, search):
        pass

    def __call__(self, args):
        return {"path": "customers/pizza-hut.md", "content": "Okta. " * 1000}


class SearchTests(TicketLedFixture):
    def run_search(self, *, searches=(), extra=None):
        self.model(searches=searches)
        found = diagnosis.Gathered(self.pizza)
        path = f"/organizations/{self.pizza.pk}"
        first = extra if extra is not None else [search.ticket_item(self.named, path, named=True)]
        evidence = search.search(found, self.pizza, self.csm, None, ASK, extra=first)
        return found, evidence

    def test_the_named_ticket_leads_then_the_best_ranked_rows(self):
        found, evidence = self.run_search()
        refs = [(i.kind, i.ref) for i in evidence.items]
        self.assertEqual(refs[0], ("ticket", self.named.pk))
        self.assertEqual(refs[1], ("ticket", self.twin.pk))
        self.assertIn("(named in the message)", "\n".join(found.lines))
        self.assertLessEqual(len(evidence.items), 1 + search.FIRST)

    def test_one_search_call_with_both_tools_and_its_purpose(self):
        self.run_search()
        call = self.search_mock.call_args
        self.assertEqual(call.kwargs["purpose"], "agent_diagnose_search")
        self.assertEqual(
            [tool.name for tool in call.kwargs["tools"]], ["search_customer", "browse_knowledge"]
        )

    def test_a_search_adds_unseen_rows_of_its_kind_at_most_six(self):
        with patch.object(search, "FIRST", 1):
            found, evidence = self.run_search(
                searches=[("search_customer", {"query": "invoice VAT", "kind": "tickets"})]
            )
        answer = self.tool_answers[0]["results"]
        self.assertTrue(answer[0].startswith(f"[ticket {self.stranger.pk}]"))
        self.assertLessEqual(len(answer), search.SEARCH_RESULTS)
        self.assertEqual(found.counts["searches"], 1)

    def test_the_fourth_search_is_refused(self):
        query = ("search_customer", {"query": "sso"})
        self.run_search(searches=[query] * 4)
        self.assertEqual(self.tool_answers[3], {"results": [], "note": search.NO_MORE})

    def test_knowledge_is_cut_and_makes_the_diagnosis_private(self):
        with patch.object(search, "KnowledgeBrowser", FakeKnowledge):
            found, _ = self.run_search(searches=[("browse_knowledge", {"path": ""})])
        self.assertEqual(len(self.tool_answers[0]["content"]), search.KNOWLEDGE_CHARS)
        self.assertTrue(found.private)
        self.assertEqual(found.counts["knowledge"], 1)

    def test_the_caps_hold(self):
        with patch.object(search, "MOST_ITEMS", 3), patch.object(search, "MOST_CHARS", 10_000):
            _, evidence = self.run_search(searches=[("search_customer", {"query": "sso"})])
        self.assertEqual(len(evidence.items), 3)
        with patch.object(search, "MOST_CHARS", 400):
            _, evidence = self.run_search()
        self.assertLessEqual(evidence.chars, 400 + search.LINE)

    def test_a_failed_loop_keeps_what_ranking_found_and_no_credits_stops_it(self):
        with patch(SEARCH_MODEL, side_effect=CopilotRequestFailed("down")):
            found = diagnosis.Gathered(self.pizza)
            evidence = search.search(found, self.pizza, self.csm, None, ASK)
        self.assertGreater(len(evidence.items), 0)
        with patch(SEARCH_MODEL, side_effect=BudgetExceeded("spent")):
            with self.assertRaises(BudgetExceeded):
                search.search(diagnosis.Gathered(self.pizza), self.pizza, self.csm, None, ASK)

    def test_another_persons_private_mail_never_reaches_the_search_prompt(self):
        private_mail(self.pizza, self.other, "SECRET-OF-DANA")
        self.run_search(searches=[("search_customer", {"query": "secret"})])
        prompt = self.search_mock.call_args.args[1][0]["content"]
        self.assertNotIn("SECRET-OF-DANA", prompt)
        self.assertNotIn("SECRET-OF-DANA", str(self.tool_answers))
