"""Integration tier: the filed content of organizations that left
(services/customers/retention.py; spec LH-10). Counted every night, deleted
only when a person asks, and only content: the organization, its health
history and its old rollups stay."""

from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from core.models import AuditEvent
from services.accounts.models import Organisation
from services.customers import retention
from services.customers.models import Customer, Email, HealthSnapshot, Note, Ticket
from services.health.models import DailyRollup


class RetentionTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.org = Organisation.objects.create(name="Acme")
        self.long_gone = self.customer("Long Gone", churned_days_ago=800)
        self.just_gone = self.customer("Just Gone", churned_days_ago=700)
        self.here = self.customer("Still Here")
        for customer in (self.long_gone, self.just_gone, self.here):
            self.content(customer)

    def customer(self, name, churned_days_ago=None):
        churned = self.today - timedelta(days=churned_days_ago) if churned_days_ago else None
        return Customer.objects.create(organisation=self.org, name=name, churn_date=churned)

    def content(self, customer):
        Email.objects.create(
            customer=customer, subject="Hi", sender_name="Sam", recipient_name="Al", body="Words.",
            sent_at=timezone.now() - timedelta(days=900),
        )  # fmt: skip
        Ticket.objects.create(
            customer=customer, title="Broken", opened_at=self.today - timedelta(days=900)
        )
        Note.objects.create(customer=customer, body="A note.", logged_at=self.today)

    def test_only_content_past_the_period_after_churn_is_eligible(self):
        self.assertEqual(retention.counts(), {"email": 1, "ticket": 1, "note": 1})
        # At twelve months, the one that churned 700 days ago is past it too.
        self.assertEqual(retention.counts(months=12), {"email": 2, "ticket": 2, "note": 2})

    def test_the_command_reports_and_deletes_nothing_by_default(self):
        out = StringIO()
        call_command("prune_churned_content", stdout=out)
        self.assertIn("1 email(s), 1 ticket(s), 1 note(s)", out.getvalue())
        self.assertIn("Nothing deleted", out.getvalue())
        self.assertEqual(Email.objects.count(), 3)
        self.assertFalse(AuditEvent.objects.filter(action="retention.content_pruned").exists())

    def test_apply_deletes_the_content_and_keeps_the_record_and_its_history(self):
        HealthSnapshot.objects.create(
            customer=self.long_gone, captured_on=self.today - timedelta(days=850), health_score=3
        )
        DailyRollup.objects.create(
            customer=self.long_gone, day=self.today - timedelta(days=900), source="manual",
            kind="email", count=1,
        )  # fmt: skip
        out = StringIO()
        call_command("prune_churned_content", "--apply", stdout=out)
        self.assertIn("deleted 1 email(s), 1 ticket(s), 1 note(s)", out.getvalue())
        self.assertFalse(Email.objects.filter(customer=self.long_gone).exists())
        self.assertEqual(
            (Email.objects.count(), Ticket.objects.count(), Note.objects.count()), (2, 2, 2)
        )
        self.assertTrue(Customer.objects.filter(pk=self.long_gone.pk).exists())
        self.assertTrue(HealthSnapshot.objects.filter(customer=self.long_gone).exists())
        self.assertEqual(DailyRollup.objects.filter(customer=self.long_gone).count(), 1)
        event = AuditEvent.objects.get(action="retention.content_pruned")
        self.assertEqual(event.metadata, {"months": 24, "email": 1, "ticket": 1, "note": 1})

    def test_the_period_is_bounded(self):
        err = StringIO()
        call_command("prune_churned_content", "--apply", "--months", "1", stderr=err)
        self.assertIn("--months must be from 12 to 24", err.getvalue())
        self.assertEqual(Email.objects.count(), 3)

    def test_the_nightly_job_only_counts(self):
        out = StringIO()
        call_command("run_health_maintenance", stdout=out)
        self.assertIn(
            "retention: 1 email(s), 1 ticket(s), 1 note(s) past 24 months", out.getvalue()
        )
        self.assertEqual(Email.objects.count(), 3)
