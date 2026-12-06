"""What the rubric changes about responses that already existed.

Three additions, each small and each easy to get wrong:

* `health_rubric` on a customer — which scorecard produced the number, so
  "why is this 6.4" has an answer naming something the reader can open. Null
  for a tenant with no published scorecard, and null for a human's override,
  which are different reasons for the same null.
* `rubric_version` on a snapshot, so the trend chart can mark where the
  scorecard changed and a step in the line is explained rather than
  investigated.
* component labels from the **frozen** version, so renaming or retiring a
  catalogue entry never rewrites what an old version said it measured.

And one thing that must *not* change: the page cost. Resolving per row would
make a page of 25 pay for 25 resolutions to render one column, so the view
attaches them for the whole page and a test holds the count flat as the page
grows.
"""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone
from rest_framework.test import APITestCase

from services.accounts.models import Organisation, User
from services.customers.models import Customer, HealthSnapshot
from services.health.models import Rubric, RubricComponent
from services.health.publish import publish


class ResponseFixture(APITestCase):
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

    def setUp(self):
        self.client.force_authenticate(self.admin)

    def customer(self, name="Pizza Hut", *, pulse=4, score="5.0", **extra):
        return Customer.objects.create(
            organisation=self.org,
            name=name,
            owner=self.admin,
            health_score=Decimal(score),
            ai_pulse_value=pulse,
            **extra,
        )

    def rubric(self, name="Alfred default", *, components=(("ai_pulse", "2.0"),), **extra):
        extra.setdefault("applies_to", Rubric.AppliesTo.ORGANIZATION)
        rubric = Rubric.objects.create(organisation=self.org, name=name, **extra)
        for position, (key, weight) in enumerate(components):
            RubricComponent.objects.create(
                rubric=rubric, key=key, weight=Decimal(weight), position=position
            )
        return rubric

    def publish(self, rubric):
        version, *_ = publish(rubric, actor=self.admin, today=self.today)
        return version

    def detail(self, customer):
        return self.client.get(f"/api/v1/customers/{customer.pk}/").data


class HealthRubricFieldTests(ResponseFixture):
    def test_it_names_the_scorecard_that_produced_the_score(self):
        customer = self.customer()
        rubric = self.rubric("House rules")
        version = self.publish(rubric)
        self.assertEqual(
            self.detail(customer)["health_rubric"],
            {"id": rubric.pk, "name": "House rules", "version": version.number},
        )

    def test_it_is_null_when_the_tenant_has_published_nothing(self):
        # The shipped defaults scored it, and naming a scorecard that does not
        # exist would be worse than saying nothing.
        customer = self.customer()
        self.assertIsNone(self.detail(customer)["health_rubric"])

    def test_a_draft_does_not_count_as_published(self):
        customer = self.customer()
        self.rubric()
        self.assertIsNone(self.detail(customer)["health_rubric"])

    def test_it_is_null_for_an_overridden_score(self):
        # A different reason for the same null: no scorecard produced this
        # number, a person did.
        customer = self.customer(health_score_override=Decimal("9.0"))
        self.publish(self.rubric())
        self.assertIsNone(self.detail(customer)["health_rubric"])

    def test_it_follows_the_version_through_a_republish(self):
        customer = self.customer()
        rubric = self.rubric()
        self.publish(rubric)
        rubric.components.update(weight=Decimal("3.0"))
        second = self.publish(rubric)
        self.assertEqual(self.detail(customer)["health_rubric"]["version"], second.number)
        self.assertEqual(second.number, 2)

    def test_it_appears_on_the_list_as_well_as_the_detail(self):
        self.customer()
        rubric = self.rubric("House rules")
        self.publish(rubric)
        row = self.client.get("/api/v1/customers/").data["results"][0]
        self.assertEqual(row["health_rubric"]["name"], "House rules")

    def test_the_breakdown_is_the_tenants_own_components(self):
        customer = self.customer()
        self.publish(self.rubric(components=(("ai_pulse", "2.0"), ("nps", "1.0"))))
        keys = [row["key"] for row in self.detail(customer)["health_breakdown"]]
        self.assertEqual(keys, ["ai_pulse", "nps"])

    def test_a_breakdown_row_carries_imputed(self):
        customer = self.customer(pulse=None)
        rubric = self.rubric(components=())
        RubricComponent.objects.create(
            rubric=rubric, key="ai_pulse", weight=Decimal("2.0"), when_missing="zero"
        )
        self.publish(rubric)
        row = self.detail(customer)["health_breakdown"][0]
        self.assertTrue(row["imputed"])
        self.assertTrue(row["available"])
        self.assertEqual(row["ratio"], 0.0)


class FrozenLabelTests(ResponseFixture):
    """A published version remembers what its components were called."""

    def test_the_label_comes_from_the_frozen_version(self):
        customer = self.customer()
        version = self.publish(self.rubric())
        frozen = version.components.get()
        self.assertEqual(frozen.label, "AI Pulse")
        self.assertEqual(self.detail(customer)["health_breakdown"][0]["label"], "AI Pulse")

    def test_a_renamed_catalogue_entry_does_not_rewrite_history(self):
        from unittest.mock import patch

        from services.health import catalogue

        customer = self.customer()
        self.publish(self.rubric())
        renamed = catalogue.CatalogueEntry(
            **{**catalogue.BY_KEY["ai_pulse"].__dict__, "label": "Model Pulse"}
        )
        with patch.dict(catalogue.BY_KEY, {"ai_pulse": renamed}):
            # The catalogue now says "Model Pulse"; the published version still
            # says what it said when it was published.
            self.assertEqual(self.detail(customer)["health_breakdown"][0]["label"], "AI Pulse")

    def test_a_retired_entry_keeps_its_name_in_history(self):
        from unittest.mock import patch

        from services.health import catalogue

        customer = self.customer()
        self.publish(self.rubric())
        without = {key: entry for key, entry in catalogue.BY_KEY.items() if key != "ai_pulse"}
        with patch.object(catalogue, "BY_KEY", without):
            row = self.detail(customer)["health_breakdown"][0]
            # Readable, not a raw key — which is the whole reason the label is
            # frozen rather than looked up.
            self.assertEqual(row["label"], "AI Pulse")
            self.assertIsNone(row["ratio"])

    def test_a_working_row_tracks_todays_wording_instead(self):
        # Not frozen: this one is being edited now and should read in the
        # catalogue's current words.
        rubric = self.rubric()
        row = self.client.get(f"/api/v1/health/rubrics/{rubric.pk}/").data["components"][0]
        self.assertEqual(row["label"], "AI Pulse")


class SnapshotResponseTests(ResponseFixture):
    def history_of(self, customer):
        rows = self.client.get("/api/v1/customers/health/").data["results"]
        return next(row for row in rows if row["id"] == customer.pk)["history"]

    def snapshot(self, customer, *, days_ago, score="5.0", version=None):
        return HealthSnapshot.objects.create(
            customer=customer,
            captured_on=self.today - timedelta(days=days_ago),
            health_score=Decimal(score),
            rubric_version=version,
        )

    def test_a_snapshot_names_its_version_number(self):
        customer = self.customer()
        version = self.publish(self.rubric())
        self.snapshot(customer, days_ago=1, version=version)
        self.assertEqual(self.history_of(customer)[0]["rubric_version"], version.number)

    def test_a_pre_feature_snapshot_says_null(self):
        customer = self.customer()
        self.snapshot(customer, days_ago=1)
        self.assertIsNone(self.history_of(customer)[0]["rubric_version"])

    def test_the_marker_is_the_number_not_the_row_id(self):
        # The chart only needs to know *where* the scorecard changed, and a
        # primary key would leak a different thing and read as noise.
        customer = self.customer()
        rubric = self.rubric()
        self.publish(rubric)
        rubric.components.update(weight=Decimal("3.0"))
        second = self.publish(rubric)
        self.snapshot(customer, days_ago=1, version=second)
        row = self.history_of(customer)[0]
        self.assertEqual(row["rubric_version"], 2)
        self.assertNotEqual(row["rubric_version"], second.pk)


class PageCostTests(ResponseFixture):
    """Resolution is per page, never per row.

    Counted by table rather than in total, deliberately. The customers list has
    a **pre-existing** N+1 that has nothing to do with scorecards: four queries
    per row against `accounts_user`, `accounts_role`, `accounts_organisation`
    and `identity_organizationmembership`, from the serializer reading each
    row's owner and organisation on a queryset with no `select_related`. It was
    measured before and after this feature and is identical either way.

    Asserting a flat *total* would therefore fail for a reason this feature did
    not cause, and would have to be weakened to something meaningless to pass.
    Asserting that the scorecard tables stay flat tests exactly the claim this
    feature makes, and keeps failing if that claim stops being true.
    """

    HEALTH_TABLES = ("health_rubric", "health_rubricversion", "health_rubricversioncomponent")

    def rubric_queries(self, url="/api/v1/customers/"):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as captured:
            self.client.get(url)
        return [
            query["sql"]
            for query in captured.captured_queries
            if any(table in query["sql"] for table in self.HEALTH_TABLES)
        ]

    def test_resolving_does_not_grow_with_the_page(self):
        self.customer("First")
        self.publish(self.rubric())
        self.rubric_queries()  # warm the memoised capability lookup
        baseline = len(self.rubric_queries())
        self.assertGreater(baseline, 0, "the page is not resolving rubrics at all")
        for index in range(20):
            self.customer(f"Filler {index}")
        self.assertEqual(len(self.rubric_queries()), baseline, "rubrics are resolving row by row")

    def test_the_frozen_components_are_read_once_not_per_row(self):
        # `health_breakdown` walks `version.components`; without a prefetch
        # that is one query per record, which is how this started.
        self.customer("First")
        self.publish(self.rubric())
        self.rubric_queries()
        for index in range(20):
            self.customer(f"Filler {index}")
        component_reads = [
            sql for sql in self.rubric_queries() if "health_rubricversioncomponent" in sql
        ]
        self.assertLessEqual(len(component_reads), 1)

    def test_a_tenant_with_no_rubric_does_not_pay_per_row_either(self):
        self.customer("First")
        self.rubric_queries()
        baseline = len(self.rubric_queries())
        for index in range(20):
            self.customer(f"Filler {index}")
        self.assertEqual(len(self.rubric_queries()), baseline)
