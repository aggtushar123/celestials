"""Unit: the rendered SQL and the drivers parser."""

from django.test import SimpleTestCase

from services.warehouse import sql
from services.warehouse.churn import parse_drivers


class RenderTests(SimpleTestCase):
    def test_every_statement_renders_with_no_placeholder_left(self):
        for name in (
            "CHURN_FEATURES_VIEW",
            "TRAINING_COUNTS",
            "TRAIN",
            "EVALUATE",
            "PREDICT",
            "AI_USAGE_DAILY_VIEW",
        ):
            text = sql.render(getattr(sql, name), "wh", 7)
            self.assertNotIn("{", text.replace("STRUCT(", ""), name)
            self.assertNotIn("}", text, name)

    def test_each_tenant_has_its_own_model_filtered_to_its_own_rows(self):
        train = sql.render(sql.TRAIN, "wh", 7)
        self.assertIn("`wh.churn_org_7`", train)
        self.assertIn("organisation_id = @org", train)
        self.assertIn("organisation_id = @org", sql.render(sql.PREDICT, "wh", 7))

    def test_the_model_reads_only_the_named_features(self):
        train = sql.render(sql.TRAIN, "wh", 7)
        self.assertIn("SELECT " + ", ".join(sql.FEATURES) + ", churned", train)

    def test_features_use_the_90_day_horizon(self):
        self.assertIn("INTERVAL 90 DAY", sql.render(sql.CHURN_FEATURES_VIEW, "wh"))

    def test_features_read_the_daily_tables_and_the_month_end_history(self):
        view = sql.render(sql.CHURN_FEATURES_VIEW, "wh")
        for table in ("health_snapshots", "daily_health", "daily_rollups", "customers"):
            self.assertIn(f"`wh.{table}`", view)
        self.assertNotIn("interactions", view)
        # Weekly from the daily readings, and each record's newest for predicting.
        self.assertIn("EXTRACT(DAYOFWEEK FROM d.day) = 2", view)
        self.assertIn("MAX(d.day) OVER (PARTITION BY d.customer_id)", view)
        # Three months back by date, not by counting rows.
        self.assertIn("INTERVAL 85 DAY", view)
        self.assertNotIn("LAG(", view)

    def test_the_daily_tables_statements(self):
        ddl = sql.create_daily("wh", "daily_health", [("customer_id", "INT64"), ("day", "DATE")])
        self.assertEqual(
            ddl,
            "CREATE TABLE IF NOT EXISTS `wh.daily_health` (customer_id INT64, day DATE) "
            "PARTITION BY day",
        )
        self.assertEqual(
            sql.delete_since("wh", "daily_health"),
            "DELETE FROM `wh.daily_health` WHERE day >= DATE(@since)",
        )
        self.assertIn("NOT IN (SELECT id FROM `wh.customers`)", sql.delete_orphans("wh", "t"))


class DriversTests(SimpleTestCase):
    def test_parses_bigquery_attributions(self):
        raw = (
            '[{"feature":"health_score","attribution":-0.123456},'
            '{"feature":"tickets_90d","attribution":0.05}]'
        )
        self.assertEqual(
            parse_drivers(raw),
            [
                {"feature": "health_score", "attribution": -0.1235},
                {"feature": "tickets_90d", "attribution": 0.05},
            ],
        )

    def test_drops_features_the_app_cannot_name(self):
        self.assertEqual(parse_drivers('[{"feature":"organisation_id","attribution":1}]'), [])

    def test_empty(self):
        self.assertEqual(parse_drivers(None), [])
