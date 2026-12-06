"""Three of the recommender's sources, each at its threshold, one below and
one above (spec §6): renewals, health drops and urgent tickets, on
organisations and on accounts. Facts name only the record and counts."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from services.accounts.models import Organisation
from services.customers.models import Account, Activity, Customer, Ticket
from services.health.models import DailyHealth
from services.health.models import Signal as HealthSignal
from services.work.models import DEFAULT_SOURCES
from services.work.tests.recommend_fixtures import RecommendFixture


def named(signals):
    return {(s.record.name, s.value) for s in signals}


def short(value):
    return f"{value.day} {value:%b}"


class RenewalDueTests(RecommendFixture):
    def test_within_the_window_is_due_and_beyond_it_is_not(self):
        # Dough Co and Taco Bell renew in 30 days.
        self.assertEqual(
            named(self.signals("renewal_due", days=30)), {("Dough Co", 30.0), ("Taco Bell", 30.0)}
        )
        self.assertEqual(self.signals("renewal_due", days=29), [])
        self.assertEqual(len(self.signals("renewal_due", days=31)), 2)

    def test_its_title_facts_and_evidence(self):
        [dough] = [s for s in self.signals("renewal_due") if s.customer == self.dough]
        renews = self.today + timedelta(days=30)
        self.assertEqual(dough.title, "Prepare Dough Co's renewal")
        self.assertEqual(dough.facts, ("Renews in 30 days", f"Renewal date {short(renews)}"))
        self.assertEqual(
            dough.evidence, ({"label": "Dough Co", "link": f"/organizations/{self.dough.pk}"},)
        )
        self.assertEqual((dough.account, dough.key), (None, (self.dough.pk, None)))

    def test_an_overdue_renewal_is_due_and_says_so(self):
        Customer.objects.filter(pk=self.dough.pk).update(
            renewal_date=self.today - timedelta(days=3)
        )
        [dough] = [s for s in self.signals("renewal_due", days=30) if s.customer == self.dough]
        self.assertEqual((dough.value, dough.facts[0]), (-3.0, "Renewal is 3 days overdue"))

    def test_one_day_and_today_read_as_sentences(self):
        Customer.objects.filter(pk=self.dough.pk).update(
            renewal_date=self.today + timedelta(days=1)
        )
        Customer.objects.filter(pk=self.taco.pk).update(renewal_date=self.today)
        facts = {s.customer.name: s.facts[0] for s in self.signals("renewal_due")}
        self.assertEqual(facts, {"Dough Co": "Renews in 1 day", "Taco Bell": "Renews today"})

    def test_an_account_renews_on_its_own_under_its_first_organisation(self):
        Account.objects.filter(pk=self.west.pk).update(renewal_date=self.today + timedelta(days=9))
        [west] = [s for s in self.signals("renewal_due") if s.account is not None]
        self.assertEqual((west.account, west.customer, west.value), (self.west, self.taco, 9.0))
        self.assertEqual(west.key, (self.taco.pk, self.west.pk))
        self.assertEqual(
            west.evidence[0], {"label": "Taco West", "link": f"/accounts/{self.west.pk}"}
        )

    def test_churned_archived_and_other_workspaces_are_left_out(self):
        Customer.objects.filter(pk=self.dough.pk).update(
            lifecycle_stage=Customer.LifecycleStage.CHURN
        )
        Customer.objects.filter(pk=self.taco.pk).update(is_archived=True)
        Account.objects.filter(pk=self.west.pk).update(renewal_date=self.today)
        Customer.objects.filter(pk=self.globex.pk).update(renewal_date=self.today)
        # Taco West's only organisation is archived, so it goes too.
        self.assertEqual(self.signals("renewal_due"), [])


class HealthDropTests(RecommendFixture):
    """`services.health.drops` through the source: each reason at its edge."""

    def readings(self, on, score, days=(1, 2, 3)):
        key = "customer" if isinstance(on, Customer) else "account"
        for days_ago in days:
            DailyHealth.objects.create(
                **{key: on},
                day=self.today - timedelta(days=days_ago),
                health_score=Decimal(score),
            )

    def flag(self, on, *flags, kind="ticket", days_ago=0):
        key = "customer" if isinstance(on, Customer) else "account"
        return HealthSignal.objects.create(
            organisation=self.org,
            **{key: on},
            source="webhook",
            kind=kind,
            record_model=kind,
            record_id=HealthSignal.objects.count() + 1,
            occurred_at=timezone.now() - timedelta(days=days_ago),
            risk_flags=list(flags),
        )

    def test_a_fall_of_exactly_the_drop_is_a_signal(self):
        self.readings(self.pizza, "9.5")  # Pizza Hut is 8.0 now
        [pizza] = self.signals("health_drop", drop=1.5)
        self.assertEqual((pizza.customer, pizza.value), (self.pizza, 1.5))
        self.assertEqual(pizza.title, "Find out why Pizza Hut's health fell")
        self.assertEqual(pizza.facts, ("Health fell from 9.5 to 8.0, against its 14-day median",))
        self.assertEqual(self.signals("health_drop", drop=1.6), [])
        self.assertEqual(len(self.signals("health_drop", drop=1.4)), 1)

    def test_a_lower_category_is_a_signal_whatever_the_size(self):
        Customer.objects.filter(pk=self.pizza.pk).update(health_score=Decimal("6.9"))
        self.readings(self.pizza, "7.2")
        [pizza] = self.signals("health_drop", drop=5)
        self.assertEqual(
            pizza.facts,
            ("Health fell from Good (7.2) to Average (6.9), against its 14-day median",),
        )
        self.assertAlmostEqual(pizza.value, 0.3)

    def test_the_median_is_of_the_window_and_needs_three_readings(self):
        self.readings(self.pizza, "9.9", days=(1, 2))  # two: no median yet
        self.assertEqual(self.signals("health_drop"), [])
        self.readings(self.pizza, "9.9", days=(15, 16, 17))  # outside 14 days
        self.assertEqual(self.signals("health_drop"), [])
        self.assertEqual(len(self.signals("health_drop", window_days=17)), 1)

    def test_one_bad_day_in_the_window_does_not_move_the_median(self):
        self.readings(self.pizza, "8.0", days=(1, 2, 3, 4))
        self.readings(self.pizza, "9.9", days=(5,))
        self.assertEqual(self.signals("health_drop", drop=0.1), [])

    def test_no_earlier_reading_or_a_rise_is_no_signal(self):
        self.readings(self.dough, "1.0")  # Dough Co is 2.0 now: it rose
        self.assertEqual(self.signals("health_drop"), [])

    def test_an_account_falls_on_its_own(self):
        Account.objects.filter(pk=self.emea.pk).update(health_score=Decimal("4.0"))
        self.readings(self.emea, "6.0")
        [emea] = self.signals("health_drop")
        self.assertEqual((emea.account, emea.customer, emea.value), (self.emea, self.pizza, 2.0))

    def test_a_risk_event_is_a_signal_on_its_own(self):
        flagged = self.flag(self.pizza, "p1_ticket")
        [pizza] = self.signals("health_drop")
        self.assertEqual(pizza.title, "Pizza Hut needs attention")
        self.assertEqual(pizza.facts, ("A critical ticket is open",))
        self.assertEqual((pizza.value, pizza.fresh_at), (0.0, flagged.occurred_at))

    def test_what_the_classifier_read_is_named_by_its_kind_never_its_words(self):
        self.flag(self.pizza, "negative", "cancellation_intent", kind="email")
        self.flag(self.pizza, "champion_left", kind="call")
        self.readings(self.pizza, "9.9")
        [pizza] = self.signals("health_drop")
        self.assertEqual(
            pizza.facts,
            (
                "Cancellation language in an email",
                "Their champion may be leaving, from a call",
                "Health fell from 9.9 to 8.0, against its 14-day median",
            ),
        )
        self.assertEqual(pizza.title, "Pizza Hut needs attention")

    def test_a_negative_tone_alone_or_an_old_event_is_no_signal(self):
        self.flag(self.pizza, "negative", kind="email")
        self.flag(self.dough, "p1_ticket", days_ago=8)
        self.assertEqual(self.signals("health_drop"), [])

    def test_going_quiet_is_a_signal_for_a_week(self):
        def last_contact(days_ago):
            Activity.objects.filter(customer=self.dough).delete()
            Activity.objects.create(
                customer=self.dough, type="other", occurred_at=self.today - timedelta(days=days_ago)
            )
            return [s.facts for s in self.signals("health_drop", quiet_days=30)]

        self.assertEqual(last_contact(29), [])
        self.assertEqual(last_contact(30), [("Gone quiet: no contact in 30 days",)])
        self.assertEqual(last_contact(36), [("Gone quiet: no contact in 36 days",)])
        self.assertEqual(last_contact(37), [])

    def test_a_scoped_book_reads_only_its_records(self):
        from services.work.sources import SOURCES, load_book

        self.flag(self.pizza, "p1_ticket")
        self.flag(self.dough, "p1_ticket")
        book = load_book(
            Organisation.objects.get(pk=self.org.pk),
            today=self.today,
            now=timezone.now(),
            only={"customers": {self.dough.pk}, "accounts": set()},
        )
        [dough] = SOURCES["health_drop"](book, DEFAULT_SOURCES["health_drop"])
        self.assertEqual(dough.customer, self.dough)


class UrgentTicketsTests(RecommendFixture):
    def ticket(self, on, priority="high", status="open", days_ago=0):
        key = "customer" if isinstance(on, Customer) else "account"
        number = Ticket.objects.count() + 1
        return Ticket.objects.create(
            **{key: on},
            ticket_number=f"TKT-{number}",
            title="Login fails for every admin",
            assignee_name="Support",
            priority=priority,
            status=status,
            opened_at=self.today - timedelta(days=days_ago),
        )

    def test_open_urgent_tickets_at_the_minimum_are_a_signal(self):
        self.ticket(self.taco, "critical", days_ago=6)
        self.ticket(self.taco, "high")
        self.ticket(self.taco, "medium")
        self.ticket(self.taco, "high", status="resolved")
        self.ticket(self.taco, "critical", status="closed")
        [taco] = self.signals("urgent_tickets", min=2)
        self.assertEqual((taco.customer, taco.value), (self.taco, 2.0))
        self.assertEqual(taco.facts, ("2 urgent tickets open", "Oldest opened 6 days ago"))
        self.assertEqual(taco.title, "Get Taco Bell's urgent tickets moving")
        self.assertEqual(self.signals("urgent_tickets", min=3), [])
        self.assertEqual(len(self.signals("urgent_tickets", min=1)), 1)

    def test_an_accounts_tickets_are_its_own_and_never_quoted(self):
        self.ticket(self.west)
        [west] = self.signals("urgent_tickets")
        self.assertEqual((west.account, west.value), (self.west, 1.0))
        self.assertEqual(west.facts, ("1 urgent ticket open", "Oldest opened today"))
        self.assertNotIn("Login fails", repr(west))
