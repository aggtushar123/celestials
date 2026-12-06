"""Which health inputs a page pays for, and which it skips.

Two of the catalogue's inputs cost something to read — the last touch and the
open-ticket count, both related-row figures. Every other input is a plain
column. So `needs` gates exactly those two, in both places they can be paid
for: the annotation on the queryset, and `health_inputs`' per-row fallback
when the annotation is absent.

The "must not move" half of this task is not here. The query counts on the
Organization list endpoints are already pinned by
`test_views.py`'s `assertNumQueries(4)` and `assertNumQueries(5)`, and the
Account endpoints by their own; those tests are the ratchet, and the point of
`needs=None` behaving exactly as before is that they keep passing untouched.
"""

from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from services.accounts.models import Organisation, User
from services.customers.models import (
    ANNOTATED_HEALTH_INPUTS,
    Customer,
    Ticket,
    with_health_inputs,
)
from services.health.catalogue import ScoringComponent, default_components, inputs_for

DEFAULT_NEEDS = inputs_for(default_components())


class InputFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        cls.owner = User.objects.create_user(
            email="alice@acme.io",
            password="supersecret1",
            name="Alice Admin",
            organisation=cls.org,
            role=User.Role.ADMIN,
        )
        cls.customer = Customer.objects.create(
            organisation=cls.org,
            name="Pizza Hut",
            owner=cls.owner,
            health_score=Decimal("8.0"),
            ai_pulse_value=4,
            total_active_seats=50,
            total_contracted_seats=100,
            additional_products_count=2,
        )
        Ticket.objects.create(
            customer=cls.customer,
            ticket_number="TKT-1",
            title="Latency",
            assignee_name="Support Team",
            status=Ticket.Status.OPEN,
            priority=Ticket.Priority.HIGH,
            opened_at="2026-10-01",
        )

    def rows(self, **kwargs):
        return with_health_inputs(Customer.objects.filter(pk=self.customer.pk), **kwargs)

    def sql_of(self, queryset):
        with CaptureQueriesContext(connection) as captured:
            list(queryset)
        return " ".join(query["sql"] for query in captured.captured_queries)


class UnchangedWithoutNeedsTests(InputFixture):
    """`needs=None` is exactly what every caller got before rubrics existed."""

    def test_both_annotations_are_present(self):
        row = self.rows().get()
        self.assertTrue(hasattr(row, "_last_touch_on"))
        self.assertEqual(row._open_ticket_count, 1)

    def test_the_csat_prefetch_is_still_bundled(self):
        row = self.rows().get()
        self.assertEqual(row._csat_responses, [])

    def test_it_costs_the_page_plus_the_prefetch(self):
        with self.assertNumQueries(2):
            list(self.rows())

    def test_the_gated_inputs_are_the_two_related_row_figures(self):
        self.assertEqual(
            ANNOTATED_HEALTH_INPUTS,
            {"days_since_touch": "_last_touch_on", "open_ticket_count": "_open_ticket_count"},
        )


class NeedsNarrowsTheWorkTests(InputFixture):
    def test_the_seeded_default_still_annotates_both(self):
        row = self.rows(needs=DEFAULT_NEEDS).get()
        self.assertTrue(hasattr(row, "_last_touch_on"))
        self.assertEqual(row._open_ticket_count, 1)

    def test_the_seeded_default_drops_the_prefetch_and_so_one_query(self):
        # The saving `organizations/book.py` already takes by hand with
        # `.prefetch_related(None)`: nothing in the catalogue reads survey rows.
        with self.assertNumQueries(1):
            list(self.rows(needs=DEFAULT_NEEDS))

    def test_a_rubric_with_no_ticket_component_does_not_count_tickets(self):
        needs = inputs_for([ScoringComponent(key="customer_touch", weight=Decimal("1.0"))])
        row = self.rows(needs=needs).get()
        self.assertTrue(hasattr(row, "_last_touch_on"))
        self.assertFalse(hasattr(row, "_open_ticket_count"))
        self.assertNotIn("customers_ticket", self.sql_of(self.rows(needs=needs)))

    def test_a_rubric_with_no_touch_component_does_not_read_contact(self):
        needs = inputs_for([ScoringComponent(key="support_tickets", weight=Decimal("1.0"))])
        row = self.rows(needs=needs).get()
        self.assertFalse(hasattr(row, "_last_touch_on"))
        self.assertEqual(row._open_ticket_count, 1)

    def test_a_rubric_of_plain_columns_annotates_nothing(self):
        needs = inputs_for(
            [
                ScoringComponent(key="ai_pulse", weight=Decimal("1.0")),
                ScoringComponent(key="nps", weight=Decimal("1.0")),
            ]
        )
        self.assertEqual(needs, frozenset({"ai_pulse_value", "nps_score"}))
        with self.assertNumQueries(1):
            row = self.rows(needs=needs).get()
        self.assertFalse(hasattr(row, "_last_touch_on"))
        self.assertFalse(hasattr(row, "_open_ticket_count"))


class HealthInputsTests(InputFixture):
    def test_without_needs_every_input_is_supplied(self):
        values = Customer.objects.get(pk=self.customer.pk).health_inputs()
        self.assertEqual(
            set(values),
            {
                "days_since_touch",
                "open_ticket_count",
                "ai_pulse_value",
                "csm_pulse_score",
                "active_seats",
                "contracted_seats",
                "primary_product",
                "additional_products_count",
                "nps_score",
                "csat_score",
                "ces_percentage",
                "days_to_renewal",
            },
        )

    def test_an_input_that_is_not_needed_is_absent_rather_than_none(self):
        # Absent, so a component reading one it was not promised is
        # unmeasurable rather than scored against a zero nobody computed.
        values = Customer.objects.get(pk=self.customer.pk).health_inputs(needs={"ai_pulse_value"})
        self.assertNotIn("days_since_touch", values)
        self.assertNotIn("open_ticket_count", values)

    def test_a_skipped_input_runs_no_fallback_query(self):
        # The real saving: an unannotated row would otherwise query per field.
        customer = Customer.objects.get(pk=self.customer.pk)
        with self.assertNumQueries(0):
            customer.health_inputs(needs={"ai_pulse_value", "nps_score"})

    def test_a_needed_input_still_falls_back_when_unannotated(self):
        customer = Customer.objects.get(pk=self.customer.pk)
        values = customer.health_inputs(needs={"open_ticket_count"})
        self.assertEqual(values["open_ticket_count"], 1)

    def test_the_annotation_is_preferred_over_the_fallback(self):
        row = self.rows(needs=DEFAULT_NEEDS).get()
        with self.assertNumQueries(0):
            values = row.health_inputs(needs=DEFAULT_NEEDS)
        self.assertEqual(values["open_ticket_count"], 1)

    def test_days_to_renewal_is_none_without_a_renewal_date(self):
        values = Customer.objects.get(pk=self.customer.pk).health_inputs()
        self.assertIsNone(values["days_to_renewal"])

    def test_days_to_renewal_counts_forward_from_today(self):
        from datetime import timedelta

        from django.utils import timezone

        today = timezone.localdate()
        Customer.objects.filter(pk=self.customer.pk).update(renewal_date=today + timedelta(days=45))
        values = Customer.objects.get(pk=self.customer.pk).health_inputs(today=today)
        self.assertEqual(values["days_to_renewal"], 45)


class InputsForTests(TestCase):
    def test_the_union_is_taken_across_components(self):
        needs = inputs_for(
            [
                ScoringComponent(key="customer_touch", weight=Decimal("1.0")),
                ScoringComponent(key="licence_utilization", weight=Decimal("1.0")),
            ]
        )
        self.assertEqual(needs, frozenset({"days_since_touch", "active_seats", "contracted_seats"}))

    def test_the_seeded_default_reads_exactly_todays_inputs(self):
        self.assertEqual(
            DEFAULT_NEEDS,
            frozenset(
                {
                    "days_since_touch",
                    "ai_pulse_value",
                    "active_seats",
                    "contracted_seats",
                    "primary_product",
                    "additional_products_count",
                    "open_ticket_count",
                }
            ),
        )

    def test_a_retired_key_contributes_nothing(self):
        self.assertEqual(
            inputs_for([ScoringComponent(key="gone", weight=Decimal("1.0"))]), frozenset()
        )

    def test_an_unavailable_entry_contributes_nothing(self):
        # It has to agree with `breakdown_from`, which will not call its ratio
        # either; otherwise a page pays for an input nobody reads.
        self.assertEqual(
            inputs_for([ScoringComponent(key="ces", weight=Decimal("1.0"))]), frozenset()
        )

    def test_an_empty_rubric_needs_nothing(self):
        self.assertEqual(inputs_for([]), frozenset())
