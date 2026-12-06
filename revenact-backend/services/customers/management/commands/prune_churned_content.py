"""Report, or with --apply delete, the filed content of organizations that
churned more than 24 months ago (services/customers/retention.py).

Without --apply nothing is deleted: it prints what would be."""

from django.core.management.base import BaseCommand

from services.customers import retention


class Command(BaseCommand):
    help = "Report or delete content of organizations churned past the retention period."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Delete, not only report.")
        parser.add_argument(
            "--months", type=int, default=retention.MONTHS, help="Months kept after churn (12-24)."
        )

    def handle(self, *args, apply, months, **options):
        if not 12 <= months <= 24:
            self.stderr.write("--months must be from 12 to 24.")
            return
        if not apply:
            found = retention.counts(months=months)
            listed = ", ".join(f"{count} {name}(s)" for name, count in found.items()) or "nothing"
            self.stdout.write(
                f"past {months} months after churn: {listed}. Nothing deleted (use --apply)."
            )
            return
        deleted = retention.prune(months=months)
        listed = ", ".join(f"{count} {name}(s)" for name, count in deleted.items()) or "nothing"
        self.stdout.write(self.style.SUCCESS(f"deleted {listed}"))
