"""Integration tier: live health against the real database.

* filing any interaction (email, ticket, call, activity, Slack thread) writes
  one signal and marks its record dirty, an Account's Organizations too;
* a save that touches nothing health reads writes nothing;
* classification's save brings the sentiment in; a delete takes the signal out;
* bookkeeping never fails a filing;
* the `health` pass re-scores the dirty records, writes today's reading, and
  clears only the marks it read;
* the nightly job writes today's reading for every record;
* the `health` tick runs the pass.
"""

from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core import ticks
from services.accounts.models import Organisation, User
from services.customers.classification import apply_classification
from services.customers.models import (
    Account,
    Activity,
    Call,
    Customer,
    Email,
    SlackConversation,
    Ticket,
)
from services.health import live
from services.health.models import DailyHealth, DirtyRecord, Signal


class LiveFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        cls.admin = User.objects.create_user(
            email="alice@acme.io",
            password="supersecret1",
            name="Alice Admin",
            organisation=cls.org,
            role=User.Role.ADMIN,
        )
        cls.pizza = Customer.objects.create(
            organisation=cls.org, name="Pizza Hut", owner=cls.admin, health_score=Decimal("5.0")
        )
        cls.kfc = Customer.objects.create(
            organisation=cls.org, name="KFC", owner=cls.admin, health_score=Decimal("5.0")
        )
        cls.account = Account.objects.create(name="Pizza Hut EMEA", owner=cls.admin)
        cls.account.customers.add(cls.pizza, cls.kfc)

    def setUp(self):
        self.now = timezone.now()
        self.today = timezone.localdate()

    def committed(self):
        """Run what the filing's commit would: the signal batch (live.flush)."""
        return self.captureOnCommitCallbacks(execute=True)

    def email(self, **extra):
        defaults = {
            "customer": self.pizza,
            "subject": "Renewal",
            "sender_name": "Sam",
            "recipient_name": "Alice",
            "body": "Let's talk.",
            "sent_at": self.now,
        }
        with self.committed():
            return Email.objects.create(**{**defaults, **extra})

    def ticket(self, **extra):
        defaults = {
            "customer": self.pizza,
            "ticket_number": "TKT-1",
            "title": "Export broken",
            "assignee_name": "Eve",
            "priority": "high",
            "opened_at": self.today,
        }
        with self.committed():
            return Ticket.objects.create(**{**defaults, **extra})

    def dirty(self):
        return {
            ("customer", m.customer_id) if m.customer_id else ("account", m.account_id)
            for m in DirtyRecord.objects.all()
        }


class SignalWritingTests(LiveFixture):
    def test_an_email_on_an_organization_is_one_signal_and_one_dirty_mark(self):
        email = self.email()
        signal = Signal.objects.get()
        self.assertEqual(
            (signal.record_model, signal.record_id, signal.kind, signal.source),
            ("email", email.pk, "email", "manual"),
        )
        self.assertEqual((signal.organisation_id, signal.customer_id), (self.org.pk, self.pizza.pk))
        self.assertEqual(self.dirty(), {("customer", self.pizza.pk)})

    def test_every_interaction_model_writes_a_signal(self):
        self.email()
        self.ticket()
        with self.committed():
            Call.objects.create(
                customer=self.pizza, title="QBR", host_name="Al", occurred_at=self.now
            )
            Activity.objects.create(customer=self.pizza, type="other", occurred_at=self.today)
            SlackConversation.objects.create(
                customer=self.pizza,
                channel="C1",
                thread_ts="1.0",
                title="Help",
                last_message_at=self.now,
                matched_by="channel",
            )
        self.assertEqual(
            sorted(Signal.objects.values_list("kind", flat=True)),
            ["activity", "call", "email", "message", "ticket"],
        )

    def test_a_ticket_on_an_account_marks_it_and_every_organization_it_belongs_to(self):
        self.ticket(customer=None, account=self.account)
        self.assertEqual(
            self.dirty(),
            {("account", self.account.pk), ("customer", self.pizza.pk), ("customer", self.kfc.pk)},
        )
        self.assertEqual(Signal.objects.get().organisation_id, self.org.pk)

    def test_saving_again_rewrites_the_same_signal(self):
        ticket = self.ticket()
        ticket.priority = "critical"
        with self.committed():
            ticket.save()
        signal = Signal.objects.get()
        self.assertEqual((signal.severity, signal.risk_flags), ("critical", [live.P1_TICKET]))

    def test_a_save_of_fields_health_does_not_read_writes_nothing(self):
        email = self.email()
        Signal.objects.all().delete()
        DirtyRecord.objects.all().delete()
        email.is_starred = True
        with self.committed() as callbacks:
            email.save(update_fields=["is_starred"])
        self.assertEqual(callbacks, [])
        self.assertFalse(Signal.objects.exists())
        self.assertFalse(DirtyRecord.objects.exists())

    def test_classification_brings_the_sentiment_in(self):
        email = self.email()
        with self.committed():
            apply_classification(email, {"ai_category": "", "sentiment": "negative"})
        signal = Signal.objects.get()
        self.assertEqual((signal.sentiment, signal.risk_flags), (-1, [live.NEGATIVE]))

    def test_a_delete_removes_the_signal_and_marks_the_record(self):
        email = self.email()
        DirtyRecord.objects.all().delete()
        with self.committed():
            email.delete()
        self.assertFalse(Signal.objects.exists())
        self.assertEqual(self.dirty(), {("customer", self.pizza.pk)})

    def test_a_delete_that_rolled_back_keeps_its_signal(self):
        email = self.email()

        class Abort(Exception):
            pass

        with self.assertRaises(Abort), transaction.atomic():
            Email.objects.get(pk=email.pk).delete()
            raise Abort
        # The rolled-back delete is still buffered; the next commit flushes it.
        self.ticket()
        self.assertEqual(
            set(Signal.objects.values_list("record_model", flat=True)), {"email", "ticket"}
        )

    def test_deleting_a_customer_with_interactions_marks_nothing_that_is_gone(self):
        self.email()
        self.ticket(customer=None, account=self.account)
        DirtyRecord.objects.all().delete()
        with self.committed():
            self.pizza.delete()
            self.account.delete()
        # Nothing points at a deleted row (the test's teardown checks every
        # foreign key); KFC lost its link with the account, and the nightly
        # job re-scores it.
        self.assertEqual(self.dirty(), set())
        self.assertFalse(Signal.objects.exists())

    def test_an_account_with_no_organization_files_but_has_no_signal(self):
        loose = Account.objects.create(name="Loose", owner=self.admin)
        ticket = self.ticket(customer=None, account=loose)
        self.assertTrue(Ticket.objects.filter(pk=ticket.pk).exists())
        self.assertFalse(Signal.objects.exists())

    def test_a_failure_in_the_bookkeeping_never_fails_the_filing(self):
        with (
            patch.object(live, "mark_dirty", side_effect=RuntimeError("boom")),
            self.assertLogs("services.health.live", "ERROR"),
        ):
            email = self.email()
        self.assertTrue(Email.objects.filter(pk=email.pk).exists())
        self.assertFalse(Signal.objects.exists())  # rolled back to its savepoint

    def test_many_records_in_one_transaction_cost_one_batch(self):
        def cost(n):
            for _ in range(n):
                Activity.objects.create(customer=self.pizza, type="other", occurred_at=self.today)
            with CaptureQueriesContext(connection) as queries:
                live.flush()  # what the commit runs
            return len(queries)

        self.assertEqual(cost(1), cost(5))
        self.assertEqual(Signal.objects.count(), 6)

    def test_a_record_gone_before_the_commit_is_skipped(self):
        with self.committed():
            activity = Activity.objects.create(
                customer=self.pizza, type="other", occurred_at=self.today
            )
            Activity.objects.filter(pk=activity.pk).delete()  # no signal: a queryset delete
        self.assertFalse(Signal.objects.exists())

    def test_marking_again_moves_the_mark_forward_without_a_second_row(self):
        live.mark_dirty(customer_ids=[self.pizza.pk])
        first = DirtyRecord.objects.get().marked_at
        live.mark_dirty(customer_ids=[self.pizza.pk, self.pizza.pk])
        self.assertEqual(DirtyRecord.objects.count(), 1)
        self.assertGreaterEqual(DirtyRecord.objects.get().marked_at, first)


class RefreshTests(LiveFixture):
    def test_the_pass_rescores_dirty_records_and_writes_todays_reading(self):
        Customer.objects.filter(pk=self.pizza.pk).update(health_score=Decimal("0.0"))
        with self.committed():
            Activity.objects.create(customer=self.pizza, type="other", occurred_at=self.today)

        result = live.refresh_dirty()

        self.pizza.refresh_from_db()
        self.assertNotEqual(self.pizza.health_score, Decimal("0.0"))
        self.assertEqual((result.organizations, result.changed, result.remaining), (1, 1, 0))
        reading = DailyHealth.objects.get(customer=self.pizza, day=self.today)
        self.assertEqual(reading.health_score, self.pizza.health_score)
        self.assertFalse(DailyHealth.objects.filter(customer=self.kfc).exists())
        self.assertFalse(DirtyRecord.objects.exists())

    def test_a_second_pass_the_same_day_updates_todays_row(self):
        self.email()
        live.refresh_dirty()
        Customer.objects.filter(pk=self.pizza.pk).update(health_score_override=Decimal("2.0"))
        Customer.objects.filter(pk=self.pizza.pk).update(health_score=Decimal("2.0"))
        self.email(subject="Again")
        live.refresh_dirty()
        reading = DailyHealth.objects.get(customer=self.pizza)
        self.assertEqual(reading.health_score, Decimal("2.0"))

    def test_an_override_is_kept(self):
        Customer.objects.filter(pk=self.pizza.pk).update(
            health_score=Decimal("3.0"), health_score_override=Decimal("3.0")
        )
        self.email()
        live.refresh_dirty()
        self.pizza.refresh_from_db()
        self.assertEqual(self.pizza.health_score, Decimal("3.0"))

    def test_a_record_marked_again_during_the_pass_stays_dirty(self):
        self.email()
        later = timezone.now() + timedelta(minutes=5)

        real = live.rescore

        def mark_during(*args, **kwargs):
            DirtyRecord.objects.filter(customer=self.pizza).update(marked_at=later)
            return real(*args, **kwargs)

        with patch.object(live, "rescore", side_effect=mark_during):
            result = live.refresh_dirty()
        self.assertEqual(result.remaining, 1)
        self.assertEqual(DirtyRecord.objects.get().marked_at, later)

    def test_the_pass_raises_a_drop_for_what_it_rescored(self):
        """Delivery 2: a critical ticket is a To-Do item within the pass."""
        from services.work.models import Recommendation

        self.ticket(priority="critical")
        result = live.refresh_dirty()
        rec = Recommendation.objects.get()
        self.assertEqual((rec.kind, rec.customer), ("health_drop", self.pizza))
        self.assertEqual(rec.why["facts"], ["A critical ticket is open"])
        self.assertEqual(result.alerts, 1)
        self.assertIn("1 alert(s)", result.summary())

        # A second critical ticket adds nothing: one open item per record.
        self.ticket(ticket_number="TKT-2", priority="critical")
        self.assertEqual(live.refresh_dirty().alerts, 0)
        self.assertEqual(Recommendation.objects.count(), 1)

    def test_alerts_failing_never_fail_the_pass(self):
        self.ticket(priority="critical")
        with (
            patch("services.work.recommend.refresh", side_effect=RuntimeError("Pizza Hut")),
            self.assertLogs("services.health.live", "WARNING") as logs,
        ):
            result = live.refresh_dirty()
        self.assertEqual((result.alerts, result.remaining), (0, 0))
        self.assertTrue(DailyHealth.objects.filter(customer=self.pizza).exists())
        self.assertNotIn("Pizza Hut", "".join(logs.output))  # the class name only

    def test_the_pass_takes_at_most_its_limit(self):
        live.mark_dirty(customer_ids=[self.pizza.pk, self.kfc.pk])
        result = live.refresh_dirty(limit=1)
        self.assertEqual((result.organizations, result.remaining), (1, 1))

    def test_accounts_are_recorded_with_their_stored_score(self):
        Account.objects.filter(pk=self.account.pk).update(health_score=Decimal("6.5"))
        live.mark_dirty(account_ids=[self.account.pk])
        live.refresh_dirty()
        self.assertEqual(DailyHealth.objects.get(account=self.account).health_score, Decimal("6.5"))

    def test_the_health_tick_runs_the_pass(self):
        self.email()
        ran, summary, _ = ticks.run("health")
        self.assertTrue(ran)
        self.assertIn("re-scored 1 organization(s)", summary)
        self.assertFalse(DirtyRecord.objects.exists())


class NightlyTests(LiveFixture):
    def test_the_nightly_job_records_today_for_every_record(self):
        out = StringIO()
        call_command("run_health_maintenance", "--org-email", self.admin.email, stdout=out)
        self.assertIn("recorded 3 daily health reading(s)", out.getvalue())
        self.assertEqual(
            set(DailyHealth.objects.values_list("customer_id", "account_id", "day")),
            {
                (self.pizza.pk, None, self.today),
                (self.kfc.pk, None, self.today),
                (None, self.account.pk, self.today),
            },
        )
