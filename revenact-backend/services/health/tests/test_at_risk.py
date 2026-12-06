"""Integration tier: `GET /health/at-risk/` (services/health/at_risk.py).
Ranked, with where each number came from; the tenant's model where there is
one and the stated-assumption estimate otherwise; only what the caller may
open."""

from datetime import date
from decimal import Decimal

from rest_framework.test import APITestCase

from services.accounts.models import Organisation, User
from services.customers.models import Account, Customer
from services.warehouse.models import ChurnPrediction

URL = "/api/v1/health/at-risk/"


class AtRiskTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = Organisation.objects.create(name="Acme Inc", currency="USD")
        cls.org.ensure_system_roles()
        cls.admin = User.objects.create_user(
            email="alice@acme.io", password="supersecret1", name="Alice Admin",
            organisation=cls.org, role=User.Role.ADMIN,
        )  # fmt: skip
        cls.csm = User.objects.create_user(
            email="carl@acme.io", password="supersecret1", name="Carl CSM",
            organisation=cls.org, role=User.Role.CSM,
        )  # fmt: skip
        other = Organisation.objects.create(name="Globex", currency="USD")
        Customer.objects.create(organisation=other, name="Not Ours", health_score=Decimal("1.0"))

        def customer(name, health, **fields):
            # Live, so the estimate reads health alone (onboarding adds to it).
            return Customer.objects.create(
                organisation=cls.org,
                name=name,
                health_score=Decimal(health),
                lifecycle_stage="live",
                **fields,
            )

        cls.poor = customer("Poor Co", "2.0", owner=cls.csm, renewal_date=date(2027, 1, 31))
        cls.average = customer("Average Co", "5.0", owner=cls.admin)
        cls.good = customer("Good Co", "9.0", owner=cls.admin)
        cls.churned = customer("Gone Co", "1.0", churn_date=date(2026, 6, 1))
        cls.archived = customer("Filed Co", "1.0", is_archived=True)

    def setUp(self):
        self.client.force_authenticate(self.admin)

    def names(self, **params):
        return [row["name"] for row in self.client.get(URL, params).data["results"]]

    def test_the_estimate_ranks_the_book_and_says_it_is_an_estimate(self):
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            (response.data["applies_to"], response.data["threshold"], response.data["count"]),
            ("organization", 0.25, 2),
        )
        first, second = response.data["results"]
        self.assertEqual(
            first,
            {
                "id": self.poor.pk,
                "name": "Poor Co",
                "probability": 0.5,
                "source": "estimate",
                "drivers": [{"label": "Poor health", "weight": 0.5}],
                "health_score": "2.0",
                "health_category": "poor",
                "renewal_date": "2027-01-31",
                "owner": {"id": self.csm.pk, "name": "Carl CSM"},
            },
        )
        self.assertEqual((second["name"], second["probability"]), ("Average Co", 0.25))

    def test_good_churned_and_archived_records_are_not_on_it(self):
        self.assertEqual(self.names(), ["Poor Co", "Average Co"])
        self.assertEqual(self.names(threshold=0), ["Poor Co", "Average Co", "Good Co"])

    def test_the_tenants_model_outranks_the_estimate_where_it_has_scored(self):
        ChurnPrediction.objects.create(
            organisation=self.org,
            customer=self.good,
            probability=Decimal("0.8100"),
            drivers=[
                {"feature": "days_since_contact", "attribution": 0.4},
                {"feature": "not_a_feature", "attribution": 0.9},
            ],
            as_of=date(2026, 11, 28),
            training_rows=40,
            churned_rows=12,
        )
        top = self.client.get(URL).data["results"][0]
        self.assertEqual(
            (top["name"], top["probability"], top["source"]), ("Good Co", 0.81, "model")
        )
        self.assertEqual(top["drivers"], [{"label": "Days since last contact", "weight": 0.4}])

    def test_a_member_sees_only_the_records_they_may_open(self):
        self.client.force_authenticate(self.csm)
        response = self.client.get(URL)
        self.assertEqual((response.data["count"], self.names()), (1, ["Poor Co"]))

    def test_the_limit_cuts_the_list_and_not_the_count(self):
        response = self.client.get(URL, {"limit": 1})
        self.assertEqual((response.data["count"], len(response.data["results"])), (2, 1))

    def test_accounts_are_ranked_on_the_estimate(self):
        emea = Account.objects.create(
            name="Poor EMEA", owner=self.admin, health_score=Decimal("3.0"), lifecycle_stage="live"
        )
        emea.customers.add(self.poor)
        response = self.client.get(URL, {"applies_to": "account"})
        self.assertEqual(response.status_code, 200, response.data)
        [row] = response.data["results"]
        self.assertEqual(
            (row["name"], row["source"], row["probability"]), ("Poor EMEA", "estimate", 0.5)
        )

    def test_bad_parameters_are_refused(self):
        for params in (
            {"applies_to": "ticket"},
            {"threshold": "high"},
            {"threshold": 2},
            {"limit": 0},
        ):
            self.assertEqual(self.client.get(URL, params).status_code, 400, params)

    def test_it_needs_authentication(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_the_cost_does_not_grow_with_the_book(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def cost():
            with CaptureQueriesContext(connection) as queries:
                self.client.get(URL, {"threshold": 0})
            return len(queries)

        cost()  # the first call also loads what a process caches
        before = cost()
        for n in range(5):
            Customer.objects.create(
                organisation=self.org,
                name=f"More {n}",
                health_score=Decimal("2.0"),
                owner=self.admin,
            )
        self.assertEqual(cost(), before)
