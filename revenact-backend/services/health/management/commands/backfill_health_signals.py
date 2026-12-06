"""One-off: give every filed record a health signal, whatever its age, so
its day reaches the daily rollups (services/health/rollups.py).

The nightly job does this by itself on its first run after delivery 5
(`rollups.backfill_once`) and afterwards looks only at records recent enough
to keep a signal (13 months). This command is the same pass by hand, for a
restored database or a bulk import of old records. The signals it makes for
old records are pruned by the next nightly run, and their rollups stay. Safe
to run again: it makes only what is missing."""

from django.core.management.base import BaseCommand

from services.health import rollups


class Command(BaseCommand):
    help = "Make the missing health signal of every filed record, of any age."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=200_000, help="At most this many per record type."
        )

    def handle(self, *args, limit, **options):
        made = rollups.sweep(limit=limit, since=None)
        self.stdout.write(self.style.SUCCESS(f"made {made} signal(s); their rollups are written"))
