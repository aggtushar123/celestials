"""End-to-end tier: real server, real HTTP, real test DB. No Google, no model.

Faiz (a CSM) has Monthly Customer Portfolio Review with CS leadership
tomorrow at 10:00. Saving the meeting proposes the deck at once (no calendar
sync, no deliver tick). It is on his Work feed and on GET /calendar/meetings/
as the meeting's prep. Yes builds Portfolio Health & Renewals Brief from his
book; Download is a .pptx. Alice (view-all) cannot read it."""

import io
import urllib.parse
import urllib.request
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.test import LiveServerTestCase
from django.utils import timezone
from pptx import Presentation

from e2e.http import http_get, http_post
from services.accounts.models import User
from services.agents.models import AgentBundle
from services.billing.models import BillingAccount
from services.calendar.models import Meeting
from services.customers.models import Customer, HealthSnapshot, Opportunity, Ticket
from services.metrics.models import AgentAction
from services.notifications.models import Notification
from services.work.clock import zone_for

TITLE = "Monthly Customer Portfolio Review"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


def http_get_bytes(url, token):
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request) as response:
        return (
            response.status,
            response.headers.get("Content-Type"),
            response.headers.get("Content-Disposition"),
            response.read(),
        )


class PortfolioReviewFlowTests(LiveServerTestCase):
    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def test_saving_the_meeting_puts_the_deck_on_work_at_once(self):
        status, body = http_post(
            self.api("/auth/signup/"),
            {
                "organisation_name": "Acme Inc",
                "name": "Alice Admin",
                "email": "alice@acme.io",
                "password": "supersecret1",
            },
        )
        self.assertEqual(status, 201, body)
        alice = body["access"]
        BillingAccount.objects.filter(organisation__name="Acme Inc").update(seats_limit=10)
        made = http_post(
            self.api("/auth/users/"),
            {"name": "Faiz Jamal", "email": "faiz@acme.io", "password": "memberpass12"},
            token=alice,
        )
        self.assertEqual(made[0], 201, made[1])
        faiz = User.objects.get(pk=made[1]["id"])
        User.objects.filter(pk=faiz.pk).update(function=User.Function.CS)
        org = faiz.organisation
        today = timezone.localdate()
        pizza = Customer.objects.create(
            organisation=org,
            name="Pizza Hut",
            owner=faiz,
            health_score=Decimal("6.1"),
            arr_billed_at_account=Decimal(300_000),
            renewal_date=today + timedelta(days=19),
        )
        HealthSnapshot.objects.create(
            customer=pizza, captured_on=today - timedelta(days=20), health_score=Decimal("7.8")
        )
        Ticket.objects.create(
            customer=pizza,
            ticket_number="TKT-7001",
            title="SSO login failures",
            priority=Ticket.Priority.CRITICAL,
            status=Ticket.Status.OPEN,
            opened_at=timezone.now() - timedelta(days=4),
        )
        won = Opportunity.objects.create(
            customer=pizza,
            title="Pizza Hut renewal",
            stage=Opportunity.Stage.CLOSED_WON,
            mrr=Decimal("2500"),
            department=User.Function.CS,
        )
        Opportunity.objects.filter(pk=won.pk).update(
            stage_changed_at=timezone.now() - timedelta(days=5)
        )

        # Tomorrow at 10:00 in the workspace's zone: a fixed offset from now
        # lands two days out late in the evening, and prep looks one day ahead.
        zone = zone_for(org)
        tomorrow = timezone.now().astimezone(zone).date() + timedelta(days=1)
        starts = datetime.combine(tomorrow, time(10), tzinfo=zone)
        meeting = Meeting.objects.create(
            organisation=org,
            owner=faiz,
            google_event_id="revenact-demo-portfolio-review-e2e",
            title=TITLE,
            starts_at=starts,
            ends_at=starts + timedelta(hours=1),
            organizer_email=faiz.email,
        )

        bundle = AgentBundle.objects.get(source=AgentBundle.Source.MEETING)
        step = bundle.steps.get()
        self.assertEqual(
            (bundle.routed_user_id, bundle.agent, step.kind, step.payload["meeting_id"]),
            (faiz.pk, "cs", AgentAction.Kind.REPORT_PORTFOLIO, meeting.pk),
        )
        told = Notification.objects.get(recipient=faiz)
        self.assertEqual(told.kind, Notification.Kind.AGENT_BUNDLE_PRIORITY)
        self.assertEqual(told.link, f"/work?queue=mine&kind=bundle&bundle={bundle.pk}")

        token = http_post(
            self.api("/auth/login/"), {"email": "faiz@acme.io", "password": "memberpass12"}
        )[1]["access"]
        window = urllib.parse.urlencode(
            {
                "from": (timezone.now() - timedelta(hours=1)).isoformat(),
                "to": (timezone.now() + timedelta(days=3)).isoformat(),
            }
        )
        status, cal = http_get(f"{self.api('/calendar/meetings/')}?{window}", token=token)
        self.assertEqual(status, 200, cal)
        row = next(m for m in cal["meetings"] if m["title"] == TITLE)
        self.assertEqual(
            row["prep"],
            {"bundle_id": bundle.pk, "kind": "report.portfolio", "status": "proposed"},
        )

        status, feed = http_get(self.api("/work/feed/"), token=token)
        self.assertEqual(status, 200, feed)
        decide = next(g for g in feed["groups"] if g["key"] == "decide")
        item = next(r for r in decide["items"] if r["key"] == f"bundle:{bundle.pk}")
        self.assertEqual(item["detail"]["source"]["kind"], "meeting")
        self.assertIsNone(item["record"])

        status, opened = http_get(self.api(f"/agents/bundles/{bundle.pk}/"), token=token)
        self.assertEqual(status, 200, opened)
        self.assertTrue(opened["guided"])
        self.assertIn("Should I create the deck for it?", opened["steps"][0]["question"])

        ran = http_post(
            self.api(f"/agents/bundles/{bundle.pk}/steps/{step.pk}/run/"), {}, token=token
        )
        self.assertEqual(ran[0], 200, ran[1])
        preview = ran[1]["bundle"]["steps"][0]["preview"]["portfolio_deck"]
        self.assertEqual(preview["report"]["title"], "Portfolio Health & Renewals Brief")
        self.assertEqual(preview["report"]["totals"]["declined"], 1)
        self.assertEqual(preview["report"]["won"][0]["name"], "Pizza Hut renewal")
        self.assertIn("TKT-7001", str(preview["report"]["health"]))

        status, content_type, disposition, data = http_get_bytes(
            f"{self.live_server_url}{preview['download_url']}", token
        )
        self.assertEqual(status, 200)
        self.assertEqual(content_type, PPTX)
        self.assertRegex(
            disposition,
            r'^attachment; filename="portfolio-health-renewals-brief-\d{4}-\d{2}-\d{2}\.pptx"$',
        )
        text = "\n".join(
            shape.text_frame.text
            for slide in Presentation(io.BytesIO(data)).slides
            for shape in slide.shapes
            if shape.has_text_frame
        )
        self.assertIn("Portfolio Health & Renewals Brief", text)
        self.assertIn("Pizza Hut", text)

        alice_token = http_post(
            self.api("/auth/login/"), {"email": "alice@acme.io", "password": "supersecret1"}
        )[1]["access"]
        self.assertEqual(
            http_get(self.api(f"/agents/bundles/{bundle.pk}/"), token=alice_token)[0], 404
        )
        self.assertEqual(
            http_get(f"{self.live_server_url}{preview['download_url']}", token=alice_token)[0], 404
        )
