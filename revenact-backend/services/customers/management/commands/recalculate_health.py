"""Recompute `Customer.health_score` from each tenant's own scorecard.

The score is refreshed whenever a customer is written through the API, but
components like Customer Touch and Support Tickets Volume move without the
customer row ever being saved: an activity logged, a ticket opened, or simply a
week passing all change the answer. So this is the entry point for the nightly
job, and for the one-off backfill after a rubric changes.

**Which scorecard.** `services.health.scoring.scored_rows` resolves each
record's rubric — a tenant's default, or a segment rubric that outranks it —
and scores against the version that rubric last published. A tenant with no
published rubric scores on the catalogue's shipped defaults, exactly as every
tenant did before scorecards were configurable, so this command's output does
not move on the day the feature deploys.

Customers with a `health_score_override` keep their pinned score; the command
reports how many were skipped for that reason rather than silently passing over
them.

**Accounts** are re-scored the same way, but only where the tenant has
published an Account scorecard. There is no shipped default for them to fall
back on (`services.health.scoring`), so an Account no scorecard governs keeps
the score it has and is not counted at all.

Usage:
    python manage.py recalculate_health
    python manage.py recalculate_health --org-email alice@acme.io
    python manage.py recalculate_health --dry-run
"""

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from services.accounts.models import User
from services.customers.models import Account, Customer
from services.health.catalogue import ACCOUNT, ORGANIZATION
from services.health.live import rescore


class Command(BaseCommand):
    help = "Recompute Customer and Account health_score from each tenant's scorecards."

    def add_arguments(self, parser):
        parser.add_argument(
            "--org-email",
            help="Limit to one tenant, by any user's email in it. Default: every customer.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would change without writing anything.",
        )

    def handle(self, *args, **options):
        customers = Customer.objects.all()
        accounts = Account.objects.all()

        if options["org_email"]:
            try:
                user = User.objects.get(email=options["org_email"])
            except User.DoesNotExist as exc:
                raise CommandError(f"No user with email {options['org_email']!r}.") from exc
            if user.organisation is None:
                raise CommandError(f"{user.email} has no organisation.")
            customers = customers.filter(organisation=user.organisation)
            # Through the link table: an Account has no organisation column,
            # and `id IN (...)` rather than a join keeps one row per account.
            accounts = accounts.filter(
                id__in=Account.customers.through.objects.filter(
                    customer__organisation=user.organisation
                ).values("account_id")
            )

        verb = "would change" if options["dry_run"] else "changed"
        for label, queryset, record_type in (
            ("organizations", customers, ORGANIZATION),
            ("accounts", accounts, ACCOUNT),
        ):
            changed, unchanged, overridden, unmeasurable = self._rescore(
                queryset, record_type, dry_run=options["dry_run"]
            )
            self.stdout.write(
                self.style.SUCCESS(
                    f"{label}: {verb} {changed}, unchanged {unchanged}, "
                    f"kept {overridden} overridden, {unmeasurable} with nothing to measure."
                )
            )

    def _rescore(self, queryset, record_type, *, dry_run):
        def show(record, old, new):
            if dry_run:
                self.stdout.write(f"  {record.name}: {old} -> {new}")

        counts = rescore(
            queryset, record_type, today=timezone.localdate(), dry_run=dry_run, on_change=show
        )
        return counts.changed, counts.unchanged, counts.overridden, counts.unmeasurable
