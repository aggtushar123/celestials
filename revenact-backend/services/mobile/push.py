"""A notification a member already gets, pushed to their devices (AM-5).

Nothing here decides who is told what: `services.notifications.realtime.notify`
calls `deliver` for the notification it has just made, after its transaction
commits. A push never fails or delays what caused it: no key, no devices or
Apple being down all end quietly.

**What a lock screen shows.** Unless the member turned lock-screen detail on,
the push says only that something waits: never a customer's name, a figure
or a reason. The detail is in the app, behind the sign-in."""

import logging

from django.utils import timezone

from services.notifications.models import Notification

from . import apns
from .models import Device, MobileSettings

logger = logging.getLogger(__name__)

K = Notification.Kind
#: The notifications worth a tap on the wrist: work waiting on the member.
PUSH_KINDS = frozenset(
    {
        K.RECOMMENDATIONS_WAITING,
        K.TASK_ASSIGNED,
        K.TASK_OVERDUE,
        K.TASK_ESCALATED,
        K.PLAN_TASK_ASSIGNED,
        K.QUESTION_ASKED,
        K.AGENT_PROPOSAL_WAITING,
        K.AGENT_DRAFT_READY,
        K.AGENT_BUNDLE_PRIORITY,
        K.AGENT_STEP_FAILED,
        K.MEETING_PROPOSED,
    }
)
TITLE = "Alfred"
#: What a push says when it may not say more.
QUIET = "Something needs your decision."
QUIET_INFO = "There is something new for you."
#: Notification categories the apps register: with and without Yes and No.
DECIDE, INFO = "ALFRED_DECIDE", "ALFRED_INFO"
BODY_CHARS = 178


def detail_allowed(user):
    return MobileSettings.objects.filter(user=user, lock_screen_detail=True).exists()


def payload_for(notification, *, detail, ref=""):
    """The push for one notification. `ref` names the one item it is about
    (`suggestion:12`), which is what puts Yes and No on it."""
    if detail:
        body = notification.message[:BODY_CHARS]
    else:
        body = QUIET if ref else QUIET_INFO
    return {
        "aps": {
            "alert": {"title": TITLE, "body": body},
            "sound": "default",
            "category": DECIDE if ref else INFO,
            "thread-id": notification.kind,
        },
        "kind": notification.kind,
        "link": notification.link,
        "ref": ref,
    }


def deliver(notification, data=None):
    """Push `notification` to its recipient's devices. Returns how many took
    it. Never raises."""
    try:
        if notification.kind not in PUSH_KINDS or not apns.configured():
            return 0
        devices = list(
            Device.objects.filter(user_id=notification.recipient_id, disabled_at__isnull=True)
            # Android goes through its own sender, in a later delivery.
            .exclude(platform=Device.Platform.ANDROID)
        )
        if not devices:
            return 0
        payload = payload_for(
            notification,
            detail=detail_allowed(notification.recipient),
            ref=str((data or {}).get("ref") or ""),
        )
        sent = 0
        with apns.client() as http:
            for device in devices:
                outcome, reason = apns.send(http, device, payload)
                if outcome == apns.SENT:
                    sent += 1
                elif outcome == apns.GONE_RESULT:
                    Device.objects.filter(pk=device.pk).update(
                        disabled_at=timezone.now(), disabled_reason=reason
                    )
        return sent
    except Exception as exc:  # noqa: BLE001 - a push never fails what caused it
        logger.warning("mobile push failed: %s", type(exc).__name__)
        return 0
