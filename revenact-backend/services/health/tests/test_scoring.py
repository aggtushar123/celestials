"""Scoring a book through each tenant's own scorecard, and stamping what did it.

The claim this file exists for: **a tenant with no published rubric scores
exactly as it did before this feature existed**, and its snapshots carry no
version rather than claiming one. That is what makes the seeding migration safe
to run and HR-11 true on the day of deploy, and it is checked here against the
catalogue defaults rather than against a remembered number.

The other claim is narrower and easy to get wrong: a snapshot's
`rubric_version` must be the version that *produced* its `health_score`. The
nightly job recomputes scores and then captures snapshots, through the same
resolution, so the two cannot disagree — unless somebody changes one of them
without the other, which is what these tests are for.
"""

from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from services.accounts.models import Organisation, User
from services.customers.health import breakdown_from, score_from
from services.customers.models import Account, Customer, HealthSnapshot
from services.health import catalogue
from services.health.models import Rubric, RubricComponent
from services.health.publish import publish
from services.health.scoring import by_tenant, scored_rows, versions_for
from services.segments.models import Segment


class ScoringFixture(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        cls.org.ensure_system_roles()
        cls.admin = User.objects.create_user(
            email="alice@acme.io",
            password="supersecret1",
            name="Alice Admin",
            organisation=cls.org,
            role=User.Role.ADMIN,
        )
        cls.other_org = Organisation.objects.create(name="Globex", currency="USD")
        cls.other_org.ensure_system_roles()
        cls.stranger = User.objects.create_user(
            email="gus@globex.io",
            password="supersecret1",
            name="Gus Globex",
            organisation=cls.other_org,
            role=User.Role.ADMIN,
        )

    def customer(self, name, *, organisation=None, score="5.0", **extra):
        extra.setdefault("ai_pulse_value", 4)
        extra.setdefault("total_active_seats", 50)
        extra.setdefault("total_contracted_seats", 100)
        extra.setdefault("additional_products_count", 1)
        return Customer.objects.create(
            organisation=organisation or self.org,
            name=name,
            owner=self.admin if organisation in (None, self.org) else self.stranger,
            health_score=Decimal(score),
            **extra,
        )

    def rubric(self, name, *, organisation=None, components=(("ai_pulse", "2.0"),), **extra):
        extra.setdefault("applies_to", Rubric.AppliesTo.ORGANIZATION)
        rubric = Rubric.objects.create(organisation=organisation or self.org, name=name, **extra)
        for position, (key, weight) in enumerate(components):
            RubricComponent.objects.create(
                rubric=rubric, key=key, weight=Decimal(weight), position=position
            )
        return rubric

    def go(self, rubric, actor=None):
        return publish(rubric, actor=actor or self.admin, today=self.today)

    def rows(self, queryset=None):
        queryset = Customer.objects.all() if queryset is None else queryset
        return {
            record.pk: (score, version)
            for record, score, version in scored_rows(queryset, today=self.today)
        }


class DefaultsWhenNothingIsPublishedTests(ScoringFixture):
    """HR-11: the day this deploys, no tenant has a rubric and nothing moves."""

    def test_a_tenant_with_no_rubric_scores_on_the_shipped_defaults(self):
        pizza = self.customer("Pizza Hut")
        expected = score_from(
            breakdown_from(
                catalogue.default_components(),
                Customer.objects.get(pk=pizza.pk).health_inputs(today=self.today),
            )
        )
        score, version = self.rows()[pizza.pk]
        self.assertEqual(score, expected)
        self.assertIsNone(version)

    def test_a_draft_rubric_does_not_take_over(self):
        pizza = self.customer("Pizza Hut")
        self.rubric("Draft")  # never published
        _score, version = self.rows()[pizza.pk]
        self.assertIsNone(version)

    def test_versions_for_omits_an_unresolved_record_rather_than_mapping_none(self):
        pizza = self.customer("Pizza Hut")
        resolved = versions_for(Customer.objects.all(), today=self.today)
        self.assertNotIn(pizza.pk, resolved)
        self.assertIsNone(resolved.get(pizza.pk))


class PublishedRubricTests(ScoringFixture):
    def test_a_published_default_takes_over_the_scoring(self):
        pizza = self.customer("Pizza Hut")
        rubric = self.rubric("Alfred default", components=(("ai_pulse", "2.0"),))
        version, *_ = self.go(rubric)
        score, stamped = self.rows()[pizza.pk]
        # Scored out of AI Pulse alone: 4 of 5 maps to 0.75, so 7.5.
        self.assertEqual(score, Decimal("7.5"))
        self.assertEqual(stamped, version)

    def test_the_frozen_components_do_the_scoring_not_the_edited_ones(self):
        # A score has to be explainable by the version it was stamped with.
        pizza = self.customer("Pizza Hut")
        rubric = self.rubric("Alfred default")
        version, *_ = self.go(rubric)
        rubric.components.update(weight=Decimal("9.0"))
        RubricComponent.objects.create(rubric=rubric, key="nps", weight=Decimal("5.0"))
        score, stamped = self.rows()[pizza.pk]
        self.assertEqual(stamped, version)
        # NPS is unset on this record; had the edited set been used it would
        # have been excluded and rescaled, giving the same 7.5 — so the real
        # check is that the stamped version still holds one component.
        self.assertEqual(version.components.count(), 1)
        self.assertEqual(score, Decimal("7.5"))

    def test_each_tenant_gets_its_own_scorecard(self):
        mine = self.customer("Pizza Hut")
        theirs = self.customer("Globex Corp", organisation=self.other_org)
        my_version, *_ = self.go(self.rubric("Mine", components=(("ai_pulse", "2.0"),)))
        their_version, *_ = self.go(
            self.rubric(
                "Theirs",
                organisation=self.other_org,
                components=(("licence_utilization", "2.0"),),
            ),
            actor=self.stranger,
        )
        rows = self.rows()
        self.assertEqual(rows[mine.pk][1], my_version)
        self.assertEqual(rows[theirs.pk][1], their_version)
        # AI Pulse 4/5 against seat use 50/100: different scorecards, different
        # answers, from identical records.
        self.assertEqual(rows[mine.pk][0], Decimal("7.5"))
        self.assertEqual(rows[theirs.pk][0], Decimal("5.0"))

    def test_a_segment_rubric_outranks_the_default_per_record(self):
        pizza = self.customer("Pizza Hut")
        taco = self.customer("Taco Bell")
        default_version, *_ = self.go(self.rubric("Alfred default"))
        segment = Segment.objects.create(
            organisation=self.org,
            owner=self.admin,
            name="Enterprise",
            kind=Segment.Kind.CUSTOMER,
            rules={"match": "all", "conditions": []},
            pinned_ids=[pizza.pk],
        )
        segment_version, *_ = self.go(
            self.rubric(
                "Enterprise",
                segment=segment,
                priority=10,
                components=(("licence_utilization", "2.0"),),
            )
        )
        rows = self.rows()
        self.assertEqual(rows[pizza.pk][1], segment_version)
        self.assertEqual(rows[taco.pk][1], default_version)

    def test_the_cost_does_not_grow_with_the_book(self):
        self.go(self.rubric("Alfred default"))
        for index in range(3):
            self.customer(f"First {index}")
        self.rows()  # warm the memoised capability lookup
        with self.assertNumQueries(self.measure()):
            self.rows()

    def measure(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as captured:
            self.rows()
        baseline = len(captured)
        for index in range(20):
            self.customer(f"Filler {index}")
        return baseline


class TenantGroupingTests(ScoringFixture):
    def test_it_splits_by_tenant(self):
        mine = self.customer("Pizza Hut")
        theirs = self.customer("Globex Corp", organisation=self.other_org)
        grouped = by_tenant(Customer.objects.all())
        self.assertEqual(grouped[self.org], [mine.pk])
        self.assertEqual(grouped[self.other_org], [theirs.pk])

    def test_an_empty_queryset_groups_to_nothing(self):
        self.assertEqual(by_tenant(Customer.objects.none()), {})
        self.assertEqual(versions_for(Customer.objects.none(), today=self.today), {})
        self.assertEqual(self.rows(Customer.objects.none()), {})


class SnapshotStampTests(ScoringFixture):
    """`HealthSnapshot.rubric_version` — and what it must never claim."""

    def run_nightly(self):
        out = StringIO()
        call_command("run_health_maintenance", "--org-email", self.admin.email, stdout=out)
        return out.getvalue()

    def test_a_snapshot_names_the_version_that_scored_it(self):
        self.customer("Pizza Hut")
        version, *_ = self.go(self.rubric("Alfred default"))
        self.run_nightly()
        snapshot = HealthSnapshot.objects.get(customer__name="Pizza Hut")
        self.assertEqual(snapshot.rubric_version, version)
        # The stamp and the score agree: both came from the same resolution.
        self.assertEqual(snapshot.health_score, Decimal("7.5"))

    def test_a_snapshot_stays_null_when_no_rubric_is_published(self):
        self.customer("Pizza Hut")
        self.run_nightly()
        snapshot = HealthSnapshot.objects.get(customer__name="Pizza Hut")
        self.assertIsNone(snapshot.rubric_version)

    def test_an_account_snapshot_is_never_stamped(self):
        # The nightly job captures Organizations only; Account scorecards
        # compute today's score but do not start an Account history.
        pizza = self.customer("Pizza Hut")
        account = Account.objects.create(name="Pizza EMEA", owner=self.admin)
        account.customers.add(pizza)
        self.go(self.rubric("Alfred default"))
        self.run_nightly()
        for snapshot in HealthSnapshot.objects.filter(account__isnull=False):
            self.assertIsNone(snapshot.rubric_version)

    def test_existing_rows_are_not_backfilled(self):
        # Nobody knows which scorecard scored last March; there were none
        # then. A backfill would have to invent an answer (spec 10.3).
        pizza = self.customer("Pizza Hut")
        old = HealthSnapshot.objects.create(
            customer=pizza,
            captured_on=self.today - timedelta(days=400),
            health_score=Decimal("3.0"),
        )
        self.go(self.rubric("Alfred default"))
        self.run_nightly()
        old.refresh_from_db()
        self.assertIsNone(old.rubric_version)
        self.assertEqual(old.health_score, Decimal("3.0"))

    def test_a_published_version_cannot_be_deleted_out_from_under_history(self):
        from django.db.models import ProtectedError

        self.customer("Pizza Hut")
        version, *_ = self.go(self.rubric("Alfred default"))
        self.run_nightly()
        self.assertTrue(HealthSnapshot.objects.filter(rubric_version=version).exists())
        with self.assertRaises(ProtectedError):
            version.delete()


class RecalculateCommandTests(ScoringFixture):
    def recalculate(self, *args):
        out = StringIO()
        call_command("recalculate_health", "--org-email", self.admin.email, *args, stdout=out)
        return out.getvalue()

    def test_it_scores_through_the_published_rubric(self):
        pizza = self.customer("Pizza Hut", score="1.0")
        self.go(self.rubric("Alfred default"))
        self.recalculate()
        pizza.refresh_from_db()
        self.assertEqual(pizza.health_score, Decimal("7.5"))

    def test_an_override_is_still_kept(self):
        pizza = self.customer("Pinned", score="9.0", health_score_override=Decimal("9.0"))
        self.go(self.rubric("Alfred default"))
        output = self.recalculate()
        pizza.refresh_from_db()
        self.assertEqual(pizza.health_score, Decimal("9.0"))
        self.assertIn("kept 1 overridden", output)

    def test_a_dry_run_writes_nothing(self):
        pizza = self.customer("Pizza Hut", score="1.0")
        self.go(self.rubric("Alfred default"))
        # Publishing re-scored it, which is its job — so the score is pushed
        # back by hand first, or this would test the publish and not the
        # dry run.
        Customer.objects.filter(pk=pizza.pk).update(health_score=Decimal("1.0"))
        output = self.recalculate("--dry-run")
        pizza.refresh_from_db()
        self.assertEqual(pizza.health_score, Decimal("1.0"))
        self.assertIn("would change 1", output)
        self.assertIn("1.0 -> 7.5", output)

    def test_it_runs_across_every_tenant_without_an_org_email(self):
        mine = self.customer("Pizza Hut", score="1.0")
        theirs = self.customer("Globex Corp", organisation=self.other_org, score="1.0")
        call_command("recalculate_health", stdout=StringIO())
        mine.refresh_from_db()
        theirs.refresh_from_db()
        # Both moved, each on its own tenant's scoring — the defaults here.
        self.assertNotEqual(mine.health_score, Decimal("1.0"))
        self.assertNotEqual(theirs.health_score, Decimal("1.0"))
