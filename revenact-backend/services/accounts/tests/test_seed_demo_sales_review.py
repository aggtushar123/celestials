"""seed_demo_sales_review (sales review report spec §6): Alfred only, a dry
run unless --apply, idempotent, and the proposal made at once."""

from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from services.accounts.models import Organisation, User
from services.agents.models import AgentBundle
from services.calendar.models import Meeting
from services.customers.models import Customer, Opportunity

EMAIL = "mohdfaiz@tryalfred.onmicrosoft.com"


def seed(*args):
    out, err = StringIO(), StringIO()
    call_command("seed_demo_sales_review", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


class SeedDemoSalesReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organisation.objects.create(name="Alfred")
        from services.knowledge.models import FunctionOwner

        # Alfred's fixed cast: Jesh (the CSM) owns the customers, Faiz is their sales owner.
        cls.faiz = User.objects.create_user(
            email=EMAIL,
            password="not-a-real-password-x1",
            name="Faiz",
            organisation=cls.org,
            role=User.Role.CSM,
            function=User.Function.SALES,
        )
        cls.jesh = User.objects.create_user(
            email="jeshsanghvi@tryalfred.onmicrosoft.com",
            password="not-a-real-password-x1",
            name="Jesh",
            organisation=cls.org,
            role=User.Role.CSM,
            function=User.Function.CS,
        )
        for name in ("Twilio", "Stripe", "Notion"):
            customer = Customer.objects.create(
                organisation=cls.org, name=name, owner=cls.jesh, health_score=Decimal("7.0")
            )
            FunctionOwner.objects.create(customer=customer, function="sales", user=cls.faiz)

    def test_faiz_sees_every_seeded_deal_and_the_meeting_needs_no_google(self):
        from services.calendar.models import Meeting
        from services.pipelines_portfolio.book import scope
        from services.pipelines_portfolio.kinds import OPPORTUNITIES

        seed("--apply")
        self.assertEqual(scope(self.faiz, OPPORTUNITIES).count(), 12)
        meeting = Meeting.objects.get()
        self.assertEqual((meeting.owner_id, meeting.connection_id), (self.faiz.pk, None))

    def test_a_dry_run_writes_nothing(self):
        out, err = seed()
        self.assertIn("would write deals: 12 new, 0 updated", out)
        self.assertIn("would write meeting: 1 new", out)
        self.assertIn("would write deals", err)
        self.assertIn("Dry run", out)
        self.assertFalse(Opportunity.objects.exists())
        self.assertFalse(Meeting.objects.exists())

    def test_apply_seeds_the_demo_once_and_makes_the_proposal(self):
        out, _err = seed("--apply")
        self.assertIn("wrote report bundles: 1 made", out)
        self.assertEqual(Opportunity.objects.count(), 12)
        meeting = Meeting.objects.get()
        self.assertEqual(meeting.title, "Sales review")
        self.assertTrue(meeting.google_event_id.startswith("revenact-demo-sales-review-"))
        bundle = AgentBundle.objects.get(source=AgentBundle.Source.MEETING)
        self.assertEqual(bundle.routed_user_id, self.faiz.pk)
        out, _err = seed("--apply")
        self.assertIn("wrote deals: 0 new, 12 updated", out)
        self.assertIn("0 made, 1 already there", out)
        self.assertEqual((Opportunity.objects.count(), Meeting.objects.count()), (12, 1))
        self.assertEqual(AgentBundle.objects.filter(source="meeting").count(), 1)

    def test_another_workspace_is_refused(self):
        Organisation.objects.filter(pk=self.org.pk).update(name="Acme")
        with self.assertRaisesMessage(CommandError, "only in Alfred"):
            seed("--apply")
        self.assertFalse(Opportunity.objects.exists())
