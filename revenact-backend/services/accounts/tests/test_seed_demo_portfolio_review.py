"""seed_demo_portfolio_review (portfolio review deck spec §6): Alfred only, a
dry run unless --apply, idempotent, dated from --date, and the deck proposed
the moment the meeting is written."""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from services.accounts.models import Organisation, User
from services.agents.models import AgentBundle
from services.calendar.models import Meeting
from services.customers.models import Customer, HealthSnapshot, Opportunity, Ticket
from services.work.clock import today_for, zone_for

JESH = "jeshsanghvi@tryalfred.onmicrosoft.com"
NAMES = ("Uber", "Salesforce", "Spotify", "Kraft Heinz", "Twilio", "Stripe")


def seed(*args):
    out, err = StringIO(), StringIO()
    call_command("seed_demo_portfolio_review", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


class SeedDemoPortfolioReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organisation.objects.create(name="Alfred", currency="USD")
        # Alfred's fixed cast: Jesh, the CSM, owns every customer.
        cls.jesh = User.objects.create_user(
            email=JESH,
            password="not-a-real-password-x1",
            name="Jesh",
            organisation=cls.org,
            role=User.Role.CSM,
            function=User.Function.CS,
        )
        for name in NAMES:
            Customer.objects.create(
                organisation=cls.org,
                name=name,
                owner=cls.jesh,
                health_score=Decimal("5.0"),
                arr_billed_at_account=Decimal(50_000),
            )

    def test_a_dry_run_writes_nothing(self):
        out, err = seed()
        self.assertIn("would write health history: 5 earlier snapshot(s)", out)
        self.assertIn("would write meeting: 1 new (Monthly Customer Portfolio Review", out)
        self.assertIn("skipped (no such customer): Hyatt Hotels Corporation", out)
        self.assertIn("Dry run", out)
        self.assertFalse(Meeting.objects.exists())
        self.assertFalse(HealthSnapshot.objects.exists())
        self.assertFalse(Opportunity.objects.exists())

    def test_apply_seeds_tomorrow_at_ten_once_and_proposes_the_deck_without_google(self):
        out, _err = seed("--apply")
        self.assertIn("wrote deck proposal: on Jesh's Work (Mine), told at once", out)
        meeting = Meeting.objects.get()
        zone = zone_for(self.org)
        tomorrow = today_for(self.org) + timedelta(days=1)
        local = meeting.starts_at.astimezone(zone)
        self.assertEqual((local.date(), local.hour, local.minute), (tomorrow, 10, 0))
        self.assertIsNone(meeting.connection)
        self.assertEqual(meeting.google_event_id, f"revenact-demo-portfolio-review-{tomorrow}")
        self.assertEqual(len(meeting.attendees), 1)
        bundle = AgentBundle.objects.get(source=AgentBundle.Source.MEETING)
        self.assertEqual((bundle.routed_user_id, bundle.agent), (self.jesh.pk, "cs"))
        self.assertEqual(bundle.steps.get().kind, "report.portfolio")
        counts = (
            HealthSnapshot.objects.count(),
            Ticket.objects.count(),
            Opportunity.objects.count(),
        )
        self.assertEqual(counts, (5, 2, 6))
        renewal = Customer.objects.get(name="Salesforce").renewal_date
        self.assertEqual(renewal, today_for(self.org) + timedelta(days=19))

        out, _err = seed("--apply")
        self.assertIn("wrote renewal and expansion deals: 0 new, 6 updated", out)
        self.assertIn("wrote meeting: 1 updated", out)
        again = (
            HealthSnapshot.objects.count(),
            Ticket.objects.count(),
            Opportunity.objects.count(),
            Meeting.objects.count(),
            AgentBundle.objects.filter(source="meeting").count(),
        )
        self.assertEqual(again, (5, 2, 6, 1, 1))

    def test_date_moves_the_meeting_and_the_story(self):
        day = today_for(self.org) + timedelta(days=5)
        out, _err = seed("--apply", "--date", day.isoformat(), "--time", "09:30")
        meeting = Meeting.objects.get()
        local = meeting.starts_at.astimezone(zone_for(self.org))
        self.assertEqual((local.date(), local.hour, local.minute), (day, 9, 30))
        self.assertIn(f"deck proposal: appears on {day - timedelta(days=1)}", out)
        self.assertFalse(AgentBundle.objects.exists())
        renewal = Customer.objects.get(name="Salesforce").renewal_date
        self.assertEqual(renewal, day - timedelta(days=1) + timedelta(days=19))

    def test_a_bad_date_or_another_workspace_is_refused(self):
        past = today_for(self.org) - timedelta(days=1)
        with self.assertRaisesMessage(CommandError, "in the past"):
            seed("--apply", "--date", past.isoformat())
        with self.assertRaisesMessage(CommandError, "YYYY-MM-DD"):
            seed("--date", "tomorrow")
        Organisation.objects.filter(pk=self.org.pk).update(name="Acme")
        with self.assertRaisesMessage(CommandError, "only in Alfred"):
            seed("--apply")
        self.assertFalse(Meeting.objects.exists())

    def test_the_brief_jesh_gets_holds_the_seeded_story(self):
        """Every outcome, renewal and health move the seed writes is in the
        organiser's own brief (his book is every Alfred customer)."""
        from services.agents import portfolio_review

        seed("--apply")
        totals = portfolio_review.compute(self.jesh, self.org)["totals"]
        # Hyatt is not in this test's book: its won renewal is skipped.
        self.assertEqual(
            (totals["won_count"], totals["lost_count"], totals["renewals_count"]), (2, 2, 5)
        )
        self.assertGreaterEqual(totals["declined"] + totals["improved"], 1)
