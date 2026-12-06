"""Dev/demo convenience — not part of the product. Adds former customers: a
handful of fictional organizations that churned over the past year, each with
the year of health history and contact that led up to it.

The demo book otherwise has one churned customer, and a churn model cannot
learn from one example: `services.warehouse` trains a tenant's model only
once it has 10 labelled churned organization-months (sql.MIN_CHURNED_ROWS).
Eight former customers give it about twenty.

The story each one tells is the common one, varied a little per company:
steady health, then a slide over its last four months, contact drying up and
tickets piling on before the churn date. Deterministic (seeded off the
company's name) and idempotent: matched by name, snapshots upserted by date,
tickets and activities by their own title or date.

Usage:
    python manage.py seed_demo_churn_history --org-email alice@acme.io
"""

import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from services.accounts.models import User
from services.customers.models import Activity, Customer, HealthSnapshot, Ticket

from .seed_demo_health_snapshots import month_ends

#: (name, months before this month that it churned, why).
FORMER_CUSTOMERS = [
    ("Bramblewood Logistics", 2, Customer.ChurnReason.BUDGET),
    ("Quillfeather Media", 3, Customer.ChurnReason.COMPETITOR),
    ("Harrowgate Health", 4, Customer.ChurnReason.ADOPTION),
    ("Tidewell Retail", 5, Customer.ChurnReason.PRICE),
    ("Corvane Analytics", 6, Customer.ChurnReason.CHAMPION_LEFT),
    ("Mistral Peak Foods", 7, Customer.ChurnReason.PRODUCT_GAP),
    ("Elmstead Education", 9, Customer.ChurnReason.BUDGET),
    ("Saltmarsh Energy", 11, Customer.ChurnReason.COMPETITOR),
]

HISTORY_MONTHS = 12
#: The last months before the churn, where the slide happens.
DECLINE_MONTHS = 4

TICKET_TITLES = [
    "Exports failing for the finance team",
    "SSO users locked out after the update",
    "Dashboards loading slowly every morning",
    "Data sync missing last week's records",
    "Request to cancel unused seats",
]


def churn_date_for(months_ago, today):
    """The last day of the month `months_ago` months before today's."""
    return month_ends(months_ago, today)[0]


class Command(BaseCommand):
    help = "Add demo former customers with the history that led to their churn."

    def add_arguments(self, parser):
        parser.add_argument("--org-email", required=True)

    def handle(self, *args, **options):
        try:
            user = User.objects.get(email=options["org_email"])
        except User.DoesNotExist as exc:
            raise CommandError(f"No user with email {options['org_email']}.") from exc
        organisation = user.organisation
        if organisation is None:
            raise CommandError(f"{user.email} has no organisation.")

        today = timezone.localdate()
        for index, (name, months_ago, reason) in enumerate(FORMER_CUSTOMERS):
            churned_on = churn_date_for(months_ago, today)
            customer, _ = Customer.objects.update_or_create(
                organisation=organisation,
                name=name,
                defaults={
                    "owner": user,
                    "lifecycle_stage": Customer.LifecycleStage.CHURN,
                    "health_score": Decimal("2.0"),
                    "csm_pulse_score": 1,
                    "ai_pulse_value": 1,
                    "churn_date": churned_on,
                    "churn_reason": reason,
                    "joined_date": churned_on - timedelta(days=365 * 2),
                },
            )
            self._history(customer, churned_on, random.Random(name), 9000 + index * 10)

        self.stdout.write(
            self.style.SUCCESS(f"{len(FORMER_CUSTOMERS)} former customers with churn history")
        )

    def _history(self, customer, churned_on, rng, ticket_base):
        # Month-ends before the churn month, oldest first.
        dates = month_ends(HISTORY_MONTHS, churned_on)
        steady = Decimal(str(rng.choice([6.5, 7.0, 7.5, 8.0])))
        floor = Decimal(str(rng.choice([1.5, 2.0, 2.5, 3.0])))
        step = (steady - floor) / DECLINE_MONTHS
        for index, captured_on in enumerate(dates):
            into_decline = index - (HISTORY_MONTHS - DECLINE_MONTHS) + 1
            if into_decline > 0:
                score = steady - step * into_decline
                pulse = max(1, 4 - into_decline)
            else:
                score = steady + Decimal(str(rng.choice([-0.5, 0, 0, 0.5])))
                pulse = rng.choice([3, 4, 4])
            HealthSnapshot.objects.update_or_create(
                customer=customer,
                captured_on=captured_on,
                defaults={
                    "health_score": score.quantize(Decimal("0.1")),
                    "csm_pulse_score": pulse,
                    "ai_pulse_value": max(1, pulse - rng.choice([0, 1])),
                },
            )
            # Regular contact while healthy; silence once it slides.
            if into_decline <= 1:
                for day in rng.sample(range(1, 26), 2):
                    Activity.objects.get_or_create(
                        customer=customer,
                        type=Activity.ActivityType.HEALTH_CHECK_REVIEW,
                        occurred_at=captured_on.replace(day=day),
                    )

        # Tickets pile up over the last 90 days.
        for offset, title in enumerate(rng.sample(TICKET_TITLES, rng.choice([3, 4, 5]))):
            Ticket.objects.get_or_create(
                customer=customer,
                title=title,
                defaults={
                    "ticket_number": f"TKT-{ticket_base + offset}",
                    "assignee_name": "Support",
                    "priority": Ticket.Priority.HIGH,
                    "status": Ticket.Status.RESOLVED,
                    "opened_at": churned_on - timedelta(days=10 + offset * 17),
                    "resolved_at": churned_on - timedelta(days=3 + offset * 17),
                },
            )
