"""End-to-end tier: real server, real HTTP, real test DB. A person whose
Outlook is connected (the OAuth round trip is Microsoft's, so the
connection is made directly) has a pass run; their Communications inbox then
lists the mail with its HTML body and files, and a file opens over HTTP."""

import json
import urllib.request
from unittest.mock import patch

from django.test import LiveServerTestCase

from e2e.http import http_get, http_post
from services.accounts.models import User
from services.mail import sync
from services.mail.tests.graph_fake import outlook_connection
from services.mail.tests.test_outlook_mailbox import PDF, FakeGraph, graph_item


class OutlookMailboxFlowTests(LiveServerTestCase):
    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def test_full_flow(self):
        status, body = http_post(
            self.api("/auth/signup/"),
            {
                "organisation_name": "Acme Inc",
                "name": "Dana CSM",
                "email": "dana@acme.io",
                "password": "supersecret1",
            },
        )
        self.assertEqual(status, 201, body)
        token = body["access"]
        mailbox = outlook_connection(User.objects.get(email="dana@acme.io"))

        with patch(
            "services.mail.providers.microsoft.http_json",
            FakeGraph([([graph_item("m1", files=True)], False)]),
        ):
            sync.sync_mailbox(mailbox)

        status, listing = http_get(self.api("/mail/messages/?folder=inbox"), token=token)
        self.assertEqual(status, 200, listing)
        self.assertEqual([m["subject"] for m in listing["results"]], ["Renewal"])
        message_id = listing["results"][0]["id"]

        status, detail = http_get(self.api(f"/mail/messages/{message_id}/"), token=token)
        self.assertEqual(status, 200, detail)
        self.assertIn("<b>Dana</b>", detail["html_body"])
        pdf = next(f for f in detail["attachments"] if f["filename"] == "quote.pdf")

        request = urllib.request.Request(
            f"{self.live_server_url}{pdf['download_url']}",
            headers={"Authorization": f"Bearer {token}"},
        )
        with patch("services.mail.providers.microsoft.http_bytes", return_value=PDF):
            with urllib.request.urlopen(request) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read(), PDF)
        json.dumps(detail)  # the detail payload is plain JSON throughout
