"""The guided agent's email from whichever mailbox the runner connected
(2026-11-21): with Outlook, "Write an email" keeps the draft in Alfred (no
Gmail outbox) and "Send it" sends it; IMAP still can't. The model is
patched; the mailbox is the outside fake."""

from services.agents.tests.test_guided_kinds import Guided
from services.mail.agent_send import IMAP
from services.mail.models import MailboxConnection, MailDraft, MailOutbox
from services.mail.tests.graph_fake import CREDENTIALS

from .guided_fixtures import BUNDLE


class OutlookGuided(Guided):
    def setUp(self):
        super().setUp()
        # Carl's mailbox is Outlook (the same row: threads keep their mailbox).
        self.inbox.provider = MailboxConnection.Provider.MICROSOFT
        self.inbox.granted_scopes = []
        self.inbox.set_credentials(dict(CREDENTIALS))
        self.inbox.save()

    def written(self):
        bundle = self.guided_bundle()
        self.model()
        self.ran(self.csm, bundle, "record.diagnose")
        step, body = self.ran(self.csm, bundle, "mail.compose")
        return bundle, step, body


class OutlookComposeTests(OutlookGuided):
    def test_the_steps_can_run_with_outlook(self):
        bundle = self.guided_bundle()
        body = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()
        compose = self.row(body, "mail.compose")
        self.assertIsNone(compose["disabled_reason"])
        self.assertEqual(compose["preview"]["compose"]["from"], self.inbox.address)

    def test_it_drafts_in_alfred_and_queues_nothing_for_gmail(self):
        _, step, body = self.written()
        self.assertEqual(step.status, "applied", step.error)
        draft = MailDraft.objects.get(pk=step.result["draft_id"])
        self.assertEqual(
            (draft.connection_id, draft.to, draft.status, draft.gmail_state),
            (
                self.inbox.pk,
                [["Ann Lee", "ann@pizzahut.com"]],
                MailDraft.Status.OPEN,
                MailDraft.GmailState.LOCAL,
            ),
        )
        self.assertFalse(MailOutbox.objects.filter(draft=draft).exists())
        self.assertEqual(
            self.row(body, "mail.compose")["preview"]["compose"]["from"], self.inbox.address
        )

    def test_imap_still_cannot_write_it(self):
        MailboxConnection.objects.filter(pk=self.inbox.pk).update(
            provider=MailboxConnection.Provider.IMAP
        )
        bundle = self.guided_bundle()
        body = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()
        row = self.row(body, "mail.compose")
        self.assertEqual((row["can_run"], row["disabled_reason"]), (False, IMAP))


class OutlookSendTests(OutlookGuided):
    def test_it_sends_from_outlook_and_files_it_on_the_record(self):
        bundle, _, _ = self.written()
        step, body = self.ran(self.csm, bundle, "mail.send_draft")
        self.assertEqual(step.status, "applied", step.error)
        [sent] = self.mail.sent
        self.assertEqual((sent["mailbox"], sent["to"]), (self.inbox.pk, ["ann@pizzahut.com"]))
        self.assertEqual(body["status"], "done")

    def test_an_edit_rewrites_the_draft_without_queueing_it(self):
        bundle, _, _ = self.written()
        step, _ = self.ran(
            self.csm,
            bundle,
            "mail.send_draft",
            {"subject": "A plan for Pizza Hut", "body": "Hi Ann."},
        )
        self.assertEqual(step.status, "applied", step.error)
        self.assertEqual(self.mail.sent[0]["subject"], "A plan for Pizza Hut")
        draft = MailDraft.objects.get(pk=step.payload["draft_id"])
        self.assertFalse(MailOutbox.objects.filter(draft=draft).exists())

    def test_an_unanswered_send_that_went_is_settled_on_retry_never_sent_twice(self):
        bundle, _, _ = self.written()
        self.mail.drop_next()
        step, _ = self.ran(self.csm, bundle, "mail.send_draft")
        self.assertEqual(step.status, "failed")
        again = self.retry(self.csm, step)
        self.assertEqual(again.status_code, 200, again.content)
        step.refresh_from_db()
        self.assertEqual(step.status, "applied", step.error)
        self.assertEqual(len(self.mail.sent), 1)
        self.assertEqual(self.mail.lookups, [f"draft-{step.payload['draft_id']}"])

    def test_an_unanswered_send_that_did_not_go_is_sent_on_retry(self):
        bundle, _, _ = self.written()
        send = self.steps_of(bundle)["mail.send_draft"]
        MailDraft.objects.filter(pk=send.payload["draft_id"]).update(
            status=MailDraft.Status.SENDING
        )
        step, _ = self.ran(self.csm, bundle, "mail.send_draft")
        self.assertEqual(step.status, "applied", step.error)
        self.assertEqual(len(self.mail.sent), 1)
