"""One-click demo seats: off unless configured, only the listed people."""

from django.test import SimpleTestCase, override_settings
from rest_framework.test import APITestCase

from core.models import AuditEvent
from services.accounts.demo_login import demo_emails
from services.accounts.models import Organisation, User

SEATS = ["tushar@tryalfred.test", "Jesh@TryAlfred.test", "ghost@tryalfred.test"]


class DemoEmailsTests(SimpleTestCase):
    @override_settings(DEMO_LOGIN_EMAILS=[" A@x.io ", "", "b@x.io"])
    def test_trims_lowercases_and_drops_blanks(self):
        self.assertEqual(demo_emails(), ["a@x.io", "b@x.io"])

    @override_settings(DEMO_LOGIN_EMAILS=[])
    def test_empty_by_default(self):
        self.assertEqual(demo_emails(), [])


class DemoLoginViewTests(APITestCase):
    def setUp(self):
        self.org = Organisation.objects.create(name="Alfred")
        self.org.ensure_system_roles()
        admin = self.org.roles.get(slug="admin")
        csm = self.org.roles.get(slug="csm")
        self.tushar = User.objects.create_user(
            email="tushar@tryalfred.test",
            password="x" * 14,
            name="Tushar",
            organisation=self.org,
            role=admin,
        )
        self.jesh = User.objects.create_user(
            email="jesh@tryalfred.test",
            password="x" * 14,
            name="Jesh",
            organisation=self.org,
            role=csm,
        )
        self.other = User.objects.create_user(
            email="other@tryalfred.test",
            password="x" * 14,
            name="Other",
            organisation=self.org,
            role=csm,
        )

    def test_off_by_default_both_endpoints_404(self):
        self.assertEqual(self.client.get("/api/v1/auth/demo-accounts/").status_code, 404)
        response = self.client.post("/api/v1/auth/demo-login/", {"email": self.tushar.email})
        self.assertEqual(response.status_code, 404)

    @override_settings(DEMO_LOGIN_EMAILS=SEATS)
    def test_lists_the_configured_seats_in_order_skipping_unknown_people(self):
        response = self.client.get("/api/v1/auth/demo-accounts/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            [
                {"email": "tushar@tryalfred.test", "name": "Tushar", "role": "Admin"},
                {"email": "jesh@tryalfred.test", "name": "Jesh", "role": "CSM"},
            ],
        )

    @override_settings(DEMO_LOGIN_EMAILS=SEATS)
    def test_a_seat_signs_in_without_a_password_and_is_audited(self):
        response = self.client.post("/api/v1/auth/demo-login/", {"email": "TUSHAR@tryalfred.test"})
        self.assertEqual(response.status_code, 200, response.data)
        body = response.json()
        self.assertEqual(body["user"]["email"], "tushar@tryalfred.test")
        self.assertTrue(body["access"] and body["refresh"])

        me = self.client.get("/api/v1/auth/me/", HTTP_AUTHORIZATION=f"Bearer {body['access']}")
        self.assertEqual(me.status_code, 200)
        self.assertTrue(
            AuditEvent.objects.filter(action="auth.demo_login", actor=self.tushar).exists()
        )

    @override_settings(DEMO_LOGIN_EMAILS=SEATS)
    def test_anyone_not_listed_is_refused(self):
        response = self.client.post("/api/v1/auth/demo-login/", {"email": self.other.email})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "NOT_A_DEMO_SEAT")
        self.assertNotIn("access", response.json())

    @override_settings(DEMO_LOGIN_EMAILS=SEATS)
    def test_a_deactivated_seat_is_neither_listed_nor_signed_in(self):
        self.jesh.is_active = False
        self.jesh.save(update_fields=["is_active"])
        emails = [s["email"] for s in self.client.get("/api/v1/auth/demo-accounts/").json()]
        self.assertEqual(emails, ["tushar@tryalfred.test"])
        response = self.client.post("/api/v1/auth/demo-login/", {"email": self.jesh.email})
        self.assertEqual(response.status_code, 400)

    @override_settings(DEMO_LOGIN_EMAILS=SEATS)
    def test_a_suspended_organisation_offers_no_seats(self):
        self.org.status = Organisation.Status.SUSPENDED
        self.org.save(update_fields=["status"])
        self.assertEqual(self.client.get("/api/v1/auth/demo-accounts/").json(), [])
