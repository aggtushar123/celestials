"""Pull every connected ticket source. Runs every few minutes from the
scheduler container (see revenact-infra's compose file)."""

import logging

from django.core.management.base import BaseCommand

from services.connectors import push, unmatched
from services.connectors.models import Connector
from services.connectors.providers import PROVIDERS
from services.connectors.sync import sync_connector

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Sync every connected ticket source into the customer records."

    def add_arguments(self, parser):
        parser.add_argument("--connector", type=int, help="Only this connector id.")

    def handle(self, *args, **options):
        connectors = Connector.objects.filter(
            provider__in=list(PROVIDERS), is_enabled=True
        ).exclude(credentials="")
        if options["connector"]:
            connectors = connectors.filter(pk=options["connector"])
        total = {"created": 0, "updated": 0, "unmatched": 0}
        errors = 0
        skipped = 0
        for connector in connectors.select_related("organisation"):
            # A source that calls us when a ticket changes is polled only as
            # the safety net (push.py); asked for by id, it always syncs.
            if not options["connector"] and not push.due(connector):
                skipped += 1
                continue
            try:
                counts = sync_connector(connector)
            except Exception as exc:  # one broken source must not stop the rest or the purge
                errors += 1
                logger.error(
                    "sync_tickets: connector %s failed: %s", connector.pk, type(exc).__name__
                )
                self.stderr.write(f"  {connector}: {type(exc).__name__}")
                continue
            for key in total:
                total[key] += counts[key]
            if connector.status == Connector.Status.ERROR:
                errors += 1
                self.stderr.write(f"  {connector}: {connector.error}")
        self.stdout.write(
            self.style.SUCCESS(
                f"synced {connectors.count() - skipped} connector(s): {total['created']} new, "
                f"{total['updated']} updated, {total['unmatched']} unmatched, "
                f"{errors} need attention"
            )
        )
        if not options["connector"]:
            # Round 2 D3 (R2D3-11): unmatched items go 30 days after they were last seen.
            try:
                gone = unmatched.purge()
            # The summary above is already out; never log more than the class.
            except Exception as exc:  # noqa: BLE001
                logger.error("sync_tickets: unmatched purge failed: %s", type(exc).__name__)
                self.stderr.write(f"  unmatched purge failed: {type(exc).__name__}")
            else:
                if gone:
                    self.stdout.write(f"deleted {gone} unmatched item(s) past 30 days")
            # Connections spec §3: Slack messages sent to Work go 30 days after they arrived.
            try:
                from services.work import slack_views

                gone = slack_views.purge()
            except Exception as exc:  # noqa: BLE001
                logger.error("sync_tickets: slack message purge failed: %s", type(exc).__name__)
                self.stderr.write(f"  slack message purge failed: {type(exc).__name__}")
            else:
                if gone:
                    self.stdout.write(f"deleted {gone} Slack message(s) sent to Work past 30 days")
