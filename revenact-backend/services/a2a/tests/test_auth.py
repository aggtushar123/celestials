"""Unit tier: whose token is this, from Google's own account of it."""

from django.test import SimpleTestCase, override_settings

from services.a2a.auth import _email_of, seat_of

OURS = "alfred-client.apps.googleusercontent.com"
GOOD = {"aud": OURS, "email": "Carl@Acme.io", "email_verified": "true", "expires_in": "3000"}


@override_settings(A2A_OAUTH_CLIENT_IDS=[OURS])
class EmailOfTests(SimpleTestCase):
    def test_a_token_made_for_alfred_names_its_person(self):
        self.assertEqual(_email_of(GOOD), "carl@acme.io")

    def test_a_token_made_for_another_app_is_nobody(self):
        self.assertEqual(_email_of({**GOOD, "aud": "other.apps.googleusercontent.com"}), "")
        self.assertEqual(_email_of({**GOOD, "aud": None}), "")

    def test_an_unverified_email_is_nobody(self):
        self.assertEqual(_email_of({**GOOD, "email_verified": "false"}), "")
        self.assertEqual(_email_of({k: v for k, v in GOOD.items() if k != "email_verified"}), "")

    def test_an_expired_or_odd_token_is_nobody(self):
        self.assertEqual(_email_of({**GOOD, "expires_in": "0"}), "")
        self.assertEqual(_email_of({**GOOD, "expires_in": "soon"}), "")
        self.assertEqual(_email_of(None), "")
        self.assertEqual(_email_of({k: v for k, v in GOOD.items() if k != "email"}), "")

    @override_settings(A2A_OAUTH_CLIENT_IDS=[])
    def test_with_no_client_configured_every_token_is_nobody(self):
        self.assertEqual(_email_of(GOOD), "")
        self.assertEqual(_email_of({**GOOD, "aud": ""}), "")


class SeatOfTests(SimpleTestCase):
    def test_without_seats_a_google_account_is_itself(self):
        self.assertEqual(seat_of("carl@gmail.com"), "carl@gmail.com")

    @override_settings(A2A_SEATS=["Carl@Gmail.com = Carl@Acme.io", "broken", "dana@gmail.com="])
    def test_a_seat_names_the_alfred_user_and_odd_pairs_are_ignored(self):
        self.assertEqual(seat_of("carl@gmail.com"), "carl@acme.io")
        self.assertEqual(seat_of("dana@gmail.com"), "dana@gmail.com")
        self.assertEqual(seat_of("broken"), "broken")
