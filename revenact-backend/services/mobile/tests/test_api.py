"""Integration tier: the mobile routes through the real stack (mobile spec
2026-11-29, delivery 1). A device registers and moves with whoever signs
in; the compact feed is what the reader may decide; Yes and No do what the
web's own routes do; and a push is the notification the member already
gets, saying nothing on a lock screen unless they asked."""

from unittest.mock import patch

from django.test import override_settings

from core.models import AuditEvent
from services.customers.models import Task
from services.mobile import apns, push
from services.mobile.models import Device, MobileSettings
from services.notifications.models import Notification
from services.notifications.realtime import notify
from services.work.models import Recommendation
from services.work.tests.recommend_fixtures import RecommendFixture

DEVICES = "/api/v1/mobile/devices/"
UNREGISTER = "/api/v1/mobile/devices/unregister/"
SETTINGS = "/api/v1/mobile/settings/"
FEED = "/api/v1/mobile/feed/"
DECIDE = "/api/v1/mobile/decide/"
TOKEN = "a1b2c3d4" * 8
APPLE = {
    "APNS_KEY_ID": "KEY123",
    "APNS_TEAM_ID": "TEAM456",
    "APNS_AUTH_KEY": "not-read-in-these-tests",
    "APNS_TOPIC": "co.tryalfred.app",
}


class DeviceTests(RecommendFixture):
    def register(self, user, **fields):
        body = {"token": TOKEN, "platform": "ios", **fields}
        return self.post(user, DEVICES, body)

    def test_a_device_registers_and_the_answer_never_echoes_its_token(self):
        response = self.register(self.mona, environment="sandbox", app_version="1.0.0")
        self.assertEqual(response.status_code, 201, response.data)
        device = Device.objects.get()
        self.assertEqual(
            response.data,
            {
                "id": device.pk,
                "platform": "ios",
                "environment": "sandbox",
                "app_version": "1.0.0",
                "push_ready": False,
            },
        )
        self.assertEqual((device.user, device.token), (self.mona, TOKEN))
        event = AuditEvent.objects.get(action="mobile.device_registered")
        self.assertEqual(event.metadata, {"platform": "ios"})
        self.assertNotIn(TOKEN, f"{event.target_repr}{event.metadata}")

    def test_registering_again_refreshes_it_and_is_not_a_second_device(self):
        self.register(self.mona)
        Device.objects.update(disabled_reason="Unregistered", disabled_at="2026-11-01T00:00:00Z")
        again = self.register(self.mona, app_version="1.1.0")
        self.assertEqual(again.status_code, 200)
        device = Device.objects.get()
        self.assertEqual((device.app_version, device.disabled_at), ("1.1.0", None))
        self.assertEqual(AuditEvent.objects.filter(action="mobile.device_registered").count(), 1)

    def test_a_phone_that_changes_hands_stops_being_the_first_persons(self):
        self.register(self.mona)
        self.register(self.csm)
        self.assertEqual(Device.objects.get().user, self.csm)

    def test_signing_out_unregisters_only_your_own(self):
        self.register(self.mona)
        self.assertEqual(self.post(self.csm, UNREGISTER, {"token": TOKEN}).status_code, 204)
        self.assertTrue(Device.objects.exists())
        self.assertEqual(self.post(self.mona, UNREGISTER, {"token": TOKEN}).status_code, 204)
        self.assertFalse(Device.objects.exists())
        self.assertEqual(self.post(self.mona, UNREGISTER, {"token": "unknown"}).status_code, 204)

    def test_a_bad_token_or_platform_is_refused(self):
        self.assertEqual(self.register(self.mona, token="short").status_code, 400)
        self.assertEqual(self.register(self.mona, token="has spaces " * 4).status_code, 400)
        self.assertEqual(self.register(self.mona, platform="blackberry").status_code, 400)
        self.assertFalse(Device.objects.exists())

    def test_it_needs_a_signed_in_member(self):
        self.assertEqual(
            self.client.post(DEVICES, {"token": TOKEN, "platform": "ios"}).status_code, 401
        )
        self.assertEqual(self.client.get(FEED).status_code, 401)
        self.assertEqual(self.client.post(DECIDE, {}).status_code, 401)


class SettingsTests(RecommendFixture):
    def test_lock_screen_detail_is_off_until_the_member_turns_it_on(self):
        self.assertEqual(self.ok(self.mona, SETTINGS), {"lock_screen_detail": False})
        changed = self.patch(self.mona, SETTINGS, {"lock_screen_detail": True})
        self.assertEqual((changed.status_code, changed.data), (200, {"lock_screen_detail": True}))
        self.assertEqual(self.ok(self.csm, SETTINGS), {"lock_screen_detail": False})
        self.assertEqual(
            self.patch(self.mona, SETTINGS, {"lock_screen_detail": "yes"}).status_code, 400
        )


class FeedAndDecideTests(RecommendFixture):
    def setUp(self):
        self.rec = self.make_rec(
            "health_drop",
            on=self.pizza,
            recipient=self.mona,
            suggested=self.csm,
            title="Pizza Hut needs attention",
            facts=("A critical ticket is open", "Health fell from 8.0 to 6.0", "A third reason"),
        )
        self.ref = f"suggestion:{self.rec.pk}"

    def decide(self, user, answer, ref=None, **extra):
        return self.post(user, DECIDE, {"ref": ref or self.ref, "answer": answer, **extra})

    def test_the_feed_is_what_the_reader_can_answer_with_what_yes_and_no_do(self):
        feed = self.ok(self.mona, FEED)
        self.assertEqual(feed["count"], 1)
        [item] = feed["items"]
        self.assertEqual(
            {key: item[key] for key in ("ref", "kind", "title", "reasons", "yes", "no", "confirm")},
            {
                "ref": self.ref,
                "kind": "suggestion",
                "title": "Pizza Hut needs attention",
                "reasons": ["A critical ticket is open", "Health fell from 8.0 to 6.0"],
                "yes": "Assign it",
                "no": "Dismiss",
                "confirm": [],
            },
        )
        self.assertEqual(
            item["record"], {"type": "customer", "id": self.pizza.pk, "name": "Pizza Hut"}
        )

    def test_someone_else_sees_none_of_it(self):
        feed = self.ok(self.other, FEED)
        self.assertEqual((feed["count"], feed["items"]), (0, []))

    def test_yes_makes_the_suggested_persons_task_with_the_defaults(self):
        response = self.decide(self.mona, "yes")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(
            response.data, {"ref": self.ref, "status": "done", "summary": "Assigned to Carl CSM"}
        )
        self.rec.refresh_from_db()
        task = Task.objects.get(pk=self.rec.task_id)
        self.assertEqual(
            (self.rec.status, task.assignee, task.title), ("assigned", self.csm, self.rec.title)
        )
        self.assertEqual(task.priority, "high")
        event = AuditEvent.objects.get(action="work.recommendation_assign")
        self.assertEqual(event.metadata["via"], "mobile")
        self.assertEqual(self.ok(self.mona, FEED)["items"], [])

    def test_with_nobody_suggested_yes_takes_it_yourself(self):
        Recommendation.objects.filter(pk=self.rec.pk).update(suggested_assignee=None)
        self.assertEqual(self.decide(self.mona, "yes").data["summary"], "Assigned to Mona Manager")

    def test_no_dismisses_it_as_not_relevant(self):
        response = self.decide(self.mona, "no")
        self.assertEqual((response.status_code, response.data["summary"]), (200, "Dismissed"))
        self.rec.refresh_from_db()
        self.assertEqual((self.rec.status, self.rec.dismiss_reason), ("dismissed", "not_relevant"))
        event = AuditEvent.objects.get(action="work.recommendation_dismiss")
        self.assertEqual(
            (event.metadata["via"], event.metadata["reason"]), ("mobile", "not_relevant")
        )

    def test_a_second_answer_says_it_was_already_decided(self):
        self.decide(self.mona, "yes")
        again = self.decide(self.mona, "no")
        self.assertEqual((again.status_code, again.data["status"]), (200, "already_decided"))
        self.assertEqual(Task.objects.filter(recommendation=self.rec).count(), 1)

    def test_one_you_cannot_open_is_missing_and_one_you_cannot_decide_is_refused(self):
        self.assertEqual(self.decide(self.stranger, "yes").status_code, 404)
        self.assertEqual(self.decide(self.other, "yes").status_code, 404)
        # Carl can open Pizza Hut but the item waits in Mona's queue.
        self.assertEqual(self.decide(self.csm, "yes").status_code, 403)
        self.rec.refresh_from_db()
        self.assertEqual(self.rec.status, "open")

    def test_a_bad_ref_or_answer_is_refused(self):
        self.assertEqual(self.decide(self.mona, "yes", ref="task:1").status_code, 404)
        self.assertEqual(self.decide(self.mona, "yes", ref="suggestion:999999").status_code, 404)
        self.assertEqual(self.decide(self.mona, "maybe").status_code, 400)


@override_settings(**APPLE)
class PushTests(RecommendFixture):
    def setUp(self):
        self.device = Device.objects.create(user=self.mona, platform="ios", token=TOKEN)
        patcher = patch.object(apns, "send", return_value=(apns.SENT, ""))
        self.send = patcher.start()
        self.addCleanup(patcher.stop)

    def tell(self, user=None, kind=Notification.Kind.RECOMMENDATIONS_WAITING, **extra):
        with self.captureOnCommitCallbacks(execute=True):
            return notify(
                recipient=user or self.mona,
                actor=None,
                kind=kind,
                message="Pizza Hut needs attention: A critical ticket is open",
                link="/work/mine?kind=suggestion",
                **extra,
            )

    def sent(self):
        return [call.args[2] for call in self.send.call_args_list]

    def test_a_work_notification_is_pushed_and_says_nothing_about_the_customer(self):
        self.tell(mobile={"ref": "suggestion:5"})
        [payload] = self.sent()
        self.assertEqual(payload["aps"]["alert"]["body"], "Something needs your decision.")
        self.assertEqual(
            (payload["ref"], payload["aps"]["category"]), ("suggestion:5", "ALFRED_DECIDE")
        )
        self.assertEqual(self.send.call_args.args[1], self.device)
        self.assertNotIn("Pizza", str(payload))

    def test_with_lock_screen_detail_on_it_is_the_notifications_own_sentence(self):
        MobileSettings.objects.create(user=self.mona, lock_screen_detail=True)
        self.tell()
        self.assertEqual(
            self.sent()[0]["aps"]["alert"]["body"],
            "Pizza Hut needs attention: A critical ticket is open",
        )

    def test_only_the_recipients_live_apple_devices_get_it(self):
        Device.objects.create(user=self.csm, platform="ios", token="b" * 64)
        Device.objects.create(user=self.mona, platform="android", token="c" * 64)
        Device.objects.create(
            user=self.mona, platform="watchos", token="d" * 64, disabled_at="2026-11-01T00:00:00Z"
        )
        self.tell()
        self.assertEqual([call.args[1] for call in self.send.call_args_list], [self.device])

    def test_a_kind_that_is_not_work_waiting_on_you_is_not_pushed(self):
        self.tell(kind=Notification.Kind.SEGMENT_CHANGES)
        self.send.assert_not_called()
        self.assertTrue(Notification.objects.filter(recipient=self.mona).exists())

    def test_a_token_apple_says_is_gone_is_disabled_and_not_tried_again(self):
        self.send.return_value = (apns.GONE_RESULT, "Unregistered")
        self.tell()
        self.device.refresh_from_db()
        self.assertEqual(self.device.disabled_reason, "Unregistered")
        self.assertIsNotNone(self.device.disabled_at)
        self.tell()
        self.assertEqual(self.send.call_count, 1)

    def test_apple_failing_never_fails_the_notification(self):
        self.send.side_effect = RuntimeError("boom")
        with self.assertLogs("services.mobile.push", "WARNING"):
            self.tell()
        self.assertTrue(Notification.objects.filter(recipient=self.mona).exists())

    @override_settings(APNS_AUTH_KEY="")
    def test_with_no_apple_key_nothing_is_attempted(self):
        self.tell()
        self.send.assert_not_called()
        self.assertEqual(push.deliver(Notification.objects.get()), 0)

    def test_a_health_drop_puts_yes_and_no_on_the_queue_owners_push_only(self):
        from django.utils import timezone

        from services.health.models import Signal

        Device.objects.create(user=self.csm, platform="ios", token="b" * 64)
        self.only("health_drop")
        Signal.objects.create(
            organisation=self.org,
            customer=self.pizza,
            source="webhook",
            kind="ticket",
            record_model="ticket",
            record_id=1,
            occurred_at=timezone.now(),
            risk_flags=["p1_ticket"],
        )
        with self.captureOnCommitCallbacks(execute=True):
            self.refresh_now()
        rec = Recommendation.objects.get(kind="health_drop")
        by_user = {call.args[1].user_id: call.args[2] for call in self.send.call_args_list}
        # Mona's queue: she can answer it. Carl owns the record and is only told.
        self.assertEqual(by_user[self.mona.pk]["ref"], f"suggestion:{rec.pk}")
        self.assertEqual(by_user[self.csm.pk]["ref"], "")
