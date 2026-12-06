"""Unit tier: the model and serializer rules, no HTTP."""

from django.db import IntegrityError
from django.test import TestCase

from services.waitlist.models import WaitlistFeedback, WaitlistSignup
from services.waitlist.serializers import JoinSerializer, WaitlistFeedbackSerializer
from services.waitlist.tokens import MAX_TOKEN_LENGTH, hash_token, new_token


class TokenTests(TestCase):
    def test_a_token_is_fresh_every_time_and_fits_the_column(self):
        first, second = new_token(), new_token()
        self.assertNotEqual(first, second)
        self.assertLess(len(first), MAX_TOKEN_LENGTH)
        self.assertEqual(len(hash_token(first)), 64)
        self.assertEqual(hash_token(first), hash_token(first))
        self.assertNotEqual(hash_token(first), hash_token(second))


class SignupTests(TestCase):
    def test_one_row_per_address(self):
        WaitlistSignup.objects.create(email="a@x.io", token_hash=hash_token(new_token()))
        with self.assertRaises(IntegrityError):
            WaitlistSignup.objects.create(email="a@x.io", token_hash=hash_token(new_token()))

    def test_the_join_serializer_folds_case_and_trims(self):
        serializer = JoinSerializer(data={"email": "  Tushar@Example.IO "})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["email"], "tushar@example.io")
        # the optional fields default rather than being absent
        self.assertEqual(serializer.validated_data["name"], "")
        self.assertEqual(serializer.validated_data["landing_path"], "")

    def test_a_bad_address_is_refused(self):
        self.assertFalse(JoinSerializer(data={"email": "not-an-address"}).is_valid())


class FeedbackSerializerTests(TestCase):
    def test_one_answer_is_enough(self):
        serializer = WaitlistFeedbackSerializer(data={"missing": "Nothing about pricing."})
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_an_empty_answer_is_refused(self):
        serializer = WaitlistFeedbackSerializer(data={"liked": "", "tools": []})
        self.assertFalse(serializer.is_valid())
        self.assertIn("Answer at least one question.", str(serializer.errors))

    def test_tools_are_deduplicated_and_sorted(self):
        serializer = WaitlistFeedbackSerializer(data={"tools": ["jira", "slack", "jira"]})
        self.assertTrue(serializer.is_valid(), serializer.errors)
        self.assertEqual(serializer.validated_data["tools"], ["jira", "slack"])

    def test_an_unknown_tool_is_refused(self):
        serializer = WaitlistFeedbackSerializer(data={"tools": ["slack", "carrier-pigeon"]})
        self.assertFalse(serializer.is_valid())
        self.assertIn("tools", serializer.errors)

    def test_an_unknown_role_is_refused(self):
        self.assertFalse(WaitlistFeedbackSerializer(data={"role": "wizard"}).is_valid())

    def test_feedback_is_append_only_so_a_second_answer_is_a_second_row(self):
        signup = WaitlistSignup.objects.create(email="a@x.io", token_hash=hash_token(new_token()))
        WaitlistFeedback.objects.create(signup=signup, liked="the shortlist")
        WaitlistFeedback.objects.create(signup=signup, liked="actually, the deck")
        self.assertEqual(signup.feedback.count(), 2)
        # newest first, per Meta.ordering
        self.assertEqual(signup.feedback.first().liked, "actually, the deck")
