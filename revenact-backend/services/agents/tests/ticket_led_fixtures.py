"""Guided diagnose demo D1's tests' world: GuidedFixture's people and book
(Carl `self.csm` owns Pizza Hut, Ann Lee its champion, Carl's connected
Gmail) with Slack messages sent to Work (SlackBundleFixture), and five
Pizza Hut tickets: PH-4101 (named in the message), two related ones, one
that shares a word or so and one unrelated. The ranking is `by_words`
(shared words, best first) instead of embeddings; both model calls are
patched (`model`). Nothing leaves the process."""

import json
import re
from datetime import timedelta
from unittest.mock import patch

from django.utils import timezone

from services.accounts.models import User
from services.agents.actions.diagnose import new_key
from services.agents.tests.guided_fixtures import GuidedFixture
from services.agents.tests.slack_bundle_fixtures import SlackBundleFixture
from services.customers.models import Email, Ticket

ASK = (
    "Pizza Hut is unhappy with us. Their SSO logins loop after the password reset and admins "
    "are locked out (PH-4101). Can you please diagnose? It's urgent."
)
TITLE = "Pizza Hut: SSO logins loop after the reset (PH-4101)"
DIAGNOSE_MODEL = "services.agents.diagnosis.get_completion"
SEARCH_MODEL = "services.agents.diagnose_search.get_completion"
RANK = "services.agents.diagnose_search.rank_by_similarity"
PLAN_MODEL = "services.agents.diagnose_plan.get_completion"
_WORD = re.compile(r"[a-z]{4,}")


def by_words(query, candidates, organisation=None):
    """A stand-in for the embeddings ranking: shared words of 4+ letters, best first."""
    wanted = set(_WORD.findall(query.lower()))
    scored = [
        (i, len(wanted & set(_WORD.findall(text.lower())))) for i, text in enumerate(candidates)
    ]
    return sorted(scored, key=lambda pair: (-pair[1], pair[0]))


class TicketLedFixture(GuidedFixture, SlackBundleFixture):
    def setUp(self):
        super().setUp()
        ranking = patch(RANK, side_effect=by_words)
        self.ranking = ranking.start()
        self.addCleanup(ranking.stop)
        self.named = self.ticket(
            "PH-4101",
            "SSO logins loop after the reset",
            "Since Monday admins who reset their password loop back to the SSO login page.",
            days=2,
            priority="critical",
        )
        self.twin = self.ticket(
            "PH-4099",
            "Admins locked out of SSO after a password reset",
            "Three admins cannot sign in.",
            days=4,
        )
        self.cousin = self.ticket(
            "PH-4103",
            "SSO login page keeps reloading",
            "Users see the login page reload in a loop on Chrome.",
            days=1,
        )
        self.faint = self.ticket(
            "PH-4096", "Login emails go to spam", "Welcome emails land in spam folders.", days=5
        )
        self.stranger = self.ticket(
            "PH-4090",
            "Invoice PDF is missing the VAT number",
            "The September invoice has no VAT number.",
            days=8,
            priority="low",
        )

    def ticket(self, number, title, description, *, days, priority="high", **fields):
        return Ticket.objects.create(
            customer=self.pizza,
            ticket_number=number,
            title=title,
            description=description,
            assignee_name="Support",
            status=Ticket.Status.OPEN,
            priority=priority,
            opened_at=self.today - timedelta(days=days),
            **fields,
        )

    def led_bundle(self, user=None, text=ASK, **row_fields):
        """A waiting Slack bundle holding the lone ticket-led diagnosis of PH-4101."""
        row = self.slack_row(user or self.csm, self.pizza, text=text, **row_fields)
        self.row = row
        payload = {"key": new_key(), "named_ticket_id": self.named.pk}
        return self.slack_bundle(row, ("record.diagnose", payload))

    def model(
        self,
        *,
        findings=None,
        related=None,
        jira=None,
        searches=(),
        summary="Pizza Hut's admins are locked out after the reset.",
        plan=None,
    ):
        """Both model calls for the rest of the test. The search call runs each
        of `searches` (tool name, args) through the tools it was given, in
        order, as the model would; the diagnosis answers the rest."""
        answer = {
            "summary": summary,
            "findings": findings
            if findings is not None
            else [self.finding("ticket", self.named.pk, "PH-4101 is critical and 2 days old.")],
        }
        if related is not None:
            answer["related"] = related
        if jira is not None:
            answer["jira"] = jira
        self.tool_answers = []

        def search(*args, **kwargs):
            tools = {tool.name: tool for tool in kwargs["tools"]}
            for name, call in searches:
                self.tool_answers.append(tools[name](call))
            return "done"

        searching = patch(SEARCH_MODEL, side_effect=search)
        diagnosing = patch(DIAGNOSE_MODEL, return_value=json.dumps(answer))
        self.search_mock, self.diagnose_mock = searching.start(), diagnosing.start()
        self.addCleanup(searching.stop)
        self.addCleanup(diagnosing.stop)
        # D2: the planner after a ticket-led diagnosis (contract D2 §1.1)
        planning = patch(PLAN_MODEL, return_value=json.dumps({"steps": plan or []}))
        self.plan_mock = planning.start()
        self.addCleanup(planning.stop)
        return self.diagnose_mock

    def received(self, *, days=2, owner="csm", thread_id="", address="ann@pizzahut.com"):
        """Ann's email, `days` old: in Carl's mailbox by default (owner=None: logged)."""
        person = self.csm if owner == "csm" else owner
        return Email.objects.create(
            customer=self.pizza,
            subject="SSO is still broken",
            sender_name="Ann Lee",
            recipient_name="Carl CSM",
            body="Admins still can't sign in after the password reset. Any update?",
            sent_at=timezone.now() - timedelta(days=days),
            direction=Email.Direction.RECEIVED,
            from_address=address,
            thread_id=thread_id,
            mailbox_owner=person,
            synced_at=timezone.now() if person is not None else None,
        )

    def sent(self, *, days=1, thread_id="", to=("ann@pizzahut.com",)):
        """Carl's reply, `days` old, in his mailbox."""
        return Email.objects.create(
            customer=self.pizza,
            subject="Re: SSO is still broken",
            sender_name="Carl CSM",
            recipient_name="Ann Lee",
            body="Looking at it now.",
            sent_at=timezone.now() - timedelta(days=days),
            direction=Email.Direction.SENT,
            from_address="carl@acme.io",
            to_addresses=list(to),
            thread_id=thread_id,
            mailbox_owner=self.csm,
            synced_at=timezone.now(),
        )

    def engineer(self, email="eve@acme.io", name="Eve Engineer"):
        return User.objects.create_user(
            email=email,
            password="not-a-real-password-x1",
            name=name,
            organisation=self.org,
            function=User.Function.ENGINEERING,
        )

    def facts(self, *, needed=True, covered=None, email=None):
        """A ticket-led diagnosis's stored facts (contract D1 §1.3)."""
        return {
            "jira": {"needed": needed, "covered_by": covered, "reason": ""},
            "engineering": None,
            "unanswered_email": email,
            "health": {"line": None, "renewal_date": None, "renews_soon": False},
        }

    def email_fact(self, email):
        return {
            "id": email.pk,
            "from_name": email.sender_name,
            "address": email.from_address,
            "subject": email.subject,
            "sent_at": email.sent_at.isoformat(),
        }

    @staticmethod
    def step_of(kind, **fields):
        """One step of the planner's answer (contract D2 §1.1)."""
        return {"kind": kind, **fields}
