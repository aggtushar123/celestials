"""The portfolio review deck (2026-10-18, portfolio review deck spec): the
meeting check, made the moment a meeting is saved; the brief as its organiser
may read it; the guided run; the .pptx download; and the calendar's prep link.

AgentsFixture's world: Carl (CS) owns Pizza Hut and Dough Co, renewing in 30
days; Mona owns Soup Co; Alice is an admin with view-all. Carl organises the
portfolio review."""

import io
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.utils import timezone
from pptx import Presentation

from core.models import AuditEvent
from services.agents import meeting_prep, portfolio_review
from services.agents.models import AgentBundle
from services.agents.tests.fixtures import AgentsFixture
from services.calendar.models import Meeting
from services.customers.models import HealthSnapshot, Opportunity, Ticket
from services.metrics.models import AgentAction
from services.notifications.models import Notification

BUNDLE = "/api/v1/agents/bundles/{}/"
STEP_RUN = "/api/v1/agents/bundles/{}/steps/{}/run/"
DECK = "/api/v1/agents/bundles/{}/steps/{}/deck/"
UNDO = "/api/v1/agents/actions/{}/undo/"
MEETINGS = "/api/v1/calendar/meetings/"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
TITLE = "Monthly Customer Portfolio Review"
MODEL = "services.copilot.anthropic_client.get_completion"
St = Opportunity.Stage


class PortfolioFixture(AgentsFixture):
    def setUp(self):
        super().setUp()
        # 08:00 today (UTC, the workspace's zone): tomorrow 10:00 is 26 hours on.
        self.now = datetime.combine(timezone.localdate(), time(8, 0), tzinfo=UTC)

    def meeting(self, title=TITLE, *, day=1, at=time(10, 0), **fields):
        starts = datetime.combine(self.now.date() + timedelta(days=day), at, tzinfo=UTC)
        values = {
            "organisation": self.org,
            "owner": self.csm,
            "google_event_id": f"evt-{title}-{day}-{at}",
            "title": title,
            "starts_at": starts,
            "ends_at": starts + timedelta(hours=1),
            "organizer_email": self.csm.email,
            **fields,
        }
        return Meeting.objects.create(**values)

    def check(self, now=None):
        return meeting_prep.check_meetings(now=now or self.now)

    def bundle(self):
        self.meeting()
        self.check()
        return AgentBundle.objects.get(source=AgentBundle.Source.MEETING)

    def deal(self, title, stage, amount, *, customer, changed_days, department="cs"):
        row = Opportunity.objects.create(
            customer=customer, title=title, stage=stage, mrr=Decimal(amount), department=department
        )
        Opportunity.objects.filter(pk=row.pk).update(
            stage_changed_at=timezone.now() - timedelta(days=changed_days)
        )
        return row

    def history(self):
        """Dough Co fell from 6.0, Pizza Hut rose from 6.5; Soup Co (Mona's) fell too."""
        today = timezone.localdate()
        for customer, score in ((self.dough, "6.0"), (self.pizza, "6.5"), (self.soup, "9.0")):
            HealthSnapshot.objects.create(
                customer=customer, captured_on=today - timedelta(days=20), health_score=score
            )
        # Older than 30 days: not the window's starting point.
        HealthSnapshot.objects.create(
            customer=self.dough, captured_on=today - timedelta(days=45), health_score="9.9"
        )
        Ticket.objects.create(
            customer=self.dough,
            ticket_number="TKT-7001",
            title="SSO login failures",
            priority=Ticket.Priority.CRITICAL,
            status=Ticket.Status.OPEN,
            opened_at=today - timedelta(days=4),
        )
        self.deal("Pizza Hut renewal", St.CLOSED_WON, 2500, customer=self.pizza, changed_days=5)
        self.deal(
            "Dough analytics add-on", St.CLOSED_LOST, 800, customer=self.dough, changed_days=9
        )
        self.deal("Pizza old expansion", St.CLOSED_WON, 9000, customer=self.pizza, changed_days=45)
        self.deal("Soup expansion", St.CLOSED_WON, 7777, customer=self.soup, changed_days=2)


class MeetingCheckTests(PortfolioFixture):
    def test_tomorrows_portfolio_review_gets_a_cs_deck_bundle_for_its_organiser(self):
        self.meeting()
        self.meeting("Pipeline sync")
        self.meeting(day=3)
        self.meeting(f"{TITLE} (all day)", all_day=True)
        self.assertEqual(self.check()["made"], 1)
        bundle = AgentBundle.objects.get(source=AgentBundle.Source.MEETING)
        self.assertEqual(
            (bundle.routed_to, bundle.routed_user_id, bundle.priority, bundle.agent),
            ("person", self.csm.pk, "high", "cs"),
        )
        step = bundle.steps.get()
        self.assertEqual((step.kind, step.status), ("report.portfolio", "proposed"))
        self.assertEqual(step.payload["title"], TITLE)
        told = Notification.objects.get(recipient=self.csm)
        self.assertEqual(told.kind, Notification.Kind.AGENT_BUNDLE_PRIORITY)
        self.assertEqual(told.link, f"/work?queue=mine&kind=bundle&bundle={bundle.pk}")
        again = self.check()
        self.assertEqual((again["made"], again["already"]), (0, 1))

    def test_the_question_names_the_meeting_and_its_day(self):
        bundle = self.bundle()
        with patch("django.utils.timezone.now", return_value=self.now):
            body = self.client_for(self.csm).get(BUNDLE.format(bundle.pk)).json()
        self.assertTrue(body["guided"])
        self.assertEqual(
            body["steps"][0]["question"],
            f"You have {TITLE} tomorrow at 10:00. Should I create the deck for it?",
        )

    def test_saving_the_meeting_proposes_the_deck_at_once_without_waiting_for_a_tick(self):
        soon = timezone.now() + timedelta(hours=2)
        with self.captureOnCommitCallbacks(execute=True):
            meeting = Meeting.objects.create(
                organisation=self.org,
                owner=self.csm,
                google_event_id="evt-live",
                title=TITLE,
                starts_at=soon,
                ends_at=soon + timedelta(hours=1),
                organizer_email=self.csm.email,
            )
        step = AgentAction.objects.get(kind="report.portfolio")
        self.assertEqual(step.payload["meeting_id"], meeting.pk)
        self.assertEqual(step.bundle.routed_user_id, self.csm.pk)
        # A later sync of the same event never makes a second one.
        with self.captureOnCommitCallbacks(execute=True):
            meeting.location = "Boardroom"
            meeting.save()
        self.assertEqual(AgentBundle.objects.filter(source="meeting").count(), 1)

    def test_a_meeting_without_the_phrase_does_nothing_on_save(self):
        soon = timezone.now() + timedelta(hours=2)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            Meeting.objects.create(
                organisation=self.org,
                owner=self.csm,
                google_event_id="evt-other",
                title="Weekly sync",
                starts_at=soon,
                ends_at=soon + timedelta(hours=1),
                organizer_email=self.csm.email,
            )
        self.assertEqual(callbacks, [])
        self.assertFalse(AgentBundle.objects.exists())

    def test_a_sales_review_and_a_portfolio_review_each_get_their_own_step(self):
        self.meeting()
        self.meeting("Sales review", owner=self.sam, organizer_email=self.sam.email)
        self.assertEqual(self.check()["made"], 2)
        self.assertEqual(
            dict(AgentAction.objects.values_list("kind", "bundle__routed_user")),
            {"report.portfolio": self.csm.pk, "report.sales": self.sam.pk},
        )

    def test_the_tick_still_catches_a_meeting_the_save_missed(self):
        from io import StringIO

        from django.core.management import call_command

        self.meeting()
        out = StringIO()
        with patch("django.utils.timezone.now", return_value=self.now):
            call_command("deliver_pending", stdout=out)
        self.assertIn("Meeting preps: 1 bundle(s) made", out.getvalue())


class BriefTests(PortfolioFixture):
    def test_the_brief_reads_the_organisers_book_with_source_backed_reasons(self):
        self.history()
        report = portfolio_review.compute(self.csm, self.org)
        names = {row["record"]["name"] for row in report["health"]}
        self.assertIn("Dough Co", names)
        self.assertNotIn("Soup Co", names)
        dough = next(row for row in report["health"] if row["record"]["name"] == "Dough Co")
        # The window's first snapshot (6.0), not the 45-day-old one.
        self.assertEqual(
            (dough["from"], dough["to"], dough["change"], dough["direction"]),
            ("6.0", "2.0", "-4.0", "down"),
        )
        sources = [reason["source"] for reason in dough["reasons"]]
        self.assertEqual(sources[0]["label"], "TKT-7001")
        self.assertIn(
            {"type": "opportunity", "id": sources[1]["id"], "label": "Pipelines"}, sources
        )
        pizza = next(row for row in report["health"] if row["record"]["name"] == "Pizza Hut")
        self.assertEqual(pizza["direction"], "up")
        self.assertTrue(pizza["reasons"][0]["text"].startswith("Won Pizza Hut renewal"))

        renewals = {row["record"]["name"]: row for row in report["renewals"]}
        self.assertEqual(renewals["Dough Co"]["days"], 30)
        self.assertEqual(renewals["Dough Co"]["arr"], "100000.00")
        self.assertEqual(renewals["Dough Co"]["category"], "poor")

        self.assertEqual(
            [(row["name"], row["type"]) for row in report["won"]],
            [("Pizza Hut renewal", "renewal")],
        )
        self.assertEqual(
            [(row["name"], row["type"]) for row in report["lost"]],
            [("Dough analytics add-on", "expansion")],
        )
        attention = {row["record"]["name"]: row for row in report["attention"]}
        self.assertIn("Dough Co", attention)
        self.assertIn("renewal", attention["Dough Co"]["kinds"])
        self.assertNotIn("Soup Co", attention)

        totals = report["totals"]
        self.assertEqual(
            (totals["won_count"], totals["won_amount"], totals["lost_count"]), (1, "2500.00", 1)
        )
        self.assertGreaterEqual(totals["declined"], 1)
        self.assertIn("Dough Co", report["summary"])
        self.assertNotIn("7777", str(report))

    def test_an_admin_with_view_all_reads_the_whole_book(self):
        self.history()
        report = portfolio_review.compute(self.admin, self.org)
        names = {row["record"]["name"] for row in report["health"]}
        self.assertTrue({"Dough Co", "Soup Co"} <= names)

    def test_an_empty_book_is_a_brief_of_zeros_not_an_error(self):
        report = portfolio_review.compute(self.stranger, self.other_org)
        self.assertEqual(report["health"], [])
        self.assertEqual(report["totals"]["won_count"], 0)


class GuidedRunTests(PortfolioFixture):
    def test_a_control_character_in_a_synced_text_never_breaks_the_download(self):
        """Ticket titles and AI pulse reasons come from outside: a character XML
        refuses is dropped, never a 500."""
        self.history()
        bundle = self.bundle()
        step = bundle.steps.get()
        client = self.client_for(self.csm)
        with patch(MODEL):
            client.post(STEP_RUN.format(bundle.pk, step.pk), {}, format="json")
        step.refresh_from_db()
        result = step.result
        result["report"]["summary"] = "A bell\x07 and a form feed\x0c in a synced title."
        type(step).objects.filter(pk=step.pk).update(result=result)
        got = client.get(DECK.format(bundle.pk, step.pk))
        self.assertEqual(got.status_code, 200)
        deck = Presentation(io.BytesIO(got.content))
        text = "\n".join(
            shape.text_frame.text
            for slide in deck.slides
            for shape in slide.shapes
            if shape.has_text_frame
        )
        self.assertIn("A bell and a form feed in a synced title.", text)

    def test_yes_creates_the_brief_and_the_deck_downloads_as_pptx(self):
        self.history()
        bundle = self.bundle()
        step = bundle.steps.get()
        client = self.client_for(self.csm)
        before = client.get(BUNDLE.format(bundle.pk)).json()["steps"][0]["preview"]
        preview = before["portfolio_deck"]
        self.assertEqual(preview["meeting"]["title"], TITLE)
        self.assertIsNone(preview["report"])
        self.assertIsNone(preview["download_url"])
        self.assertEqual(client.get(DECK.format(bundle.pk, step.pk)).status_code, 404)

        with patch(MODEL) as model:
            ran = client.post(STEP_RUN.format(bundle.pk, step.pk), {}, format="json")
        model.assert_not_called()
        self.assertEqual(ran.status_code, 200, ran.content)
        body = ran.json()["bundle"]
        self.assertEqual(body["status"], "done")
        after = body["steps"][0]["preview"]["portfolio_deck"]
        self.assertEqual(after["report"]["title"], "Portfolio Health & Renewals Brief")
        self.assertEqual(after["download_url"], DECK.format(bundle.pk, step.pk))
        prepared = AuditEvent.objects.get(action="portfolio_deck.prepared")
        self.assertEqual(prepared.metadata["outcomes"], 2)
        self.assertNotIn("Dough", str(prepared.metadata))

        got = client.get(after["download_url"])
        self.assertEqual(got.status_code, 200)
        self.assertEqual(got["Content-Type"], PPTX)
        self.assertRegex(
            got["Content-Disposition"],
            r'^attachment; filename="portfolio-health-renewals-brief-\d{4}-\d{2}-\d{2}\.pptx"$',
        )
        self.assertEqual(got["Cache-Control"], "no-store")
        deck = Presentation(io.BytesIO(got.content))
        text = "\n".join(
            shape.text_frame.text
            for slide in deck.slides
            for shape in slide.shapes
            if shape.has_text_frame
        ) + "\n".join(
            cell.text
            for slide in deck.slides
            for shape in slide.shapes
            if shape.has_table
            for row in shape.table.rows
            for cell in row.cells
        )
        for heading in (
            "Portfolio Health & Renewals Brief",
            "Customer health changes",
            "Renewals due in the next 90 days",
            "Renewal and expansion outcomes",
            "Accounts that need attention",
            "Sources and method",
        ):
            self.assertIn(heading, text)
        self.assertIn("TKT-7001", text)
        self.assertIn("Pizza Hut renewal", text)
        downloaded = AuditEvent.objects.get(action="deck.downloaded")
        self.assertEqual(downloaded.metadata["agent_step"], step.pk)

    def test_nobody_but_the_organiser_downloads_it_even_view_all(self):
        bundle = self.bundle()
        step = bundle.steps.get()
        self.client_for(self.csm).post(STEP_RUN.format(bundle.pk, step.pk), {}, format="json")
        url = DECK.format(bundle.pk, step.pk)
        self.assertEqual(self.client_for(self.csm).get(url).status_code, 200)
        for reader in (self.admin, self.mona, self.stranger):
            self.assertEqual(self.client_for(reader).get(url).status_code, 404, reader.email)

    def test_undo_discards_the_brief(self):
        bundle = self.bundle()
        step = bundle.steps.get()
        client = self.client_for(self.csm)
        client.post(STEP_RUN.format(bundle.pk, step.pk), {}, format="json")
        self.assertEqual(client.post(UNDO.format(step.pk)).status_code, 200)
        self.assertEqual(client.get(DECK.format(bundle.pk, step.pk)).status_code, 404)

    def test_no_stops_it_and_nothing_is_made(self):
        bundle = self.bundle()
        stopped = self.client_for(self.csm).post(f"/api/v1/agents/bundles/{bundle.pk}/stop/")
        self.assertEqual(stopped.status_code, 200)
        step = bundle.steps.get()
        self.assertNotEqual(step.status, AgentAction.Status.APPLIED)
        self.assertEqual(
            self.client_for(self.csm).get(DECK.format(bundle.pk, step.pk)).status_code, 404
        )


class CalendarPrepTests(PortfolioFixture):
    def test_my_meetings_carry_the_deck_step_for_their_organiser(self):
        bundle = self.bundle()
        self.meeting("Weekly sync")
        start = (self.now - timedelta(days=1)).isoformat()
        end = (self.now + timedelta(days=3)).isoformat()
        got = self.client_for(self.csm).get(MEETINGS, {"from": start, "to": end})
        self.assertEqual(got.status_code, 200)
        rows = {row["title"]: row for row in got.json()["meetings"]}
        self.assertEqual(
            rows[TITLE]["prep"],
            {"bundle_id": bundle.pk, "kind": "report.portfolio", "status": "proposed"},
        )
        self.assertIsNone(rows["Weekly sync"]["prep"])
