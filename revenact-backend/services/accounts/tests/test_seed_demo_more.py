"""seed_demo_more (demo video, 2026-10-19): Alfred's segments, a scenario, a
survey send and campaigns, owned by Jesh and shared with the workspace; a dry
run unless --apply, idempotent, Alfred only, and nothing is emailed or run.
Each page's own list endpoint shows what was seeded."""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from services.accounts.models import Organisation, User
from services.campaigns.models import Campaign, CampaignDelivery
from services.customers.models import Contact, Customer, Task
from services.scenarios.models import Scenario, ScenarioRun
from services.segments.models import Segment
from services.surveys.models import SurveyInvite, SurveySend


def seed(*args):
    out = StringIO()
    call_command("seed_demo_more", *args, stdout=out, stderr=StringIO())
    return out.getvalue()


class SeedDemoMoreTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organisation.objects.create(name="Alfred")
        cls.jesh = User.objects.create_user(
            email="jeshsanghvi@tryalfred.onmicrosoft.com",
            password="not-a-real-password-x1",
            name="Jesh",
            organisation=cls.org,
        )
        cls.tushar = User.objects.create_user(
            email="tusharaggarwal@tryalfred.onmicrosoft.com",
            password="not-a-real-password-x1",
            name="Tushar",
            organisation=cls.org,
        )
        today = timezone.localdate()
        rows = [
            ("Twilio", "5.2", 40),
            ("Uber", "6.8", 70),
            ("Stripe", "8.9", 200),
            ("Shopify", "4.1", 300),
        ]
        cls.customers = {}
        for name, score, days in rows:
            customer = Customer.objects.create(
                organisation=cls.org,
                name=name,
                owner=cls.jesh,
                health_score=Decimal(score),
                renewal_date=today + timedelta(days=days),
            )
            cls.customers[name] = customer
            for role in ("champion", "economic_buyer"):
                Contact.objects.create(
                    customer=customer,
                    name=f"{name} {role}",
                    email=f"{role}@{name.lower()}.example",
                    role=role,
                )

    def test_a_dry_run_writes_nothing(self):
        out = seed()
        self.assertIn("would write", out)
        self.assertIn("Dry run", out)
        self.assertFalse(Segment.objects.exists())
        self.assertFalse(Scenario.objects.exists())

    def test_apply_seeds_every_page_once_and_sends_or_runs_nothing(self):
        seed("--apply")
        seed("--apply")
        segments = Segment.objects.filter(organisation=self.org)
        self.assertEqual(segments.count(), 4)
        renewals = segments.get(name="Renewals in the next 90 days")
        self.assertEqual(renewals.member_count, 2)  # Twilio and Uber
        self.assertEqual(segments.get(name="Health average or poor").member_count, 3)
        self.assertEqual(Scenario.objects.filter(organisation=self.org).count(), 1)
        scenario = Scenario.objects.get()
        self.assertEqual([n["type"] for n in scenario.nodes][0], "entry")
        self.assertEqual(ScenarioRun.objects.filter(scenario=scenario).count(), 3)
        survey = SurveySend.objects.get(organisation=self.org)
        self.assertEqual(survey.status, "sent")
        self.assertEqual(survey.invites.count(), 3)  # the champions at the 3 at-risk customers
        self.assertTrue(survey.invites.filter(status=SurveyInvite.Status.ANSWERED).exists())
        self.assertEqual(
            set(Campaign.objects.filter(organisation=self.org).values_list("status", flat=True)),
            {"draft", "active"},
        )
        self.assertEqual(CampaignDelivery.objects.count(), 4)  # the contacts at Twilio and Uber
        # The state, not the side effect.
        self.assertEqual(mail.outbox, [])
        self.assertFalse(Task.objects.exists())

    def test_each_page_lists_what_was_seeded_for_a_teammate(self):
        seed("--apply")
        client = APIClient()
        client.force_authenticate(self.tushar)
        for url, key in (
            ("/api/v1/segments/", None),
            ("/api/v1/scenarios/", None),
            ("/api/v1/surveys/sends/", None),
            ("/api/v1/campaigns/?tab=shared", None),
        ):
            response = client.get(url)
            self.assertEqual(response.status_code, 200, (url, response.content[:200]))
            body = response.json()
            rows = (
                body
                if isinstance(body, list)
                else body.get("results") or body.get(key or "items") or []
            )
            self.assertTrue(rows, (url, body))

    def test_each_branch_names_the_condition_s_own_handle(self):
        """Without sourceHandle React Flow picks one, and the canvas draws Yes
        and No on the wrong sides of the Condition node."""
        seed("--apply")
        scenario = Scenario.objects.get()
        branches = {e["label"]: e.get("sourceHandle") for e in scenario.edges if e.get("label")}
        self.assertEqual(branches, {"Yes": "yes", "No": "no"})

    def test_the_yes_branch_is_laid_out_under_the_yes_handle(self):
        """The Condition node draws No on the left and Yes on the right, so the
        Yes branch has to sit right of the No branch or the edges cross."""
        seed("--apply")
        scenario = Scenario.objects.get()
        x = {n["id"]: n["position"]["x"] for n in scenario.nodes}
        target = {e["label"]: e["target"] for e in scenario.edges if e.get("label")}
        self.assertGreater(x[target["Yes"]], x[target["No"]])

    def test_active_but_still_fires_nothing_by_itself(self):
        """The chip reads Active; the entry is Run Now, and signals.py only runs
        scenarios whose entry carries an eventTrigger, so a new at-risk customer
        starts nothing."""
        seed("--apply")
        scenario = Scenario.objects.get()
        self.assertTrue(scenario.is_active)
        entry = next(n for n in scenario.nodes if n["type"] == "entry")
        self.assertIsNone(entry["data"].get("eventTrigger"))
        before = ScenarioRun.objects.count()
        with self.captureOnCommitCallbacks(execute=True):
            Customer.objects.create(
                organisation=self.org,
                name="Figma",
                owner=self.jesh,
                health_score=Decimal("3.0"),
                renewal_date=timezone.localdate() + timedelta(days=30),
            )
        self.assertEqual(ScenarioRun.objects.count(), before)
        self.assertFalse(Task.objects.exists())
        self.assertEqual(mail.outbox, [])

    def test_only_alfred(self):
        Organisation.objects.filter(pk=self.org.pk).update(name="Acme")
        with self.assertRaises(CommandError):
            seed("--apply")
