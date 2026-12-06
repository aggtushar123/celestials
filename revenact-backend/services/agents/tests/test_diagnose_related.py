"""Guided diagnose demo D1 (GD-1, GD-2, GD-15): ticket keys in a message,
the title made from the named ticket (pure), and the facts the server
checks as one reader."""

from datetime import timedelta
from types import SimpleNamespace

from django.test import SimpleTestCase
from django.utils import timezone

from services.agents import diagnose_related as rel
from services.agents.tests.ticket_led_fixtures import ASK, TicketLedFixture
from services.customers.models import Customer, Ticket
from services.knowledge.models import FunctionHead, FunctionOwner
from services.work.models import SlackSuggestion

TW = (
    "@Faiz Twilio is unhappy with us. Their EU verification texts are arriving 40+ seconds "
    "late and sign-ups are timing out (TW-4101). Can you please diagnose? It's urgent."
)


def ticket(number, title):
    return SimpleNamespace(ticket_number=number, title=title)


class KeysAndTitlesTests(SimpleTestCase):
    def test_keys_are_found_in_order_once(self):
        self.assertEqual(rel.keys_in(TW), ["TW-4101"])
        self.assertEqual(rel.keys_in("KAN-2 then TW-4101 then KAN-2"), ["KAN-2", "TW-4101"])
        self.assertEqual(rel.keys_in("tw-4101, A-1, 4101, X1-"), [])

    def test_a_diagnosis_is_asked_for_in_any_form(self):
        self.assertTrue(rel.asks_to_diagnose(TW))
        self.assertTrue(rel.asks_to_diagnose("Could you run a Diagnosis on them?"))
        self.assertFalse(rel.asks_to_diagnose("Close TW-4101 please"))

    def test_the_title_is_the_record_the_ticket_title_and_the_key(self):
        twilio = SimpleNamespace(name="Twilio")
        self.assertEqual(
            rel.ticket_title(twilio, ticket("TW-4101", "EU verification texts arriving late")),
            "Twilio: EU verification texts arriving late (TW-4101)",
        )

    def test_a_long_ticket_title_is_cut_at_a_word_to_fit_120(self):
        twilio = SimpleNamespace(name="Twilio")
        long = "Verification " + "texts arriving very late " * 10
        title = rel.ticket_title(twilio, ticket("TW-4101", long))
        self.assertLessEqual(len(title), rel.TITLE_LIMIT)
        self.assertTrue(title.endswith("… (TW-4101)"), title)
        self.assertNotIn("  ", title)

    def test_whitespace_in_a_ticket_title_is_folded(self):
        self.assertEqual(rel.short_issue("  EU   texts\nlate ", 40), "EU texts late")


class FactsTests(TicketLedFixture):
    def test_the_named_ticket_is_found_by_its_key_or_external_id(self):
        self.assertEqual(rel.named_ticket(self.pizza, self.csm, ASK), self.named)
        Ticket.objects.filter(pk=self.named.pk).update(ticket_number="ZD-77", external_id="PH-4101")
        self.assertEqual(rel.named_ticket(self.pizza, self.csm, ASK).pk, self.named.pk)
        self.assertIsNone(rel.named_ticket(self.pizza, self.csm, "Nothing named here"))

    def test_a_ticket_the_reader_may_not_read_is_never_named(self):
        Ticket.objects.filter(pk=self.named.pk).update(department="analytics")
        self.assertIsNone(rel.named_ticket(self.pizza, self.csm, ASK))
        self.assertIsNone(rel.ticket_for(self.pizza, self.csm, self.named.pk))

    def test_a_key_on_another_record_is_not_this_ones(self):
        other = self.ticket("PH-4101", "Same key elsewhere", "", days=1)
        Ticket.objects.filter(pk=other.pk).update(customer=self.globex)
        self.assertEqual(rel.named_ticket(self.pizza, self.csm, ASK), self.named)

    def test_the_newest_received_email_without_a_later_reply_is_unanswered(self):
        self.received(days=5, thread_id="t-old")
        newest = self.received(days=2, thread_id="t-new")
        self.assertEqual(rel.unanswered_email(self.pizza, self.csm, timezone.now()), newest)
        self.sent(days=1, thread_id="t-new")
        self.assertIsNone(rel.unanswered_email(self.pizza, self.csm, timezone.now()))

    def test_without_a_thread_a_later_email_to_the_sender_answers_it(self):
        self.received(days=2, owner=None)
        self.assertIsNotNone(rel.unanswered_email(self.pizza, self.csm, timezone.now()))
        self.sent(days=1)
        self.assertIsNone(rel.unanswered_email(self.pizza, self.csm, timezone.now()))

    def test_another_persons_private_mail_is_never_the_unanswered_email(self):
        self.received(days=2, owner=self.other)
        self.assertIsNone(rel.unanswered_email(self.pizza, self.csm, timezone.now()))

    def test_mail_older_than_30_days_is_not_read(self):
        self.received(days=31)
        self.assertIsNone(rel.unanswered_email(self.pizza, self.csm, timezone.now()))

    def test_engineering_is_the_account_team_then_the_head_then_nobody(self):
        self.assertIsNone(rel.engineering(self.pizza))
        head = self.engineer("hal@acme.io", "Hal Head")
        FunctionHead.objects.create(organisation=self.org, function="engineering", user=head)
        self.assertEqual(
            rel.engineering(self.pizza), {"id": head.pk, "name": "Hal Head", "via": "head"}
        )
        eve = self.engineer()
        FunctionOwner.objects.create(customer=self.pizza, function="engineering", user=eve)
        self.assertEqual(
            rel.engineering(self.pizza), {"id": eve.pk, "name": "Eve Engineer", "via": "team"}
        )

    def test_a_jira_issue_is_needed_unless_an_open_jira_ticket_is_cited(self):
        refs = {self.named.pk: {"id": self.named.pk, "key": "KAN-12", "url": None}}
        bundle = self.led_bundle()
        self.assertEqual(
            rel.jira_decision(None, refs, bundle, self.csm),
            {"needed": True, "covered_by": None, "reason": rel.NEEDED},
        )
        said = {"needed": False, "covered_by": self.twin.pk, "reason": "Covered."}
        self.assertTrue(rel.jira_decision(said, refs, bundle, self.csm)["needed"])
        said = {"needed": False, "covered_by": self.named.pk, "reason": "KAN-12 covers it."}
        self.assertEqual(
            rel.jira_decision(said, refs, bundle, self.csm),
            {"needed": False, "covered_by": refs[self.named.pk], "reason": "KAN-12 covers it."},
        )
        said = {"needed": True, "covered_by": None, "reason": "Nothing in Jira about SSO."}
        self.assertEqual(
            rel.jira_decision(said, refs, bundle, self.csm)["reason"], "Nothing in Jira about SSO."
        )

    def test_the_messages_own_jira_issue_covers_it(self):
        bundle = self.led_bundle()
        SlackSuggestion.objects.filter(pk=self.row.pk).update(
            jira_key="SUP-9", jira_url="https://acme.atlassian.net/browse/SUP-9"
        )
        self.assertEqual(
            rel.jira_decision({"needed": True}, {}, bundle, self.csm),
            {
                "needed": False,
                "covered_by": {
                    "id": None,
                    "key": "SUP-9",
                    "url": "https://acme.atlassian.net/browse/SUP-9",
                },
                "reason": rel.COVERED,
            },
        )

    def test_health_and_a_renewal_within_90_days_are_a_risk(self):
        today = timezone.localdate()
        Customer.objects.filter(pk=self.pizza.pk).update(renewal_date=today + timedelta(days=40))
        self.pizza.refresh_from_db()
        fact = rel.health_fact(self.pizza, today)
        self.assertEqual(
            (fact["renewal_date"], fact["renews_soon"]),
            ((today + timedelta(days=40)).isoformat(), True),
        )
        Customer.objects.filter(pk=self.pizza.pk).update(renewal_date=today + timedelta(days=200))
        self.pizza.refresh_from_db()
        self.assertFalse(rel.health_fact(self.pizza, today)["renews_soon"])
