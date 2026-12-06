"""Unit tier: the pieces of the mobile backend that need no database
(mobile spec 2026-11-29, delivery 1): what a push says, what leaves the
company, and talking to Apple."""

from types import SimpleNamespace

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.test import SimpleTestCase, override_settings

from services.agents.prompt import OUTSIDE_RULES
from services.mobile import apns, feed, push

KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
).decode()
APPLE = {
    "APNS_KEY_ID": "KEY123",
    "APNS_TEAM_ID": "TEAM456",
    "APNS_AUTH_KEY": PEM,
    "APNS_TOPIC": "co.tryalfred.app",
    "APNS_WATCH_TOPIC": "",
}


def notification(message="Acme Corp needs attention: A critical ticket is open"):
    return SimpleNamespace(
        kind="recommendations_waiting", message=message, link="/work/mine?kind=suggestion"
    )


class PayloadTests(SimpleTestCase):
    def test_a_lock_screen_names_no_customer_unless_the_member_asked(self):
        quiet = push.payload_for(notification(), detail=False, ref="suggestion:12")
        self.assertEqual(
            quiet["aps"]["alert"], {"title": "Alfred", "body": "Something needs your decision."}
        )
        self.assertNotIn("Acme", str(quiet))
        loud = push.payload_for(notification(), detail=True, ref="suggestion:12")
        self.assertEqual(
            loud["aps"]["alert"]["body"], "Acme Corp needs attention: A critical ticket is open"
        )

    def test_one_decidable_item_puts_yes_and_no_on_the_push(self):
        with_ref = push.payload_for(notification(), detail=False, ref="suggestion:12")
        self.assertEqual(
            (with_ref["aps"]["category"], with_ref["ref"]), ("ALFRED_DECIDE", "suggestion:12")
        )
        without = push.payload_for(notification(), detail=False)
        self.assertEqual((without["aps"]["category"], without["ref"]), ("ALFRED_INFO", ""))
        self.assertEqual(without["aps"]["alert"]["body"], "There is something new for you.")

    def test_it_carries_where_to_open_and_groups_by_kind(self):
        payload = push.payload_for(notification(), detail=False)
        self.assertEqual(payload["link"], "/work/mine?kind=suggestion")
        self.assertEqual(payload["aps"]["thread-id"], "recommendations_waiting")

    def test_a_long_sentence_is_cut_to_fit(self):
        payload = push.payload_for(notification("x" * 400), detail=True)
        self.assertEqual(len(payload["aps"]["alert"]["body"]), 178)


class LeavingTests(SimpleTestCase):
    def step(self, kind):
        return SimpleNamespace(kind=kind)

    def test_what_reaches_outside_is_named_once_in_step_order(self):
        steps = [
            self.step(k) for k in ("note.create", "slack.reply", "mail.send_reply", "slack.reply")
        ]
        self.assertEqual(feed.leaving(steps), ["Reply in Slack", "Send an email reply"])

    def test_work_that_stays_inside_alfred_needs_no_confirmation(self):
        steps = [self.step(k) for k in ("note.create", "task.create", "record.lifecycle")]
        self.assertEqual(feed.leaving(steps), [])

    def test_every_kind_the_agents_treat_as_outside_is_guarded(self):
        """A new outside kind must be added to `LEAVES`, or one tap could send it."""
        self.assertLessEqual(set(OUTSIDE_RULES), feed.LEAVES)

    def test_a_ref_is_a_known_kind_and_a_number(self):
        self.assertEqual(feed.parse_ref("suggestion:12"), ("suggestion", 12))
        self.assertEqual(feed.parse_ref("bundle:7"), ("bundle", 7))
        for bad in ("", "task:1", "suggestion:", "suggestion:1;drop", "bundle:-1", None, "12"):
            self.assertIsNone(feed.parse_ref(bad), bad)


class FakeHttp:
    def __init__(self, status=200, body=None, error=None):
        self.status, self.body, self.error = status, body, error
        self.calls = []

    def post(self, url, json=None, headers=None):
        self.calls.append((url, json, headers))
        if self.error:
            raise self.error
        answer = SimpleNamespace(status_code=self.status)

        def read():
            if self.body is None:
                raise ValueError("no body")
            return self.body

        answer.json = read
        return answer


def device(platform="ios", environment="production"):
    return SimpleNamespace(platform=platform, environment=environment, token="a" * 64)


@override_settings(**APPLE)
class ApnsTests(SimpleTestCase):
    def setUp(self):
        apns._cached.update(token=None, at=0.0, key=None)

    def test_it_is_off_until_every_setting_is_there(self):
        self.assertTrue(apns.configured())
        with override_settings(APNS_AUTH_KEY=""):
            self.assertFalse(apns.configured())

    def test_the_provider_token_is_an_es256_jwt_apple_can_verify(self):
        token = apns.provider_token(now=1_800_000_000)
        self.assertEqual(
            jwt.get_unverified_header(token), {"alg": "ES256", "kid": "KEY123", "typ": "JWT"}
        )
        claims = jwt.decode(
            token, KEY.public_key(), algorithms=["ES256"], options={"verify_iat": False}
        )
        self.assertEqual(claims, {"iss": "TEAM456", "iat": 1_800_000_000})

    def test_it_is_reused_for_under_an_hour_then_made_again(self):
        first = apns.provider_token(now=1_800_000_000)
        self.assertEqual(apns.provider_token(now=1_800_000_000 + 49 * 60), first)
        self.assertNotEqual(apns.provider_token(now=1_800_000_000 + 51 * 60), first)

    def test_a_push_goes_to_apples_host_for_the_devices_environment(self):
        http = FakeHttp()
        outcome = apns.send(http, device(environment="sandbox"), {"aps": {}})
        self.assertEqual(outcome, (apns.SENT, ""))
        url, body, headers = http.calls[0]
        self.assertEqual(url, "https://api.sandbox.push.apple.com/3/device/" + "a" * 64)
        self.assertEqual(body, {"aps": {}})
        self.assertEqual(headers["apns-topic"], "co.tryalfred.app")
        self.assertEqual(headers["apns-push-type"], "alert")
        self.assertTrue(headers["authorization"].startswith("bearer "))
        apns.send(http, device(), {"aps": {}})
        self.assertTrue(http.calls[1][0].startswith("https://api.push.apple.com/3/device/"))

    def test_the_watch_app_has_its_own_topic_when_one_is_set(self):
        self.assertEqual(apns.topic_for("watchos"), "co.tryalfred.app")
        with override_settings(APNS_WATCH_TOPIC="co.tryalfred.app.watchkitapp"):
            self.assertEqual(apns.topic_for("watchos"), "co.tryalfred.app.watchkitapp")
            self.assertEqual(apns.topic_for("ios"), "co.tryalfred.app")

    def test_a_token_apple_says_is_gone_is_reported_gone(self):
        self.assertEqual(
            apns.send(FakeHttp(410, {"reason": "Unregistered"}), device(), {}),
            (apns.GONE_RESULT, "Unregistered"),
        )
        self.assertEqual(
            apns.send(FakeHttp(400, {"reason": "BadDeviceToken"}), device(), {}),
            (apns.GONE_RESULT, "BadDeviceToken"),
        )

    def test_any_other_refusal_or_no_answer_is_a_failure_logged_without_the_token(self):
        with self.assertLogs("services.mobile.apns", "WARNING") as logs:
            refused = apns.send(FakeHttp(429, {"reason": "TooManyRequests"}), device(), {})
            silent = apns.send(FakeHttp(error=TimeoutError("api.push.apple.com")), device(), {})
            garbled = apns.send(FakeHttp(500), device(), {})
        self.assertEqual(refused, (apns.FAILED, "TooManyRequests"))
        self.assertEqual((silent, garbled), ((apns.FAILED, ""), (apns.FAILED, "")))
        self.assertNotIn("a" * 64, "".join(logs.output))
