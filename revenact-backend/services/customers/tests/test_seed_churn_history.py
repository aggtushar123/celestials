"""The former-customer seed gives the churn model enough history to train.

The label is recomputed here exactly as `services/warehouse/sql.py` defines
it, so a change to either side that leaves the demo below the training
threshold fails here, not silently in the nightly job."""

from datetime import timedelta
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from services.accounts.models import Organisation, User
from services.customers.management.commands.seed_demo_churn_history import FORMER_CUSTOMERS
from services.customers.models import Activity, Customer, HealthSnapshot, Ticket
from services.warehouse import sql


class SeedChurnHistoryTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme Inc")
        User.objects.create_user(
            email="alice@acme.io", password="x", name="Alice", organisation=self.org
        )

    def seed(self):
        call_command("seed_demo_churn_history", org_email="alice@acme.io", stdout=StringIO())

    def test_former_customers_churned_in_the_past_with_history_before_it(self):
        self.seed()
        today = timezone.localdate()
        former = Customer.objects.filter(organisation=self.org, churn_date__isnull=False)
        self.assertEqual(former.count(), len(FORMER_CUSTOMERS))
        for customer in former:
            self.assertEqual(customer.lifecycle_stage, Customer.LifecycleStage.CHURN)
            self.assertLess(customer.churn_date, today)
            snapshots = list(customer.health_snapshots.order_by("captured_on"))
            self.assertEqual(len(snapshots), 12)
            self.assertTrue(all(s.captured_on < customer.churn_date for s in snapshots))
            self.assertLess(snapshots[-1].health_score, snapshots[0].health_score)
            recent = customer.churn_date - timedelta(days=sql.HORIZON_DAYS)
            self.assertGreaterEqual(
                Ticket.objects.filter(customer=customer, opened_at__gt=recent).count(), 3
            )
            self.assertFalse(
                Activity.objects.filter(
                    customer=customer, occurred_at__gt=recent + timedelta(days=31)
                ).exists()
            )

    def test_gives_the_model_enough_labelled_churned_months(self):
        self.seed()
        today = timezone.localdate()
        horizon = timedelta(days=sql.HORIZON_DAYS)
        churned_rows = 0
        for snap in HealthSnapshot.objects.filter(customer__organisation=self.org).select_related(
            "customer"
        ):
            churn = snap.customer.churn_date
            active_then = churn is None or churn > snap.captured_on
            churned = churn is not None and snap.captured_on < churn <= snap.captured_on + horizon
            labelled = snap.captured_on + horizon <= today or (churned and churn <= today)
            churned_rows += active_then and labelled and churned
        self.assertGreaterEqual(churned_rows, sql.MIN_CHURNED_ROWS)

    def test_running_twice_changes_nothing(self):
        def counts():
            models = (Customer, HealthSnapshot, Ticket, Activity)
            return [model.objects.count() for model in models]

        self.seed()
        before = counts()
        self.seed()
        self.assertEqual(before, counts())
