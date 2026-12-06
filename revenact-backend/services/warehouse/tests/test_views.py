"""Integration: GET /api/v1/churn-predictions/<customer_id>/."""

from datetime import date
from decimal import Decimal

from rest_framework.test import APITestCase

from services.accounts.models import Organisation, User
from services.customers.models import Customer
from services.warehouse.models import ChurnPrediction


class ChurnPredictionViewTests(APITestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Acme")
        mk = lambda email, org: User.objects.create_user(  # noqa: E731
            email=email, password="x", name=email, organisation=org, function=User.Function.CS
        )
        self.dana = mk("dana@acme.io", self.org)
        self.other_csm = mk("olga@acme.io", self.org)
        self.customer = Customer.objects.create(
            organisation=self.org, name="Globex", owner=self.dana
        )
        self.client.force_authenticate(self.dana)

    def url(self, customer):
        return f"/api/v1/churn-predictions/{customer.id}/"

    def test_no_prediction_yet_is_null_not_404(self):
        response = self.client.get(self.url(self.customer))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"customer_id": self.customer.id, "prediction": None})

    def test_returns_the_prediction_with_named_drivers(self):
        ChurnPrediction.objects.create(
            organisation=self.org,
            customer=self.customer,
            probability=Decimal("0.4231"),
            drivers=[{"feature": "tickets_90d", "attribution": 0.21}],
            as_of=date(2026, 11, 30),
            model_roc_auc=Decimal("0.8100"),
            training_rows=60,
            churned_rows=20,
        )
        body = self.client.get(self.url(self.customer)).json()["prediction"]
        self.assertEqual(body["probability"], 0.4231)
        self.assertEqual(body["as_of"], "2026-11-30")
        self.assertEqual(
            body["drivers"],
            [
                {
                    "feature": "tickets_90d",
                    "label": "Tickets in the last 90 days",
                    "attribution": 0.21,
                }
            ],
        )
        self.assertEqual(body["model"], {"roc_auc": 0.81, "training_rows": 60, "churned_rows": 20})
        self.assertIn("scored_at", body)

    def test_an_organization_the_caller_cannot_open_is_404(self):
        hidden = Customer.objects.create(organisation=self.org, name="Hidden", owner=self.other_csm)
        self.assertEqual(self.client.get(self.url(hidden)).status_code, 404)

    def test_another_tenants_organization_is_404(self):
        other = Organisation.objects.create(name="Other")
        theirs = Customer.objects.create(organisation=other, name="Initech")
        self.assertEqual(self.client.get(self.url(theirs)).status_code, 404)

    def test_requires_authentication(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.url(self.customer)).status_code, 401)
