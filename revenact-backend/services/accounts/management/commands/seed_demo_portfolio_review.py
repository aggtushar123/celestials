"""The portfolio review deck's demo (portfolio review deck spec §6): Jesh,
Alfred's CSM (the fixed cast, seed_alfee), has "Monthly Customer Portfolio
Review" with Tushar, the admin who leads, tomorrow at 10:00 (workspace
time), and his book (every Alfred customer) has the recent history the brief
reads:
earlier health snapshots behind today's scores, renewals due in the next 90
days, open escalations, and renewals and expansions won and lost in the last
30 days. The meeting's save proposes the deck at once (`meeting_prep`).

Alfred only: anchored on Jesh's (seed_alfee.JESH) workspace and
refused unless it is named Alfred (run seed_alfee first). Self-contained: the
meeting is a local row (`google_event_id` "revenact-demo-portfolio-review-
<date>") on no calendar connection, so no Google sign-in is needed, no sync
reads or removes it, and nothing calls a model. Idempotent: snapshots by
(customer, date), tickets by number, deals by title, the meeting by its demo
id. Every date is relative to the meeting's
eve, so `--date` moves the whole story. A dry run by default; `--apply` writes.

    python manage.py seed_demo_portfolio_review                      # counts only
    python manage.py seed_demo_portfolio_review --apply              # tomorrow 10:00
    python manage.py seed_demo_portfolio_review --apply --date 2026-10-20 --time 09:30
    python manage.py seed_demo_portfolio_review --apply --timezone Asia/Kolkata
"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from services.accounts.models import User
from services.customers.models import Customer, HealthSnapshot, Opportunity, Ticket

from .seed_alfee import JESH, ORG_NAME, TUSHAR

OWNER_EMAIL = JESH
LEADER_EMAIL = TUSHAR
MEETING_TITLE = "Monthly Customer Portfolio Review"
MEETING_AT = time(10, 0)
MEETING_MINUTES = 60
DEMO_ID = "revenact-demo-portfolio-review-{day}"
DESCRIPTION = (
    "Monthly review of the customer portfolio with Tushar: health changes over "
    "the last 30 days, renewals due in the next 90 days, and the renewals and expansions "
    "won or lost. Recurs monthly. (Demo meeting made by seed_demo_portfolio_review.)"
)
St = Opportunity.Stage
P = Ticket.Priority
#: (customer, health score before, days before the meeting's eve). Today's
#: scores stay the health rubric's own.
HISTORY = (
    ("Uber", "6.1", 24),
    ("Salesforce", "8.4", 24),
    ("Spotify", "8.0", 24),
    ("Kraft Heinz", "9.4", 24),
    ("Twilio", "4.6", 24),
)
#: (customer, days from the meeting's eve to its renewal).
RENEWALS = (
    ("Salesforce", 19),
    ("Uber", 34),
    ("Twilio", 52),
    ("Spotify", 71),
    ("Kraft Heinz", 86),
)
#: (number, customer, title, priority, days open).
TICKETS = (
    ("TKT-4821", "Uber", "SSO login failures after the Okta migration", P.CRITICAL, 9),
    ("TKT-4790", "Salesforce", "Scheduled data exports time out on large workspaces", P.HIGH, 16),
)
#: (title, customer, stage, monthly amount, days ago its stage changed, days
#: from the eve to its expected close or None for a closed deal).
DEALS = (
    ("Hyatt renewal, two years", "Hyatt Hotels Corporation", St.CLOSED_WON, 4950, 8, None),
    ("Stripe seat expansion, 150 seats", "Stripe", St.CLOSED_WON, 3100, 13, None),
    ("Kraft Heinz analytics add-on", "Kraft Heinz", St.CLOSED_WON, 1850, 21, None),
    ("Spotify premium support upsell", "Spotify", St.CLOSED_LOST, 1200, 6, None),
    ("Twilio messaging volume expansion", "Twilio", St.CLOSED_LOST, 2400, 17, None),
    ("Uber renewal 2026", "Uber", St.NEGOTIATION, 7900, 5, 34),
    ("Salesforce renewal 2026", "Salesforce", St.PROPOSAL_PRICE_REVIEW, 7450, 11, 19),
)


def _parse_day(value):
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise CommandError("--date takes YYYY-MM-DD.") from exc


def _parse_time(value):
    try:
        return time.fromisoformat(value)
    except ValueError as exc:
        raise CommandError("--time takes HH:MM.") from exc


class Command(BaseCommand):
    help = "Seeds the portfolio review deck's demo in the Alfred workspace (dry run by default)."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="Write the rows.")
        parser.add_argument(
            "--date", help="The meeting's day, YYYY-MM-DD (default: tomorrow, workspace time)."
        )
        parser.add_argument("--time", default="10:00", help="The meeting's start, HH:MM.")
        parser.add_argument(
            "--timezone", help="Set the workspace's timezone first (e.g. Asia/Kolkata)."
        )

    def handle(self, *args, **options):
        from services.work.clock import today_for, zone_for
        from services.work.prefs import settings_for

        owner = (
            User.objects.filter(email__iexact=OWNER_EMAIL).select_related("organisation").first()
        )
        if owner is None or owner.organisation is None:
            raise CommandError(f"There is no {OWNER_EMAIL}: run seed_alfee first.")
        organisation = owner.organisation
        # Never anyone else's workspace, whatever the anchor's account says.
        if organisation.name != ORG_NAME:
            raise CommandError(f"This demo is seeded only in {ORG_NAME}.")
        starts_time = _parse_time(options["time"])
        apply = options["apply"]
        lines = []
        with transaction.atomic():
            if options["timezone"]:
                try:
                    ZoneInfo(options["timezone"])
                except (ZoneInfoNotFoundError, ValueError) as exc:
                    raise CommandError(f"Unknown timezone {options['timezone']}.") from exc
                prefs = settings_for(organisation)
                prefs.timezone = options["timezone"]
                prefs.save(update_fields=["timezone"])
                lines.append(f"workspace timezone: {options['timezone']}")
            zone = zone_for(organisation)
            today = today_for(organisation)
            day = _parse_day(options["date"]) if options["date"] else today + timedelta(days=1)
            if day < today:
                raise CommandError("--date is in the past.")
            eve = day - timedelta(days=1)
            customers = {
                c.name: c
                for c in Customer.objects.filter(organisation=organisation, is_archived=False)
            }
            lines += self._seed(organisation, owner, customers, eve, zone)
            meeting, made = self._meeting(organisation, owner, day, starts_time, zone)
            lines.append(
                f"meeting: {'1 new' if made else '1 updated'} ({MEETING_TITLE}, "
                f"{day} {starts_time:%H:%M} {zone})"
            )
            if not apply:
                transaction.set_rollback(True)
        if apply:
            from services.agents.meeting_prep import check_meetings

            counts = check_meetings(organisation=organisation, ids=[meeting.pk])
            if counts["made"] or counts["already"]:
                lines.append("deck proposal: on Jesh's Work (Mine), told at once")
            elif day > today + timedelta(days=1):
                lines.append(f"deck proposal: appears on {eve}, the day before the meeting")
            else:
                lines.append("deck proposal: none (the CS agent or this step is off)")
        verb = "wrote" if apply else "would write"
        for line in lines:
            said = f"{verb} {line}"
            self.stdout.write(said)
            self.stderr.write(said)
        if not apply:
            self.stdout.write("Dry run: nothing was written. Pass --apply to write.")

    def _seed(self, organisation, owner, customers, eve, zone):
        named = (
            {row[0] for row in HISTORY + RENEWALS}
            | {row[1] for row in TICKETS}
            | {row[1] for row in DEALS}
        )
        missing = sorted(named - set(customers))
        lines = []
        if missing:
            lines.append(f"skipped (no such customer): {', '.join(missing)}")
        snapshots = 0
        for name, before, days in HISTORY:
            customer = customers.get(name)
            if customer is None:
                continue
            HealthSnapshot.objects.update_or_create(
                customer=customer,
                captured_on=eve - timedelta(days=days),
                defaults={
                    "health_score": Decimal(before),
                    "csm_pulse_score": customer.csm_pulse_score,
                    "ai_pulse_value": customer.ai_pulse_value,
                },
            )
            snapshots += 1
        lines.append(f"health history: {snapshots} earlier snapshot(s)")
        renewals = 0
        for name, days in RENEWALS:
            customer = customers.get(name)
            if customer is None:
                continue
            customer.renewal_date = eve + timedelta(days=days)
            customer.save(update_fields=["renewal_date"])
            renewals += 1
        lines.append(f"renewals: {renewals} due in the next 90 days")
        tickets = 0
        for number, name, title, priority, days in TICKETS:
            customer = customers.get(name)
            if customer is None:
                continue
            Ticket.objects.update_or_create(
                customer=customer,
                ticket_number=number,
                defaults={
                    "title": title,
                    "priority": priority,
                    "status": Ticket.Status.OPEN,
                    "assignee_name": "Support",
                    "opened_at": eve - timedelta(days=days),
                    "resolved_at": None,
                },
            )
            tickets += 1
        lines.append(f"tickets: {tickets} open escalation(s)")
        now = datetime.combine(eve, time(18, 0), tzinfo=zone)
        made = kept = 0
        for title, name, stage, amount, changed_ago, closes_in in DEALS:
            customer = customers.get(name)
            if customer is None:
                continue
            closed = (now - timedelta(days=changed_ago)).date()
            values = {
                "customer": customer,
                "stage": stage,
                "mrr": Decimal(amount),
                "department": User.Function.CS,
                "expected_close": eve + timedelta(days=closes_in)
                if closes_in is not None
                else closed,
            }
            row = Opportunity.objects.filter(
                customer__organisation=organisation, title=title
            ).first()
            if row is None:
                row = Opportunity.objects.create(title=title, **values)
                made += 1
            else:
                for key, value in values.items():
                    setattr(row, key, value)
                row.save()
                kept += 1
            # The demo's own close dates: the stage clock is set, never the stage.
            Opportunity.objects.filter(pk=row.pk).update(
                stage_changed_at=min(now - timedelta(days=changed_ago), timezone.now())
            )
        lines.append(f"renewal and expansion deals: {made} new, {kept} updated")
        return lines

    @staticmethod
    def _meeting(organisation, owner, day, at, zone):
        from services.calendar.models import Meeting

        leader = User.objects.filter(organisation=organisation, email__iexact=LEADER_EMAIL).first()
        attendees = [
            {
                "email": owner.email,
                "name": owner.name,
                "response": "accepted",
                "organizer": True,
                "self": True,
            }
        ]
        if leader is not None:
            attendees.append(
                {
                    "email": leader.email,
                    "name": leader.name,
                    "response": "accepted",
                    "organizer": False,
                    "self": False,
                }
            )
        starts = datetime.combine(day, at, tzinfo=zone)
        event_id = DEMO_ID.format(day=day.isoformat())
        return Meeting.objects.update_or_create(
            owner=owner,
            google_event_id=event_id,
            defaults={
                "organisation": organisation,
                # A local row on no connection: a calendar resync (Google's 410)
                # deletes its connection's meetings, and this one must stay.
                "connection": None,
                "ical_uid": event_id,
                "title": MEETING_TITLE,
                "description": DESCRIPTION,
                "location": "Boardroom / Google Meet",
                "starts_at": starts,
                "ends_at": starts + timedelta(minutes=MEETING_MINUTES),
                "all_day": False,
                "status": Meeting.Status.CONFIRMED,
                "organizer_email": owner.email,
                "attendees": attendees,
            },
        )
