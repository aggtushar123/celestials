"""Outlook in Communications, as fully as Gmail for reading: 12 months of
history imported a pass at a time, the HTML body (sanitised like Gmail's),
the files each message carries (listed at sync, fetched on first open), and
a pass every minute rather than every ten. Changes made in Alfred stay in
Alfred, as before."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import SimpleTestCase, override_settings
from django.utils import timezone

from services.mail import loop, sync
from services.mail.models import MailAttachment, MailboxConnection, MailMessage
from services.mail.providers.base import Credentials, ProviderError
from services.mail.providers.microsoft import (
    MicrosoftProvider,
    graph_attachment,
    parse_graph_message,
)

from .gmail_fixtures import GmailFixture
from .graph_fake import CREDENTIALS, outlook_connection

PDF = b"%PDF-1.4 renewal quote"
LONG_ID = "AAMkAGI2" + "x" * 120  # Graph attachment ids run long


def graph_item(
    mid="m1", *, html=True, files=False, modified="2026-06-01T10:00:00Z", folder="F-inbox"
):
    return {
        "id": mid,
        "conversationId": "c-" + mid,
        "subject": "Renewal",
        "from": {"emailAddress": {"address": "pat@pizzahut.com", "name": "Pat"}},
        "toRecipients": [{"emailAddress": {"address": "dana@acme.io", "name": "Dana"}}],
        "ccRecipients": [],
        "receivedDateTime": "2026-06-01T10:00:00Z",
        "sentDateTime": "2026-06-01T10:00:00Z",
        "lastModifiedDateTime": modified,
        "body": (
            {"contentType": "html", "content": "<p>Hello <b>Dana</b></p><script>alert(1)</script>"}
            if html
            else {"contentType": "text", "content": "Hello Dana"}
        ),
        "bodyPreview": "Hello Dana",
        "isDraft": False,
        "isRead": False,
        "flag": {"flagStatus": "notFlagged"},
        "importance": "normal",
        "parentFolderId": folder,
        "hasAttachments": files,
    }


FILES = [
    {
        "id": LONG_ID,
        "name": "quote.pdf",
        "contentType": "application/pdf",
        "size": 22,
        "isInline": False,
    },
    {"id": "img-1", "name": "logo.png", "contentType": "image/png", "size": 10, "isInline": True},
]


class FakeGraph:
    """The Graph routes a mailbox pass touches: well-known folders, the
    message listing (one page per call to `pages`), each message's files."""

    def __init__(self, pages):
        self.pages = list(pages)
        self.calls = []

    def __call__(
        self, method, url, *, headers=None, data=None, form=None, timeout=30, allowed_hosts=None
    ):
        parts = urlsplit(url)
        self.calls.append(url)
        if "/me/mailFolders/" in parts.path:
            known = parts.path.rsplit("/", 1)[-1]
            if known in ("inbox", "sentitems"):
                return {"id": "F-" + ("inbox" if known == "inbox" else "sent")}
            raise ProviderError("404 from graph.microsoft.com", status=404)
        if parts.path.endswith("/attachments"):
            return {"value": FILES}
        if parts.path.endswith("/me/messages"):
            items, more = self.pages.pop(0) if self.pages else ([], False)
            page = {"value": items}
            if more:
                page["@odata.nextLink"] = (
                    "https://graph.microsoft.com/v1.0/me/messages?$skiptoken=next"
                )
            return page
        raise AssertionError(f"unexpected Graph call {url}")

    def listing_filter(self):
        first = next(u for u in self.calls if urlsplit(u).path.endswith("/me/messages"))
        return parse_qs(urlsplit(first).query)["$filter"][0]


class ParseTests(SimpleTestCase):
    def test_keeps_the_html_body_and_a_plain_text_copy(self):
        message = parse_graph_message(graph_item(), {"F-inbox": "inbox"})
        self.assertIn("<b>Dana</b>", message.html)
        self.assertEqual(message.body.split(), ["Hello", "Dana"])

    def test_a_plain_text_body_has_no_html(self):
        message = parse_graph_message(graph_item(html=False))
        self.assertEqual((message.body, message.html), ("Hello Dana", ""))

    def test_files_come_through_in_the_mailbox_shape(self):
        message = parse_graph_message(graph_item(), None, [graph_attachment(f) for f in FILES])
        pdf = message.attachments[0]
        self.assertEqual(
            (
                pdf["attachment_id"],
                pdf["filename"],
                pdf["mime_type"],
                pdf["size"],
                pdf["is_inline"],
            ),
            (LONG_ID, "quote.pdf", "application/pdf", 22, False),
        )
        self.assertTrue(message.attachments[1]["is_inline"])


@override_settings(MAIL_IMPORT_MONTHS=12, MAIL_OUTLOOK_PASS_LIMIT=2)
class FetchTests(SimpleTestCase):
    def fetch(self, fake, cursor=""):
        provider = MicrosoftProvider()
        with patch("services.mail.providers.microsoft.http_json", fake):
            found, newest, _ = provider.fetch_messages(
                Credentials(address="dana@acme.io", data=dict(CREDENTIALS)), cursor
            )
        return provider, found, newest

    def test_the_first_pass_reaches_back_twelve_months(self):
        fake = FakeGraph([([graph_item()], False)])
        self.fetch(fake)
        since = fake.listing_filter().split(" ge ")[1]
        start = datetime.fromisoformat(since.replace("Z", "+00:00"))
        self.assertAlmostEqual((datetime.now(UTC) - start).days, 365, delta=1)

    def test_a_later_pass_carries_on_from_its_cursor(self):
        fake = FakeGraph([([], False)])
        self.fetch(fake, cursor="2026-11-01T00:00:00Z")
        self.assertEqual(fake.listing_filter(), "lastModifiedDateTime ge 2026-11-01T00:00:00Z")

    def test_a_pass_stops_at_its_limit_and_says_more_is_waiting(self):
        fake = FakeGraph([([graph_item("a"), graph_item("b")], True)])
        provider, found, newest = self.fetch(fake)
        self.assertEqual(len(found), 2)
        self.assertTrue(provider.more)
        provider, _, _ = self.fetch(FakeGraph([([graph_item("c")], False)]), cursor=newest)
        self.assertFalse(provider.more)

    def test_files_are_listed_only_for_messages_that_have_them(self):
        fake = FakeGraph([([graph_item("a", files=True), graph_item("b")], False)])
        _, found, _ = self.fetch(fake)
        listed = [u for u in fake.calls if u.split("?")[0].endswith("/attachments")]
        self.assertEqual(len(listed), 1)
        self.assertEqual([len(m.attachments) for m in found], [2, 0])


class SyncTests(GmailFixture):
    def setUp(self):
        super().setUp()
        self.mailbox = outlook_connection(self.dana)

    def run_pass(self, fake):
        with patch("services.mail.providers.microsoft.http_json", fake):
            sync.sync_mailbox(self.mailbox)
        self.mailbox.refresh_from_db()

    def test_a_pass_stores_the_sanitised_html_and_the_files(self):
        self.run_pass(FakeGraph([([graph_item("m1", files=True)], False)]))
        row = MailMessage.objects.get(connection=self.mailbox)
        self.assertIn("<b>Dana</b>", row.html_body)
        self.assertNotIn("<script", row.html_body)
        self.assertTrue(row.has_attachments)
        files = list(row.attachments.order_by("part_id"))
        self.assertEqual([f.part_id for f in files], ["o1", "o2"])
        self.assertEqual(files[0].gmail_attachment_id, LONG_ID)
        self.assertEqual((files[0].filename, files[1].is_inline), ("quote.pdf", True))

    def test_seen_again_it_is_not_duplicated(self):
        self.run_pass(FakeGraph([([graph_item("m1", files=True)], False)]))
        self.mailbox.sync_cursor = ""
        self.mailbox.save(update_fields=["sync_cursor"])
        self.run_pass(FakeGraph([([graph_item("m1", files=True)], False)]))
        self.assertEqual(MailMessage.objects.filter(connection=self.mailbox).count(), 1)
        self.assertEqual(MailAttachment.objects.count(), 2)

    @override_settings(MAIL_OUTLOOK_PASS_LIMIT=1)
    def test_an_unfinished_import_is_due_again_straight_away(self):
        self.run_pass(FakeGraph([([graph_item("a")], True)]))
        self.assertIsNotNone(self.mailbox.wake_at)
        self.assertIn(self.mailbox.pk, [c.pk for c in loop.claim_due(now=timezone.now())])

    def test_a_finished_pass_leaves_a_concurrent_wake_alone(self):
        woken = timezone.now() - timedelta(seconds=5)
        MailboxConnection.objects.filter(pk=self.mailbox.pk).update(wake_at=woken)
        self.mailbox.refresh_from_db()
        self.run_pass(FakeGraph([([graph_item("a")], False)]))
        self.assertEqual(self.mailbox.wake_at, woken)


class ScheduleTests(GmailFixture):
    def test_outlook_is_due_every_minute(self):
        mailbox = outlook_connection(self.dana)
        now = timezone.now()
        MailboxConnection.objects.filter(pk=mailbox.pk).update(
            last_synced_at=now - timedelta(seconds=30)
        )
        self.assertFalse(MailboxConnection.objects.filter(loop.due_q(now), pk=mailbox.pk).exists())
        MailboxConnection.objects.filter(pk=mailbox.pk).update(
            last_synced_at=now - timedelta(seconds=61)
        )
        self.assertTrue(MailboxConnection.objects.filter(loop.due_q(now), pk=mailbox.pk).exists())


class DownloadTests(GmailFixture):
    def setUp(self):
        super().setUp()
        self.mailbox = outlook_connection(self.dana)
        with patch(
            "services.mail.providers.microsoft.http_json",
            FakeGraph([([graph_item("m1", files=True)], False)]),
        ):
            sync.sync_mailbox(self.mailbox)
        self.pdf = MailAttachment.objects.get(filename="quote.pdf")
        self.client.force_authenticate(self.dana)

    def get(self):
        return self.client.get(f"/api/v1/mail/attachments/{self.pdf.pk}/download/")

    def test_the_first_open_fetches_the_file_from_outlook_and_caches_it(self):
        with patch("services.mail.providers.microsoft.http_bytes", return_value=PDF) as fetched:
            response = self.get()
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), PDF)
            url = fetched.call_args.args[0]
            self.assertIn("/me/messages/m1/attachments/", url)
            self.assertTrue(url.endswith("/$value"))
            self.get()
            self.assertEqual(fetched.call_count, 1)

    def test_a_file_outlook_no_longer_has_is_gone(self):
        gone = ProviderError("404 from graph.microsoft.com", status=404)
        with patch("services.mail.providers.microsoft.http_bytes", side_effect=gone):
            response = self.get()
        self.assertEqual(response.status_code, 410)

    def test_a_lost_grant_marks_the_mailbox_for_reconnecting(self):
        lost = ProviderError("401 from graph.microsoft.com", status=401, reauth=True)
        with patch("services.mail.providers.microsoft.http_bytes", side_effect=lost):
            response = self.get()
        self.assertEqual(response.status_code, 409)
        self.mailbox.refresh_from_db()
        self.assertEqual(self.mailbox.status, MailboxConnection.Status.ERROR)

    def test_the_message_detail_says_the_file_can_be_opened(self):
        row = MailMessage.objects.get(connection=self.mailbox)
        body = self.client.get(f"/api/v1/mail/messages/{row.pk}/").json()
        pdf = next(f for f in body["attachments"] if f["filename"] == "quote.pdf")
        self.assertTrue(pdf["available"])
