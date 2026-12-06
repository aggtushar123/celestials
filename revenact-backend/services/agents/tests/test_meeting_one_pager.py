"""Meeting one pager (owner, 2026-10-19, meeting one pager spec): a meeting
whose title or description asks for a prep gets it, routed to the guest the
description names, else the organiser; the customer one pager, its run and
its .pptx.

AgentsFixture's world: Carl (CS) owns Pizza Hut and reports to Mona; Sam
(Sales) owns Deals Ltd; Alice is an admin with view-all. Carl organises."""

import io
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone
from pptx import Presentation

from core.models import AuditEvent
from services.agents import meeting_prep
from services.agents.models import AgentBundle
from services.agents.tests.fixtures import AgentsFixture
from services.calendar.models import Meeting
from services.customers.models import HealthSnapshot, Opportunity, Ticket
from services.metrics.models import AgentAction

BUNDLE = "/api/v1/agents/bundles/{}/"
STEP_RUN = "/api/v1/agents/bundles/{}/steps/{}/run/"
PAGE = "/api/v1/agents/bundles/{}/steps/{}/one-pager/"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
ASKS_MONA = "Agenda: renewal. Mona, can you make a one pager before we meet?"


class MeetingOnePagerTests(AgentsFixture):
    def setUp(self):
        super().setUp()
        self.now = datetime.combine(timezone.localdate(), time(8, 0), tzinfo=UTC)

    def meeting(self, title="Pizza Hut QBR", *, description="", guests=(), **fields):
        starts = datetime.combine(self.now.date() + timedelta(days=1), time(10, 0), tzinfo=UTC)
        attendees = [{"email": self.csm.email, "organizer": True}] + [
            {"email": user.email, "name": user.name} for user in guests
        ]
        return Meeting.objects.create(
            organisation=self.org,
            owner=self.csm,
            google_event_id=f"evt-{title}-{description[:10]}",
            title=title,
            description=description,
            starts_at=starts,
            ends_at=starts + timedelta(hours=1),
            organizer_email=self.csm.email,
            attendees=attendees,
            **{"customer": self.pizza, **fields},
        )

    def check(self):
        return meeting_prep.check_meetings(now=self.now)

    def only_bundle(self):
        return AgentBundle.objects.get(source=AgentBundle.Source.MEETING)

    def test_the_guest_the_description_asks_gets_the_one_pager_not_the_organiser(self):
        self.meeting(description=ASKS_MONA, guests=[self.mona])
        self.assertEqual(self.check()["made"], 1)
        bundle = self.only_bundle()
        step = bundle.steps.get()
        self.assertEqual((bundle.routed_user, bundle.customer), (self.mona, self.pizza))
        self.assertEqual((step.kind, step.customer), ("report.onepager", self.pizza))
        self.assertEqual(step.payload["asked_by"], self.csm.name)
        body = self.client_for(self.mona).get(BUNDLE.format(bundle.pk)).json()
        self.assertEqual(
            body["steps"][0]["question"],
            f"{self.csm.name} asked you to prepare for Pizza Hut QBR tomorrow at 10:00. "
            "Should I prepare the one pager on Pizza Hut?",
        )
        # Carl asked; the item is Mona's alone.
        self.assertEqual(self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).status_code, 404)

    def test_with_no_guest_named_the_organiser_prepares_it(self):
        self.meeting(description="Can you make a one-pager for this?", guests=[self.mona])
        self.check()
        bundle = self.only_bundle()
        self.assertEqual(bundle.routed_user, self.csm)
        self.assertNotIn("asked_by", bundle.steps.get().payload)
        body = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()
        self.assertTrue(body["steps"][0]["question"].startswith("You have Pizza Hut QBR tomorrow"))

    def test_someone_named_who_is_not_a_guest_is_never_asked(self):
        self.meeting(description=ASKS_MONA)
        self.check()
        self.assertEqual(self.only_bundle().routed_user, self.csm)

    def test_the_description_routes_any_prep_and_a_sales_guest_gets_the_sales_agent(self):
        self.meeting(
            "Monthly sync",
            description="Sam, please prepare the sales review for this.",
            guests=[self.sam],
        )
        self.check()
        bundle = self.only_bundle()
        self.assertEqual((bundle.routed_user, bundle.steps.get().kind), (self.sam, "report.sales"))
        question = self.client_for(self.sam).get(BUNDLE.format(bundle.pk)).json()["steps"][0]
        self.assertTrue(question["question"].startswith(f"{self.csm.name} asked you to prepare"))

    def test_a_sales_guest_on_their_own_customer_prepares_under_the_sales_agent(self):
        self.meeting(description="Sam, one pager please.", guests=[self.sam], customer=self.deals)
        self.check()
        bundle = self.only_bundle()
        self.assertEqual((bundle.routed_user, bundle.agent), (self.sam, "sales"))

    def test_no_one_pager_without_a_customer_the_preparer_may_open(self):
        self.meeting(description=ASKS_MONA, guests=[self.mona], customer=None)
        self.meeting(
            "Deals sync",
            description="Mona, can you make a one pager?",
            guests=[self.mona],
            customer=self.deals,
        )
        counts = self.check()
        self.assertEqual((counts["made"], counts["skipped"]), (0, 2))

    def test_running_it_reads_the_customer_and_only_its_preparer_downloads_it(self):
        today = timezone.localdate()
        HealthSnapshot.objects.create(
            customer=self.pizza, captured_on=today - timedelta(days=20), health_score="8.5"
        )
        type(self.pizza).objects.filter(pk=self.pizza.pk).update(
            health_score=Decimal("6.0"), renewal_date=today + timedelta(days=40)
        )
        Ticket.objects.create(
            customer=self.pizza,
            ticket_number="TKT-9001",
            title="Checkout times out",
            priority=Ticket.Priority.CRITICAL,
            status=Ticket.Status.OPEN,
            opened_at=timezone.localdate() - timedelta(days=3),
        )
        Opportunity.objects.create(
            customer=self.pizza,
            title="Pizza Hut expansion",
            stage=Opportunity.Stage.PROPOSAL_PRICE_REVIEW,
            mrr=Decimal("1200"),
            department="cs",
        )
        self.meeting(description=ASKS_MONA, guests=[self.mona])
        self.check()
        bundle = self.only_bundle()
        step = bundle.steps.get()
        before = self.client_for(self.mona).get(BUNDLE.format(bundle.pk)).json()["steps"][0]
        self.assertEqual(before["preview"]["one_pager"]["counts"], {"tickets": 1, "deals": 1})
        response = self.client_for(self.mona).post(
            STEP_RUN.format(bundle.pk, step.pk), {"fields": {}}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        page = response.json()["bundle"]["steps"][0]["preview"]["one_pager"]
        report = page["report"]
        self.assertEqual(report["record"]["name"], "Pizza Hut")
        self.assertEqual(report["health"]["direction"], "down")
        self.assertEqual([t["number"] for t in report["tickets"]], ["TKT-9001"])
        self.assertEqual([d["title"] for d in report["deals"]], ["Pizza Hut expansion"])
        self.assertIn("Confirm the renewal", report["talking_points"][0])
        self.assertTrue(any("8.5 to 6.0" in point for point in report["talking_points"]))
        self.assertTrue(AuditEvent.objects.filter(action="one_pager.prepared").exists())

        download = self.client_for(self.mona).get(page["download_url"])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download["Content-Type"], PPTX)
        self.assertIn("pizza-hut-one-pager", download["Content-Disposition"])
        deck = Presentation(io.BytesIO(download.content))
        self.assertEqual(len(deck.slides), 1)
        words = " ".join(
            shape.text_frame.text for shape in deck.slides[0].shapes if shape.has_text_frame
        )
        for said in ("Pizza Hut: one pager", "TKT-9001", "Pizza Hut expansion", "Talking points"):
            self.assertIn(said, words)
        for other in (self.csm, self.admin):
            self.assertEqual(
                self.client_for(other).get(PAGE.format(bundle.pk, step.pk)).status_code, 404
            )

    def test_one_open_one_pager_per_meeting(self):
        self.meeting(description=ASKS_MONA, guests=[self.mona])
        self.check()
        self.assertEqual(self.check()["already"], 1)
        self.assertEqual(AgentAction.objects.filter(kind="report.onepager").count(), 1)

    def test_a_title_prep_stays_the_organisers_when_the_description_names_nobody(self):
        self.meeting("Monthly Customer Portfolio Review", description="", guests=[self.mona])
        self.check()
        bundle = self.only_bundle()
        self.assertEqual(
            (bundle.routed_user, bundle.steps.get().kind), (self.csm, "report.portfolio")
        )
