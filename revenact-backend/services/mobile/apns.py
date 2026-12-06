"""Apple's push service, over its HTTP/2 API (mobile spec AM-5).

Token authentication: a short-lived ES256 JWT signed with the team's key,
reused for under an hour as Apple asks. No key configured means `configured`
is False and nothing is ever sent: a deployment without an Apple Developer
account behaves exactly as before.

Only two hosts are ever called, both constants here. A device token and the
key never appear in a log line; a failure logs Apple's reason word alone."""

import logging
import time

from django.conf import settings

logger = logging.getLogger(__name__)

HOSTS = {
    "production": "https://api.push.apple.com",
    "sandbox": "https://api.sandbox.push.apple.com",
}
TIMEOUT_SECONDS = 5
#: Apple rejects a provider token older than an hour; refresh well inside it.
TOKEN_SECONDS = 50 * 60
#: Apple's reasons that mean this token will never work again.
GONE = {"BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"}

SENT, GONE_RESULT, FAILED = "sent", "gone", "failed"

_cached = {"token": None, "at": 0.0, "key": None}


def configured():
    return bool(
        settings.APNS_KEY_ID
        and settings.APNS_TEAM_ID
        and settings.APNS_AUTH_KEY
        and settings.APNS_TOPIC
    )


def provider_token(now=None):
    """The JWT Apple accepts as this provider, cached for `TOKEN_SECONDS`."""
    import jwt

    now = time.time() if now is None else now
    key = (settings.APNS_KEY_ID, settings.APNS_TEAM_ID, settings.APNS_AUTH_KEY)
    if _cached["token"] and _cached["key"] == key and now - _cached["at"] < TOKEN_SECONDS:
        return _cached["token"]
    token = jwt.encode(
        {"iss": settings.APNS_TEAM_ID, "iat": int(now)},
        settings.APNS_AUTH_KEY.replace("\\n", "\n"),
        algorithm="ES256",
        headers={"kid": settings.APNS_KEY_ID},
    )
    _cached.update(token=token, at=now, key=key)
    return token


def topic_for(platform):
    """The app a push is addressed to: the watch app has its own id when it
    is installed on its own."""
    if platform == "watchos" and settings.APNS_WATCH_TOPIC:
        return settings.APNS_WATCH_TOPIC
    return settings.APNS_TOPIC


def client():
    """An HTTP/2 client: Apple's API speaks nothing else."""
    import httpx

    return httpx.Client(http2=True, timeout=TIMEOUT_SECONDS)


def send(http, device, payload):
    """Push `payload` to one device. Returns (`SENT` | `GONE_RESULT` |
    `FAILED`, Apple's reason word or "")."""
    host = HOSTS.get(device.environment, HOSTS["production"])
    try:
        response = http.post(
            f"{host}/3/device/{device.token}",
            json=payload,
            headers={
                "authorization": f"bearer {provider_token()}",
                "apns-topic": topic_for(device.platform),
                "apns-push-type": "alert",
                "apns-priority": "10",
            },
        )
    except Exception as exc:  # noqa: BLE001 - a push never fails what caused it
        logger.warning("apns: no answer: %s", type(exc).__name__)
        return FAILED, ""
    if response.status_code == 200:
        return SENT, ""
    try:
        reason = str(response.json().get("reason", ""))[:64]
    except ValueError:
        reason = ""
    if response.status_code == 410 or reason in GONE:
        return GONE_RESULT, reason or "Unregistered"
    logger.warning("apns: refused %s: %s", response.status_code, reason or "no reason")
    return FAILED, reason
