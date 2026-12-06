"""End-to-end tier: real server, real HTTP, real test DB. An organisation
signs up and creates a customer; before the nightly warehouse run it has no
churn prediction; the run scores it (BigQuery scripted, everything else
real); the admin reads the prediction; another tenant cannot."""

from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import LiveServerTestCase, override_settings

from e2e.http import http_get, http_post
from services.warehouse.tests.test_sync import ScriptedClient


class ChurnPredictionFlowTests(LiveServerTestCase):
    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def signup(self, org, email):
        status, body = http_post(
            self.api("/auth/signup/"),
            {"organisation_name": org, "name": "Admin", "email": email, "password": "supersecret1"},
        )
        self.assertEqual(status, 201, body)
        return body["access"]

    def test_full_flow(self):
        token = self.signup("Acme Inc", "alice@acme.io")
        status, body = http_post(self.api("/customers/"), {"name": "Globex Corp"}, token=token)
        self.assertEqual(status, 201, body)
        customer_id = body["id"]

        status, body = http_get(self.api(f"/churn-predictions/{customer_id}/"), token=token)
        self.assertEqual((status, body["prediction"]), (200, None))

        client = ScriptedClient(
            predictions=[
                {
                    "customer_id": str(customer_id),
                    "as_of": "2026-11-30",
                    "probability": "0.37",
                    "drivers": '[{"feature":"days_since_contact","attribution":0.3}]',
                }
            ]
        )
        with (
            override_settings(WAREHOUSE_DATASET="wh", GOOGLE_CLOUD_PROJECT="p"),
            mock.patch(
                "services.warehouse.management.commands.sync_warehouse.Client", return_value=client
            ),
        ):
            call_command("sync_warehouse", stdout=StringIO())

        status, body = http_get(self.api(f"/churn-predictions/{customer_id}/"), token=token)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["prediction"]["probability"], 0.37)
        self.assertEqual(body["prediction"]["drivers"][0]["label"], "Days since last contact")

        intruder = self.signup("Other Inc", "eve@other.io")
        status, _ = http_get(self.api(f"/churn-predictions/{customer_id}/"), token=intruder)
        self.assertEqual(status, 404)
