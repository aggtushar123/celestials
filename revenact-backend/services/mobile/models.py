"""What the phone and watch apps need the server to remember (mobile spec
2026-11-29, delivery 1): which devices a member's pushes go to, and how much
a push may say on a lock screen."""

from django.conf import settings
from django.db import models


class Device(models.Model):
    """One app install that can be pushed to (AM-4).

    `token` is what the push service gave that install. It belongs to one
    member at a time: registering it again moves it, so a phone handed to a
    colleague stops receiving the first person's pushes the moment the
    second signs in. A token the push service reports gone is disabled, not
    deleted, so the reason is on record and it is never retried.

    The token is not a secret that grants access to anything here, but it
    is an identifier of a person's device: confidential, never logged."""

    class Platform(models.TextChoices):
        IOS = "ios", "iPhone"
        WATCHOS = "watchos", "Apple Watch"
        ANDROID = "android", "Android"

    class Environment(models.TextChoices):
        SANDBOX = "sandbox", "Sandbox"
        PRODUCTION = "production", "Production"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="mobile_devices", on_delete=models.CASCADE
    )
    platform = models.CharField(max_length=8, choices=Platform.choices)
    token = models.CharField(max_length=512, unique=True)
    environment = models.CharField(
        max_length=10, choices=Environment.choices, default=Environment.PRODUCTION
    )
    app_version = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    disabled_at = models.DateTimeField(null=True, blank=True)
    #: The push service's own word for why ("Unregistered", "BadDeviceToken").
    disabled_reason = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=["user", "disabled_at"], name="mobile_device_live")]

    def __str__(self):
        # Never the token: an audit row records this.
        return f"Device {self.pk} ({self.platform})"


class MobileSettings(models.Model):
    """A member's own choices for the apps. Made the first time they are
    asked for.

    `lock_screen_detail` off (the default) means a push names no customer:
    a phone face up on a desk in a meeting says only that something waits
    (AM-5)."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, related_name="mobile_settings", on_delete=models.CASCADE
    )
    lock_screen_detail = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Mobile settings ({self.user_id})"


class PairingCode(models.Model):
    """A short code that signs a watch in as the member who made it on
    their phone (mobile spec, delivery 3: AM-11).

    Typing an email, a password and a two-factor code on a wrist is not a
    sign-in anyone finishes. Instead the phone, already signed in, asks for
    a code; the watch sends it back and gets its own tokens. The code is
    eight digits, good for five minutes and for one use, and only its keyed
    hash is stored: a copy of this table signs nobody in."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, related_name="pairing_codes", on_delete=models.CASCADE
    )
    code_hash = models.CharField(max_length=64, unique=True)
    #: Whether the session that made it had passed two-factor: the watch's
    #: tokens carry the same claim, never more.
    mfa = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    claimed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Pairing code {self.pk}"
