"""End-to-end tier: real server, real HTTP, real test DB.

Carl signs in and his app asks whether to offer the microphone. Voice is off
for a deployment until it is switched on, and the answer needs a signed-in
person. The spoken session itself is a WebSocket to Google's Live API, which
this tier does not open: it is covered with a scripted Live session in
services/voice/tests."""

from django.test import LiveServerTestCase, override_settings

from e2e.http import http_get, http_post
from services.accounts.models import Organisation, User


class VoiceFlowTests(LiveServerTestCase):
    def setUp(self):
        org = Organisation.objects.create(name="Acme Inc")
        User.objects.create_user(
            email="carl@acme.io", password="supersecret1", name="Carl CSM", organisation=org
        )

    def api(self, path):
        return f"{self.live_server_url}/api/v1{path}"

    def test_the_app_learns_whether_to_offer_the_microphone(self):
        status, _ = http_get(self.api("/voice/"))
        self.assertEqual(status, 401)
        status, body = http_post(
            self.api("/auth/login/"), {"email": "carl@acme.io", "password": "supersecret1"}
        )
        self.assertEqual(status, 200, body)
        carl = body["access"]
        status, body = http_get(self.api("/voice/"), carl)
        self.assertEqual((status, body["enabled"]), (200, False))
        with override_settings(VOICE_ENABLED=True, VOICE_MAX_SECONDS=300):
            status, body = http_get(self.api("/voice/"), carl)
        self.assertEqual(
            body,
            {
                "enabled": True,
                "path": "/ws/voice/",
                "input_rate": 16000,
                "output_rate": 24000,
                "max_seconds": 300,
            },
        )
