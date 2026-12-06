"""Atlassian personal data reporting (services/connectors/jira_privacy.py):
every linked account is reported, a closed one is erased, an updated one is
read again (or blanked when it can't be). Atlassian is a fake."""

import time
from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from core.models import AuditEvent
from services.accounts.models import Organisation, User
from services.connectors import jira_privacy
from services.connectors.models import JiraLink
from services.connectors.providers.base import ProviderError
from services.connectors.tests.atlassian_fake import CLOUD, use_atlassian

ON = {"ATLASSIAN_OAUTH_CLIENT_ID": "cid", "ATLASSIAN_OAUTH_CLIENT_SECRET": "secret"}


class FakeReport:
    """Atlassian's /app/report-accounts/: records each request, answers with
    `answer` ({} is its 204), or raises `error`."""

    def __init__(self):
        self.requests = []
        self.answer = {}
        self.error = None

    def __call__(self, method, url, *, headers=None, data=None, **kwargs):
        assert (method, url) == ("POST", jira_privacy.REPORT_URL), url
        self.requests.append({"auth": headers["Authorization"], "accounts": data["accounts"]})
        if self.error:
            raise self.error
        return self.answer


def use_report(testcase):
    from unittest.mock import patch

    fake = FakeReport()
    patcher = patch("services.connectors.jira_privacy.http_json", fake)
    patcher.start()
    testcase.addCleanup(patcher.stop)
    return fake


def make_link(org, email, account_id, *, status=JiraLink.Status.LINKED, token="at-0", user=None):
    user = user or User.objects.create_user(
        email=email, password="x" * 12, name=email.split("@")[0], organisation=org
    )
    link = JiraLink(
        organisation=org,
        user=user,
        account_id=account_id,
        name=user.name,
        email=email,
        sites=[{"cloud_id": CLOUD, "url": "https://acme.atlassian.net", "name": "acme"}],
        status=status,
    )
    link.set_credentials(
        {"access_token": token, "refresh_token": "rt-x", "expires_at": time.time() + 3600}
    )
    link.save()
    return link


@override_settings(**ON)
class ReportTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme")
        self.atlassian = use_atlassian(self)
        self.report = use_report(self)

    def test_nothing_is_sent_without_links(self):
        self.assertEqual(jira_privacy.report()["reported"], 0)
        self.assertEqual(self.report.requests, [])

    @override_settings(ATLASSIAN_OAUTH_CLIENT_ID="", ATLASSIAN_OAUTH_CLIENT_SECRET="")
    def test_nothing_is_sent_when_the_app_is_off(self):
        make_link(self.org, "carl@acme.io", "acc-carl")
        jira_privacy.report()
        self.assertEqual(self.report.requests, [])

    def test_each_account_is_reported_with_when_its_data_was_read(self):
        carl = make_link(self.org, "carl@acme.io", "acc-carl")
        read = timezone.now() - timedelta(days=3)
        dana = make_link(self.org, "dana@acme.io", "acc-dana")
        JiraLink.objects.filter(pk=dana.pk).update(profile_at=read)
        counts = jira_privacy.report()
        (sent,) = self.report.requests
        self.assertEqual(sent["auth"], "Bearer at-0")
        by_id = {a["accountId"]: a["updatedAt"] for a in sent["accounts"]}
        self.assertEqual(set(by_id), {"acc-carl", "acc-dana"})
        self.assertEqual(by_id["acc-dana"], jira_privacy._iso(read))
        self.assertEqual(by_id["acc-carl"], jira_privacy._iso(carl.linked_at))
        self.assertTrue(by_id["acc-carl"].endswith("Z"))
        self.assertEqual(counts["reported"], 2)
        self.assertEqual(JiraLink.objects.count(), 2)  # 204: nothing to do

    def test_ninety_accounts_go_per_request(self):
        for n in range(95):
            make_link(self.org, f"p{n}@acme.io", f"acc-{n:03}")
        jira_privacy.report()
        self.assertEqual([len(r["accounts"]) for r in self.report.requests], [90, 5])

    def test_a_closed_account_is_erased_and_audited(self):
        make_link(self.org, "carl@acme.io", "acc-carl")
        make_link(self.org, "dana@acme.io", "acc-dana")
        self.report.answer = {"accounts": [{"accountId": "acc-carl", "status": "closed"}]}
        counts = jira_privacy.report()
        self.assertEqual(counts["erased"], 1)
        self.assertEqual(list(JiraLink.objects.values_list("account_id", flat=True)), ["acc-dana"])
        event = AuditEvent.objects.get(action="jira.unlink")
        self.assertEqual(event.metadata, {"reason": "atlassian_account_closed"})

    def test_an_updated_account_is_read_again(self):
        make_link(self.org, "carl@acme.io", "acc-carl")
        self.atlassian.me = {
            "accountId": "acc-carl",
            "displayName": "Carl Lee-Park",
            "emailAddress": "carl.lp@acme.io",
        }
        self.report.answer = {"accounts": [{"accountId": "acc-carl", "status": "updated"}]}
        counts = jira_privacy.report()
        link = JiraLink.objects.get()
        self.assertEqual((link.name, link.email), ("Carl Lee-Park", "carl.lp@acme.io"))
        self.assertIsNotNone(link.profile_at)
        self.assertEqual(counts["refreshed"], 1)

    def test_an_updated_account_that_cannot_be_read_is_blanked(self):
        make_link(self.org, "carl@acme.io", "acc-carl")
        make_link(self.org, "dana@acme.io", "acc-dana", status=JiraLink.Status.LOST)
        self.report.answer = {"accounts": [{"accountId": "acc-dana", "status": "updated"}]}
        counts = jira_privacy.report()
        dana = JiraLink.objects.get(account_id="acc-dana")
        self.assertEqual((dana.name, dana.email), ("", ""))
        self.assertIsNotNone(dana.profile_at)
        self.assertEqual(counts["blanked"], 1)

    def test_a_lost_link_is_still_reported_using_a_working_ones_token(self):
        make_link(self.org, "dana@acme.io", "acc-dana", status=JiraLink.Status.LOST, token="dead")
        make_link(self.org, "carl@acme.io", "acc-carl", token="at-live")
        jira_privacy.report()
        (sent,) = self.report.requests
        self.assertEqual(sent["auth"], "Bearer at-live")
        self.assertEqual({a["accountId"] for a in sent["accounts"]}, {"acc-carl", "acc-dana"})

    def test_without_a_working_link_nothing_is_sent(self):
        make_link(self.org, "dana@acme.io", "acc-dana", status=JiraLink.Status.LOST)
        counts = jira_privacy.report()
        self.assertEqual(self.report.requests, [])
        self.assertEqual(counts["failed"], 1)

    def test_atlassian_refusing_changes_nothing_and_is_retried_next_run(self):
        make_link(self.org, "carl@acme.io", "acc-carl")
        self.report.error = ProviderError("429 from api.atlassian.com", status=429)
        counts = jira_privacy.report()
        self.assertEqual((counts["reported"], counts["failed"]), (0, 1))
        self.assertEqual(JiraLink.objects.get().name, "carl")

    def test_an_answer_for_an_account_not_asked_about_is_ignored(self):
        make_link(self.org, "carl@acme.io", "acc-carl")
        self.report.answer = {"accounts": [{"accountId": "acc-other", "status": "closed"}]}
        jira_privacy.report()
        self.assertEqual(JiraLink.objects.count(), 1)


@override_settings(**ON)
class CommandTests(TestCase):
    def test_the_nightly_command_reports_and_prints_counts(self):
        org = Organisation.objects.create(name="Acme")
        use_atlassian(self)
        report = use_report(self)
        make_link(org, "carl@acme.io", "acc-carl")
        report.answer = {"accounts": [{"accountId": "acc-carl", "status": "closed"}]}
        out = StringIO()
        call_command("report_jira_accounts", stdout=out)
        self.assertIn("reported=1 erased=1", out.getvalue())
        self.assertFalse(JiraLink.objects.exists())
