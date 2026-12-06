"""Integration tier: daily rollups (services/health/rollups.py; live health
spec LH-10, delivery 5). A rollup is never behind its record's signals; it
outlives them; a day too old to be complete is written once; and the nightly
job makes missing signals, sweeps and prunes."""

from datetime import timedelta
from io import StringIO

from django.core.management import call_command

from core.models import AuditEvent
from services.customers.classification import apply_classification
from services.customers.models import Activity, Email
from services.health import rollups
from services.health.models import DailyRollup, Signal
from services.health.tests.test_live import LiveFixture


def rows(**filters):
    return list(
        DailyRollup.objects.filter(**filters)
        .order_by("day", "source", "kind")
        .values_list("day", "source", "kind", "count", "sentiment_sum", "sentiment_count", "flags")
    )


class RollupFixture(LiveFixture):
    def signal(self, *, days_ago=0, on=None, kind="email", sentiment=None, flags=()):
        """A signal made by hand, which skips the write path's own rebuild."""
        return Signal.objects.create(
            organisation=self.org,
            customer=on or self.pizza,
            source="manual",
            kind=kind,
            record_model=kind,
            record_id=1_000_000 + Signal.objects.count(),
            occurred_at=self.now - timedelta(days=days_ago),
            sentiment=sentiment,
            risk_flags=list(flags),
        )

    def day(self, days_ago):
        return (self.now - timedelta(days=days_ago)).date()


class WritePathTests(RollupFixture):
    def test_a_filed_record_is_rolled_up_as_it_is_filed(self):
        self.email()
        self.email(subject="Again")
        self.assertEqual(rows(), [(self.now.date(), "manual", "email", 2, 0, 0, {})])

    def test_sentiment_and_flags_reach_the_rollup_when_they_are_read(self):
        email = self.email()
        self.ticket(priority="critical")
        with self.committed():
            apply_classification(email, {"ai_category": "", "sentiment": "negative"})
        self.assertEqual(
            rows(),
            [
                (self.now.date(), "manual", "email", 1, -1, 1, {"negative": 1}),
                (self.today, "manual", "ticket", 1, 0, 0, {"p1_ticket": 1}),
            ],
        )

    def test_a_deleted_record_leaves_its_day(self):
        email = self.email()
        with self.committed():
            email.delete()
        self.assertEqual(rows(), [])

    def test_an_accounts_signal_is_rolled_up_on_the_account(self):
        self.ticket(customer=None, account=self.account)
        self.assertEqual(DailyRollup.objects.get().account, self.account)


class RebuildTests(RollupFixture):
    def test_a_day_is_one_row_per_source_and_kind_with_sums(self):
        self.signal(sentiment=1)
        self.signal(sentiment=-1, flags=["negative"])
        self.signal(sentiment=None)
        self.signal(kind="ticket", flags=["p1_ticket"])
        self.signal(days_ago=3)
        self.assertEqual(rollups.rebuild(customer_ids=[self.pizza.pk]), 3)
        self.assertEqual(
            rows(),
            [
                (self.day(3), "manual", "email", 1, 0, 0, {}),
                (self.day(0), "manual", "email", 3, 0, 2, {"negative": 1}),
                (self.day(0), "manual", "ticket", 1, 0, 0, {"p1_ticket": 1}),
            ],
        )

    def test_rebuilding_twice_changes_nothing_and_follows_an_edit(self):
        signal = self.signal(sentiment=1)
        rollups.rebuild(customer_ids=[self.pizza.pk])
        rollups.rebuild(customer_ids=[self.pizza.pk])
        self.assertEqual(DailyRollup.objects.count(), 1)
        Signal.objects.filter(pk=signal.pk).update(sentiment=-1)
        rollups.rebuild(customer_ids=[self.pizza.pk])
        self.assertEqual(DailyRollup.objects.get().sentiment_sum, -1)

    def test_only_the_records_asked_for_are_touched(self):
        self.signal(on=self.kfc)
        rollups.rebuild(customer_ids=[self.kfc.pk])
        self.signal()
        rollups.rebuild(customer_ids=[self.kfc.pk])
        self.assertEqual(
            set(DailyRollup.objects.values_list("customer_id", flat=True)), {self.kfc.pk}
        )

    def test_a_day_past_the_signals_retention_is_written_once_and_kept(self):
        old = self.signal(days_ago=400)
        rollups.rebuild(customer_ids=[self.pizza.pk])
        self.assertEqual(rows(day=self.day(400))[0][3], 1)
        # Its signal is pruned; a later rebuild must not empty or recount the day.
        old.delete()
        self.signal(days_ago=400)
        self.signal(days_ago=400)
        self.signal()
        rollups.rebuild(customer_ids=[self.pizza.pk])
        self.assertEqual(rows(day=self.day(400))[0][3], 1)
        self.assertEqual(DailyRollup.objects.count(), 2)

    def test_the_nightly_sweep_empties_a_record_whose_signals_moved_away(self):
        moved = self.signal()
        rollups.rebuild(customer_ids=[self.pizza.pk])
        Signal.objects.filter(pk=moved.pk).update(customer=self.kfc)
        rollups.rebuild_all()
        self.assertEqual(
            list(DailyRollup.objects.values_list("customer_id", flat=True)), [self.kfc.pk]
        )


class PruneTests(RollupFixture):
    def test_signals_past_thirteen_months_go_and_their_rollups_stay(self):
        self.signal(days_ago=397)
        self.signal(days_ago=395)
        rollups.rebuild(customer_ids=[self.pizza.pk])
        self.assertEqual(rollups.prune(), 1)
        self.assertEqual(Signal.objects.count(), 1)
        self.assertEqual(DailyRollup.objects.count(), 2)
        self.assertEqual(rollups.prune(), 0)


class SweepTests(RollupFixture):
    def unsignalled(self, days_ago):
        """A filed record whose after-commit bookkeeping never ran."""
        return Activity.objects.create(
            customer=self.pizza, type="other", occurred_at=self.today - timedelta(days=days_ago)
        )

    def test_a_recent_filed_record_with_no_signal_gets_one_and_its_rollup(self):
        activity = self.unsignalled(2)
        self.assertEqual(rollups.sweep(), 1)
        signal = Signal.objects.get()
        self.assertEqual((signal.record_model, signal.record_id), ("activity", activity.pk))
        self.assertEqual(rows()[0][:4], (self.today - timedelta(days=2), "manual", "activity", 1))
        self.assertEqual(rollups.sweep(), 0)

    def test_the_nightly_sweep_leaves_records_too_old_to_keep_a_signal(self):
        self.unsignalled(500)
        self.assertEqual(rollups.sweep(), 0)
        self.assertFalse(Signal.objects.exists())

    def test_the_one_off_backfill_carries_old_history_into_the_rollups(self):
        self.unsignalled(500)
        self.unsignalled(1)
        out = StringIO()
        call_command("backfill_health_signals", stdout=out)
        self.assertIn("made 2 signal(s)", out.getvalue())
        self.assertEqual(DailyRollup.objects.count(), 2)
        # The next nightly run prunes the old signal; its day stays.
        rollups.prune()
        self.assertEqual((Signal.objects.count(), DailyRollup.objects.count()), (1, 2))

    def test_it_takes_at_most_its_limit(self):
        for days_ago in (1, 2, 3):
            self.unsignalled(days_ago)
        self.assertEqual(rollups.sweep(limit=2), 2)


class NightlyTests(RollupFixture):
    def test_the_nightly_job_makes_sweeps_and_prunes(self):
        Email.objects.create(
            customer=self.pizza,
            subject="Hello",
            sender_name="Sam",
            recipient_name="Alice",
            body="Hi.",
            sent_at=self.now,
        )
        self.signal(days_ago=397)
        out = StringIO()
        call_command("run_health_maintenance", stdout=out)
        self.assertIn("signals: 1 made for filed records", out.getvalue())
        self.assertIn("1 pruned", out.getvalue())
        self.assertEqual(Signal.objects.count(), 1)
        self.assertEqual(DailyRollup.objects.count(), 2)
        event = AuditEvent.objects.get(action="health.signals_pruned")
        self.assertEqual(event.metadata, {"deleted": 1})

    def test_a_dry_run_touches_nothing(self):
        self.signal(days_ago=397)
        call_command("run_health_maintenance", "--dry-run", stdout=StringIO())
        self.assertEqual((Signal.objects.count(), DailyRollup.objects.count()), (1, 0))
