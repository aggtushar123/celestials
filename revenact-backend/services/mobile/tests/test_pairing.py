"""Integration tier: signing a watch in from a phone (mobile spec AM-11).
A code is read off the phone and typed on the watch; it works once, for five
minutes, for whoever made it, and the server never stores it."""

from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APIClient

from core.models import AuditEvent
from services.mobile import pairing
from services.mobile.models import PairingCode
from services.work.tests.recommend_fixtures import RecommendFixture

PAIR = "/api/v1/mobile/pairing/"
CLAIM = "/api/v1/mobile/pairing/claim/"
FEED = "/api/v1/mobile/feed/"


class PairingTests(RecommendFixture):
    def code_for(self, user):
        response = self.post(user, PAIR)
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["code"]

    def claim(self, code):
        """As the watch: a client with no sign-in at all."""
        return APIClient().post(CLAIM, {"code": code}, format="json")

    def test_the_phone_gets_a_code_and_the_watch_signs_in_with_it(self):
        code = self.code_for(self.mona)
        self.assertRegex(code, r"^\d{8}$")
        response = self.claim(code)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["user"]["email"], "mona@acme.io")
        # The watch's own tokens work on the mobile routes.
        watch = APIClient()
        watch.credentials(HTTP_AUTHORIZATION=f"Bearer {response.data['access']}")
        self.assertEqual(watch.get(FEED).status_code, 200)

    def test_only_a_hash_of_the_code_is_kept_and_no_audit_row_names_it(self):
        code = self.code_for(self.mona)
        row = PairingCode.objects.get()
        self.assertNotIn(code, f"{row.code_hash}")
        self.assertEqual(len(row.code_hash), 64)
        self.claim(code)
        for event in AuditEvent.objects.filter(action__startswith="mobile.pairing"):
            self.assertNotIn(code, f"{event.metadata}{event.target_repr}")
        actions = list(
            AuditEvent.objects.filter(action__startswith="mobile.pairing")
            .order_by("id")
            .values_list("action", "outcome")
        )
        self.assertEqual(
            actions, [("mobile.pairing_created", "success"), ("mobile.pairing_claimed", "success")]
        )

    def test_a_code_works_once(self):
        code = self.code_for(self.mona)
        self.assertEqual(self.claim(code).status_code, 200)
        again = self.claim(code)
        self.assertEqual(again.status_code, 401)
        self.assertIn("wrong or has expired", again.data["detail"])

    def test_a_code_stops_working_after_five_minutes(self):
        code = self.code_for(self.mona)
        PairingCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.claim(code).status_code, 401)

    def test_asking_again_withdraws_the_last_code(self):
        first = self.code_for(self.mona)
        second = self.code_for(self.mona)
        self.assertEqual(self.claim(first).status_code, 401)
        self.assertEqual(self.claim(second).status_code, 200)

    def test_a_wrong_or_malformed_code_says_nothing_about_why(self):
        self.code_for(self.mona)
        for bad in ("00000000", "1234", "", "abcdefgh", None, "1" * 40):
            response = self.claim(bad)
            self.assertEqual(response.status_code, 401, bad)
            self.assertEqual(
                response.data,
                {"detail": "That code is wrong or has expired. Get a new one on your phone."},
            )
        failures = AuditEvent.objects.filter(action="mobile.pairing_claimed", outcome="failure")
        self.assertEqual(failures.count(), 6)

    def test_spaces_and_dashes_typed_on_a_wrist_are_forgiven(self):
        code = self.code_for(self.mona)
        self.assertEqual(self.claim(f"{code[:4]} {code[4:]}").status_code, 200)

    def test_a_deactivated_member_cannot_be_signed_in(self):
        code = self.code_for(self.mona)
        type(self.mona).objects.filter(pk=self.mona.pk).update(is_active=False)
        self.assertEqual(self.claim(code).status_code, 401)

    def test_making_a_code_needs_a_signed_in_member(self):
        self.assertEqual(APIClient().post(PAIR).status_code, 401)

    def test_the_watch_gets_no_more_than_the_phone_had(self):
        import jwt

        plain, _ = pairing.issue(self.mona, mfa=False)
        token = self.claim(plain).data["refresh"]
        self.assertNotIn("mfa", jwt.decode(token, options={"verify_signature": False}))
        strong, _ = pairing.issue(self.mona, mfa=True)
        token = self.claim(strong).data["refresh"]
        self.assertTrue(jwt.decode(token, options={"verify_signature": False})["mfa"])

    def test_old_codes_are_pruned(self):
        self.code_for(self.mona)
        self.assertEqual(pairing.prune(), 0)
        PairingCode.objects.update(expires_at=timezone.now() - timedelta(days=2))
        self.assertEqual(pairing.prune(), 1)
