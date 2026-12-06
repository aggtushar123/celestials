"""End-to-end tier: real server, real HTTP, real test DB; Slack, Microsoft
Graph and the model are fakes. Nothing leaves the process.

Journey (2026-11-21): the guided agent's email from whichever mailbox the
runner connected. Carl's mailbox is Outlook. A colleague asks in #support for
Pizza Hut to be diagnosed and fixed; Carl answers each question: the
diagnosis, the email written (kept in Alfred, as Outlook holds no draft for
it), then sent from his Outlook through Graph's sendMail. The sent email is
filed on Pizza Hut and added to Alfred."""

from unittest.mock import patch

from django.test import LiveServerTestCase

from e2e import test_guided_agent_flow as gmail_flow
from e2e.agent_round2_world import Round2World
from e2e.http import http_get
from services.accounts.models import User
from services.agents.models import SignalThread
from services.customers.models import Contact, Email, SlackConversation
from services.mail.models import MailDraft, MailOutbox
from services.mail.tests.graph_fake import FakeGraph, outlook_connection


class GuidedOutlookFlowTests(Round2World, LiveServerTestCase):
    # The Gmail journey's helpers, without its Gmail test.
    model = gmail_flow.GuidedAgentFlowTests.model
    answer_yes = gmail_flow.GuidedAgentFlowTests.answer_yes
    choose_to_diagnose = gmail_flow.GuidedAgentFlowTests.choose_to_diagnose
    sync = gmail_flow.GuidedAgentFlowTests.sync

    def setUp(self):
        self.use_world_fakes()
        self.graph = FakeGraph()
        patcher = patch("services.mail.providers.microsoft.http_json", self.graph)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_guided_email_is_written_and_sent_from_outlook(self):
        alice, carl, pizza = self.workspace()
        Contact.objects.create(
            customer=pizza, name="Ann Lee", email="ann@pizzahut.com", role="champion"
        )
        mailbox = outlook_connection(User.objects.get(pk=carl.pk))
        self.connect_slack_and_jira(alice)

        self.slack.channels["C0SUPPORT"] = []
        self.slack.say("C0SUPPORT", "U0FAIZ", gmail_flow.ASK)
        self.sync()
        thread = SignalThread.objects.get(conversation=SlackConversation.objects.get())
        bundle = self.read_thread(carl.organisation, thread, "message ", gmail_flow.TRIO)

        token = self.login("carl@acme.io")
        status, detail = http_get(self.api(f"/agents/bundles/{bundle.pk}/"), token)
        self.assertEqual(status, 200, detail)
        choose, diagnose = detail["steps"]

        with self.model(pizza.pk):
            self.choose_to_diagnose(token, bundle.pk, choose["id"])
            body = self.answer_yes(token, bundle.pk, diagnose["id"])
            compose, send = body["steps"][2:]
            # Outlook is enough: nothing asks for Gmail.
            self.assertIsNone(compose["disabled_reason"])
            self.assertIsNone(send["disabled_reason"])
            body = self.answer_yes(token, bundle.pk, compose["id"])
            self.assertEqual(body["steps"][2]["status"], "applied", body["steps"][2]["error"])
            draft = MailDraft.objects.get(owner=carl)
            self.assertEqual(draft.connection_id, mailbox.pk)
            self.assertFalse(MailOutbox.objects.filter(draft=draft).exists())
            body = self.answer_yes(token, bundle.pk, send["id"])

        sent = body["steps"][3]
        self.assertEqual(body["status"], "done", [s["error"] for s in body["steps"]])
        self.assertEqual(sent["status"], "applied", sent["error"])
        [posted] = self.graph.posted
        self.assertEqual(
            [r["emailAddress"]["address"] for r in posted["toRecipients"]], ["ann@pizzahut.com"]
        )
        self.assertEqual(posted["subject"], "Fixing your login issues")
        draft.refresh_from_db()
        self.assertEqual(draft.status, MailDraft.Status.SENT)
        email = Email.objects.get(pk=sent["outputs"]["email_id"])
        self.assertEqual((email.customer_id, email.mailbox_id), (pizza.pk, mailbox.pk))
        self.assertIsNotNone(email.shared_at)
