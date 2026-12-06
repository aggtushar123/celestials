"""Sending a draft that lives in Alfred only (services/mail/local_send.py):
the guided agent's email from an Outlook mailbox. Microsoft Graph is the
in-memory fake; nothing leaves the process."""

from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from core.models import AuditEvent
from services.accounts.models import Organisation, User
from services.agents.outside import tools
from services.customers.models import Customer, Email
from services.mail import agent_send, compose, drafts, local_send
from services.mail.models import MailboxConnection, MailDraft, MailMessage, MailOutbox
from services.mail.tests.graph_fake import FakeGraph, outlook_connection

GRAPH = "services.mail.providers.microsoft.http_json"


class World(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme")
        self.carl = User.objects.create_user(
            email="carl@acme.io", password="x" * 12, name="Carl CSM", organisation=self.org
        )
        self.pizza = Customer.objects.create(organisation=self.org, name="Pizza Hut")
        self.mailbox = outlook_connection(self.carl)
        self.graph = FakeGraph()
        patcher = patch(GRAPH, self.graph)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.draft = drafts.create(
            self.mailbox,
            self.carl,
            kind=MailDraft.Kind.NEW,
            source=None,
            content={
                "to": [["Ann Lee", "ann@pizzahut.com"]],
                "cc": [],
                "bcc": [],
                "subject": "Our plan",
                "html": "<p>Hi Ann,</p><p>We hear you.</p>",
                "forwarded": [],
                "record": compose.Record("customer", self.pizza.pk, self.pizza.name),
            },
            now=timezone.now(),
            record_chosen=True,
        )

    def send(self):
        return local_send.send(self.carl, drafts.readable(self.carl, self.draft.pk), self.mailbox)


class LocalSendTests(World):
    def test_an_outlook_draft_stays_in_alfred(self):
        self.assertEqual(self.draft.gmail_state, MailDraft.GmailState.LOCAL)
        self.assertFalse(MailOutbox.objects.filter(draft=self.draft).exists())
        self.assertEqual(self.draft.message.folder, MailMessage.Folder.DRAFTS)

    def test_it_sends_through_graph_files_the_copy_and_marks_the_draft_sent(self):
        placeholder = self.draft.message_id
        email, row_id, provider_id = self.send()
        [posted] = self.graph.posted
        self.assertEqual(
            [r["emailAddress"]["address"] for r in posted["toRecipients"]], ["ann@pizzahut.com"]
        )
        self.assertEqual(posted["subject"], "Our plan")
        self.assertIn(
            {"name": local_send.MARKER, "value": f"draft-{self.draft.pk}"},
            posted["internetMessageHeaders"],
        )
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, MailDraft.Status.SENT)
        self.assertEqual(self.draft.sent_email_id, email.pk)
        self.assertEqual(
            (email.customer_id, email.direction), (self.pizza.pk, Email.Direction.SENT)
        )
        self.assertEqual(provider_id, email.provider_message_id)
        self.assertEqual(self.draft.message_id, row_id)
        self.assertFalse(MailMessage.objects.filter(pk=placeholder).exists())
        event = AuditEvent.objects.get(action="mailbox.sent")
        self.assertEqual(event.metadata["provider"], "microsoft")

    def test_a_refusal_reopens_the_draft_and_files_nothing(self):
        self.graph.refuse_next(500)
        with self.assertRaises(agent_send.Refused) as caught:
            self.send()
        self.assertEqual(caught.exception.sentence, agent_send.REFUSED)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, MailDraft.Status.OPEN)
        self.assertFalse(Email.objects.exists())

    def test_a_lost_grant_says_reconnect_and_marks_the_mailbox(self):
        self.graph.refuse_next(401, reauth=True)
        with self.assertRaises(agent_send.Refused) as caught:
            self.send()
        self.assertEqual(caught.exception.sentence, agent_send.OUTLOOK_EXPIRED)
        self.mailbox.refresh_from_db()
        self.assertEqual(self.mailbox.status, MailboxConnection.Status.ERROR)

    def test_no_answer_leaves_it_sending(self):
        self.graph.drop_next()
        with self.assertRaises(agent_send.Unconfirmed):
            self.send()
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, MailDraft.Status.SENDING)

    def test_a_sent_draft_is_never_sent_again(self):
        self.send()
        with self.assertRaises(agent_send.Refused) as caught:
            self.send()
        self.assertEqual(caught.exception.sentence, drafts.ALREADY_SENT)
        self.assertEqual(len(self.graph.posted), 1)

    def test_an_unanswered_send_found_in_sent_mail_is_settled_without_sending_again(self):
        self.graph.drop_next()
        with self.assertRaises(agent_send.Unconfirmed):
            self.send()
        draft = drafts.readable(self.carl, self.draft.pk)
        found = local_send.settle_unconfirmed(self.carl, draft, self.mailbox)
        self.assertIsNotNone(found)
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, MailDraft.Status.SENT)
        self.assertEqual(len(self.graph.posted), 1)

    def test_an_unanswered_send_not_in_sent_mail_reopens_it(self):
        MailDraft.objects.filter(pk=self.draft.pk).update(status=MailDraft.Status.SENDING)
        draft = drafts.readable(self.carl, self.draft.pk)
        self.assertIsNone(local_send.settle_unconfirmed(self.carl, draft, self.mailbox))
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, MailDraft.Status.OPEN)

    def test_imap_cannot_send_it(self):
        MailboxConnection.objects.filter(pk=self.mailbox.pk).update(
            provider=MailboxConnection.Provider.IMAP
        )
        self.mailbox.refresh_from_db()
        with self.assertRaises(agent_send.Refused) as caught:
            self.send()
        self.assertEqual(caught.exception.sentence, agent_send.IMAP)
        self.assertEqual(self.graph.posted, [])


class ToolTests(World):
    """The agent's mail tool routes an Outlook draft to local_send."""

    def test_the_tool_sends_an_outlook_draft_through_graph(self):
        mailed = tools.MailTool().send_draft(self.mailbox, draft=self.draft, actor=self.carl)
        self.assertEqual(mailed.provider, "microsoft")
        self.assertIsNotNone(mailed.email_id)
        self.assertEqual(len(self.graph.posted), 1)

    def test_the_tool_says_unconfirmed_when_graph_does_not_answer(self):
        self.graph.drop_next()
        with self.assertRaises(tools.Unconfirmed):
            tools.MailTool().send_draft(self.mailbox, draft=self.draft, actor=self.carl)
