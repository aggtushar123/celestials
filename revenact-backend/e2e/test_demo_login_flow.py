"""End-to-end tier: real server, real HTTP. With demo seats configured, a
visitor lists the seats, signs in as the admin with one click, and uses the
session; someone not listed is refused."""

from django.test import LiveServerTestCase, override_settings

from e2e.http import http_get, http_post


@override_settings(DEMO_LOGIN_EMAILS=["alice@acme.io"])
class DemoLoginFlowTests(LiveServerTestCase):
    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def test_full_flow(self):
        status, body = http_post(
            self.api("/auth/signup/"),
            {
                "organisation_name": "Acme Inc",
                "name": "Alice Admin",
                "email": "alice@acme.io",
                "password": "supersecret1",
            },
        )
        self.assertEqual(status, 201, body)

        status, seats = http_get(self.api("/auth/demo-accounts/"))
        self.assertEqual(status, 200, seats)
        self.assertEqual([s["email"] for s in seats], ["alice@acme.io"])

        status, body = http_post(self.api("/auth/demo-login/"), {"email": "alice@acme.io"})
        self.assertEqual(status, 200, body)
        status, me = http_get(self.api("/auth/me/"), token=body["access"])
        self.assertEqual((status, me["email"]), (200, "alice@acme.io"))

        status, body = http_post(self.api("/auth/demo-login/"), {"email": "eve@acme.io"})
        self.assertEqual(status, 400, body)
