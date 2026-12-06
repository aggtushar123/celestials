"""End-to-end tier: real server, real HTTP, real test DB. A person has linked
Jira (the OAuth round trip is Atlassian's, so the link is made directly);
Atlassian then reports their account closed. After the nightly report, their
own Jira link endpoint says they are no longer linked."""

from io import StringIO

from django.core.management import call_command
from django.test import LiveServerTestCase, override_settings

from e2e.http import http_get, http_post
from services.accounts.models import User
from services.connectors.models import JiraLink
from services.connectors.tests.atlassian_fake import use_atlassian
from services.connectors.tests.test_jira_privacy import ON, make_link, use_report


@override_settings(**ON)
class JiraPrivacyFlowTests(LiveServerTestCase):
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
        person = User.objects.get(email="dana@acme.io")
        make_link(person.organisation, person.email, "acc-dana", user=person)

        status, body = http_get(self.api("/connectors/jira-link/"), token)
        self.assertEqual(status, 200, body)
        self.assertIsNotNone(body["link"])

        use_atlassian(self)
        report = use_report(self)
        report.answer = {"accounts": [{"accountId": "acc-dana", "status": "closed"}]}
        call_command("report_jira_accounts", stdout=StringIO())

        self.assertFalse(JiraLink.objects.filter(account_id="acc-dana").exists())
        status, body = http_get(self.api("/connectors/jira-link/"), token)
        self.assertEqual(status, 200, body)
        self.assertIsNone(body["link"])
