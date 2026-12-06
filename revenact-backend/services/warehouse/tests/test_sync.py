"""Integration: export, training and write-back against the real test
database, with BigQuery replaced by a scripted fake."""

from datetime import date, timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from services.accounts.models import Organisation
from services.copilot.models import ModelCall
from services.customers.models import Account, Activity, Customer, HealthSnapshot, Ticket
from services.health import rollups
from services.health.models import DailyHealth, DailyRollup
from services.warehouse import churn, export
from services.warehouse.models import ChurnPrediction, ExportWatermark

#: A fixed "tonight", after every record the fixture files.
TODAY = date(2026, 11, 20)

PII = {"name", "email", "subject", "body", "summary", "title", "domain", "churn_comment", "error"}


class ScriptedClient:
    """Answers queries by which statement they are; records loads."""

    def __init__(self, counts=(20, 40), predictions=(), auc="0.81"):
        self.counts = counts
        self.predictions = list(predictions)
        self.auc = auc
        self.queries = []
        self.loads = {}
        self.jobs = []

    def query(self, statement, params=None):
        self.queries.append((statement, params))
        if "COUNTIF(churned) AS churned_rows" in statement:
            return [{"churned_rows": str(self.counts[0]), "retained_rows": str(self.counts[1])}]
        if "ML.EVALUATE" in statement:
            return [{"roc_auc": self.auc}]
        if "ML.PREDICT" in statement:
            return self.predictions
        return []

    def replace_table(self, dataset, table, schema, rows):
        self.loads[table] = (schema, list(rows))
        self.jobs.append(("replace", table, len(rows), None))

    def append_rows(self, dataset, table, schema, rows, *, partition=None):
        kept = self.loads.setdefault(table, (schema, []))[1]
        kept.extend(rows)
        self.jobs.append(("append", table, len(rows), partition))

    def statements(self, text):
        return [(q, p) for q, p in self.queries if text in q]


class ExportTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme")
        self.customer = Customer.objects.create(
            organisation=self.org, name="Globex", email="ceo@globex.io", health_score=Decimal("6.5")
        )
        HealthSnapshot.objects.create(
            customer=self.customer, captured_on=date(2026, 10, 31), health_score=Decimal("6.5")
        )
        account = Account.objects.create(name="Globex EU")
        account.customers.add(self.customer)
        Activity.objects.create(account=account, type="meeting", occurred_at=date(2026, 11, 2))
        Ticket.objects.create(
            customer=self.customer,
            title="SSO down",
            opened_at=date(2026, 11, 3),
            priority="critical",
        )
        ModelCall.objects.create(
            organisation=self.org, purpose="copilot", provider="gemini", model="m", outcome="ok"
        )
        # The two filed records' signals and rollups, and one daily reading:
        # what the write path and the nightly job would have made.
        rollups.sweep(since=None)
        DailyHealth.objects.create(
            customer=self.customer, day=TODAY, health_score=Decimal("6.5"), csm_pulse_score=4
        )

    def test_every_table_matches_its_schema_and_carries_no_free_text(self):
        client = ScriptedClient()
        counts = export.export_all(client, "wh", today=TODAY)
        self.assertEqual(
            set(counts),
            {"customers", "health_snapshots", "daily_health", "daily_rollups", "model_calls"},
        )
        self.assertEqual(set(client.loads), set(export.SCHEMAS))
        for table, (schema, rows) in client.loads.items():
            columns = {name for name, _ in schema}
            self.assertEqual(schema, export.SCHEMAS[table], table)
            self.assertFalse(columns & PII, table)
            self.assertIn("organisation_id", columns, table)
            self.assertTrue(rows, table)
            for row in rows:
                self.assertEqual(set(row), columns, table)

    def test_account_rollups_count_for_their_organization(self):
        rows = list(export.daily_rollups())
        self.assertEqual(
            sorted((r["kind"], r["customer_id"], r["organisation_id"], r["count"]) for r in rows),
            [
                ("activity", self.customer.id, self.org.id, 1),
                ("ticket", self.customer.id, self.org.id, 1),
            ],
        )
        [ticket] = [r for r in rows if r["kind"] == "ticket"]
        self.assertEqual((ticket["day"], ticket["p1_tickets"]), (date(2026, 11, 3), 1))

    def test_numbers_are_json_numbers(self):
        row = next(export.customers())
        self.assertEqual(row["health_score"], 6.5)
        self.assertEqual(next(export.daily_health())["health_score"], 6.5)


class IncrementalTests(ExportTests):
    """LH-11: not everything, every night."""

    def run_on(self, today, client=None):
        client = client or ScriptedClient()
        return client, export.export_all(client, "wh", today=today)

    def test_the_first_night_sends_everything_into_partitioned_tables(self):
        client, counts = self.run_on(TODAY)
        self.assertEqual((counts["daily_rollups"], counts["daily_health"]), (2, 1))
        for table in ("daily_health", "daily_rollups"):
            [(ddl, _)] = client.statements(f"CREATE TABLE IF NOT EXISTS `wh.{table}`")
            self.assertIn("PARTITION BY day", ddl)
            self.assertTrue(client.statements(f"DELETE FROM `wh.{table}` WHERE TRUE"))
            self.assertIn(("append", table, counts[table], "day"), client.jobs)
        marks = dict(ExportWatermark.objects.values_list("table", "day"))
        self.assertEqual((marks["daily_health"], marks["daily_rollups"]), (TODAY, TODAY))

    def test_the_next_night_clears_and_sends_only_the_recent_days(self):
        self.run_on(TODAY)
        client, counts = self.run_on(TODAY + timedelta(days=1))
        # Rollups go back five weeks, so both November rows are sent again;
        # a daily health reading only two days.
        [(_, params)] = client.statements(
            "DELETE FROM `wh.daily_rollups` WHERE day >= DATE(@since)"
        )
        self.assertEqual(params, {"since": (TODAY - timedelta(days=35)).isoformat()})
        [(_, params)] = client.statements("DELETE FROM `wh.daily_health` WHERE day >= DATE(@since)")
        self.assertEqual(params, {"since": (TODAY - timedelta(days=2)).isoformat()})
        self.assertFalse(client.statements("WHERE TRUE"))
        self.assertEqual(counts["daily_rollups"], 2)

    def test_days_older_than_the_window_are_not_sent_again(self):
        DailyRollup.objects.create(
            customer=self.customer, day=TODAY - timedelta(days=60), source="manual",
            kind="email", count=4,
        )  # fmt: skip
        _, first = self.run_on(TODAY)
        _, second = self.run_on(TODAY + timedelta(days=1))
        self.assertEqual((first["daily_rollups"], second["daily_rollups"]), (3, 2))

    def test_the_first_of_a_month_sends_everything_again(self):
        self.run_on(TODAY)
        client, counts = self.run_on(date(2026, 12, 1))
        self.assertTrue(client.statements("DELETE FROM `wh.daily_rollups` WHERE TRUE"))
        self.assertEqual(counts["daily_rollups"], 2)

    def test_model_calls_are_replaced_once_then_only_new_ones_are_appended(self):
        client, counts = self.run_on(TODAY)
        self.assertIn(("replace", "model_calls", 1, None), client.jobs)
        client, counts = self.run_on(TODAY)
        self.assertEqual(counts["model_calls"], 0)
        self.assertFalse([job for job in client.jobs if job[1] == "model_calls"])
        ModelCall.objects.create(
            organisation=self.org, purpose="copilot", provider="gemini", model="m", outcome="ok"
        )
        client, counts = self.run_on(TODAY)
        self.assertEqual([job for job in client.jobs if job[1] == "model_calls"],
                         [("append", "model_calls", 1, None)])  # fmt: skip

    def test_what_is_left_of_a_deleted_record_is_deleted_there_too(self):
        client, _ = self.run_on(TODAY)
        for table in ("daily_health", "daily_rollups"):
            [(statement, _)] = client.statements(
                f"DELETE FROM `wh.{table}` WHERE customer_id NOT IN"
            )
            self.assertIn("SELECT id FROM `wh.customers`", statement)

    def test_a_table_is_sent_in_pages_never_held_whole(self):
        for n in range(5):
            Customer.objects.create(organisation=self.org, name=f"C{n}")
        with mock.patch.object(export, "PAGE", 2):
            client, counts = self.run_on(TODAY)
        self.assertEqual(counts["customers"], 6)
        customers = [(kind, size) for kind, table, size, _ in client.jobs if table == "customers"]
        self.assertEqual(customers, [("replace", 2), ("append", 2), ("append", 2)])

    def test_an_empty_table_is_still_replaced(self):
        HealthSnapshot.objects.all().delete()
        client, counts = self.run_on(TODAY)
        self.assertEqual(counts["health_snapshots"], 0)
        self.assertIn(("replace", "health_snapshots", 0, None), client.jobs)


class ChurnRunTests(TestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme")
        self.other = Organisation.objects.create(name="Other")
        self.mine = Customer.objects.create(organisation=self.org, name="Globex")
        self.theirs = Customer.objects.create(organisation=self.other, name="Initech")

    def row(self, customer, probability="0.42"):
        return {
            "customer_id": str(customer.id),
            "as_of": "2026-11-30",
            "probability": probability,
            "drivers": '[{"feature":"tickets_90d","attribution":0.2}]',
        }

    def test_trains_its_own_model_and_saves_its_own_customers_only(self):
        client = ScriptedClient(predictions=[self.row(self.mine), self.row(self.theirs)])
        [result] = churn.run(client, "wh", organisations=[self.org])

        self.assertTrue(result.trained)
        self.assertEqual(result.scored, 1)
        trains = [q for q, _ in client.queries if "CREATE OR REPLACE MODEL" in q]
        self.assertEqual(len(trains), 1)
        self.assertIn(f"churn_org_{self.org.id}", trains[0])
        saved = ChurnPrediction.objects.get()
        self.assertEqual(saved.customer, self.mine)
        self.assertEqual(saved.probability, Decimal("0.4200"))
        self.assertEqual(saved.model_roc_auc, Decimal("0.8100"))
        self.assertEqual((saved.training_rows, saved.churned_rows), (60, 20))
        self.assertEqual(saved.drivers, [{"feature": "tickets_90d", "attribution": 0.2}])

    def test_too_little_history_trains_nothing_and_clears_old_predictions(self):
        ChurnPrediction.objects.create(
            organisation=self.org,
            customer=self.mine,
            probability=Decimal("0.5"),
            as_of=date(2026, 10, 31),
            training_rows=30,
            churned_rows=10,
        )
        client = ScriptedClient(counts=(3, 40))
        [result] = churn.run(client, "wh", organisations=[self.org])

        self.assertFalse(result.trained)
        self.assertIn("3 churned", result.reason)
        self.assertFalse(any("CREATE OR REPLACE MODEL" in q for q, _ in client.queries))
        self.assertFalse(ChurnPrediction.objects.exists())

    def test_a_customer_no_longer_scored_loses_its_prediction(self):
        gone = Customer.objects.create(organisation=self.org, name="Churned Co")
        ChurnPrediction.objects.create(
            organisation=self.org,
            customer=gone,
            probability=Decimal("0.9"),
            as_of=date(2026, 10, 31),
            training_rows=30,
            churned_rows=10,
        )
        churn.run(ScriptedClient(predictions=[self.row(self.mine)]), "wh", organisations=[self.org])
        self.assertEqual(
            list(ChurnPrediction.objects.values_list("customer", flat=True)), [self.mine.id]
        )

    def test_queries_pass_the_tenant_as_a_parameter(self):
        client = ScriptedClient(predictions=[])
        churn.run(client, "wh", organisations=[self.org])
        parameterised = [p for q, p in client.queries if "@org" in q]
        self.assertTrue(parameterised)
        self.assertTrue(all(p == {"org": self.org.id} for p in parameterised))


class CommandTests(TestCase):
    def test_does_nothing_without_a_dataset(self):
        out = StringIO()
        call_command("sync_warehouse", stdout=out)
        self.assertIn("nothing to do", out.getvalue())

    @override_settings(WAREHOUSE_DATASET="wh", GOOGLE_CLOUD_PROJECT="p")
    def test_exports_refreshes_views_and_scores(self):
        org = Organisation.objects.create(name="Acme")
        customer = Customer.objects.create(
            organisation=org, name="Globex", created_at=timezone.now()
        )
        client = ScriptedClient(
            predictions=[
                {
                    "customer_id": str(customer.id),
                    "as_of": "2026-11-30",
                    "probability": "0.3",
                    "drivers": "[]",
                }
            ]
        )
        from unittest import mock

        out = StringIO()
        with mock.patch(
            "services.warehouse.management.commands.sync_warehouse.Client", return_value=client
        ):
            call_command("sync_warehouse", stdout=out)
        self.assertIn("exported customers: 1 rows", out.getvalue())
        self.assertIn(f"org {org.id}: scored 1", out.getvalue())
        self.assertTrue(any("ai_usage_daily" in q for q, _ in client.queries))
