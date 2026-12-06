"""Nightly: copy the warehouse tables to BigQuery, refresh its views, and
retrain each tenant's churn model. A no-op unless WAREHOUSE_DATASET is set,
so local and CI runs never reach Google."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from services.warehouse import churn, export, sql
from services.warehouse.bigquery import Client


class Command(BaseCommand):
    help = "Export to BigQuery, refresh views, retrain churn models."

    def add_arguments(self, parser):
        parser.add_argument(
            "--skip-export", action="store_true", help="Reuse the tables already there."
        )

    def handle(self, *args, skip_export=False, **options):
        dataset = settings.WAREHOUSE_DATASET
        if not dataset:
            self.stdout.write("WAREHOUSE_DATASET is not set; nothing to do.")
            return
        if not settings.GOOGLE_CLOUD_PROJECT:
            raise CommandError("WAREHOUSE_DATASET needs GOOGLE_CLOUD_PROJECT.")

        client = Client()
        if not skip_export:
            for table, count in export.export_all(client, dataset).items():
                self.stdout.write(f"exported {table}: {count} rows")
        client.query(sql.render(sql.AI_USAGE_DAILY_VIEW, dataset))

        for result in churn.run(client, dataset):
            if result.trained:
                self.stdout.write(f"org {result.organisation_id}: scored {result.scored}")
            else:
                self.stdout.write(f"org {result.organisation_id}: skipped, {result.reason}")
