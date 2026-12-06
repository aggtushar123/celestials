"""The phone and watch apps' own routes (mobile spec 2026-11-29, delivery 1).

Everything else the apps do goes through the routes the web uses: sign-in,
Work's full feed, Ask Alfred."""

from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core import audit
from core.throttling import LoginIPThrottle
from services.work.clock import today_for

from . import apns, deciding, feed, pairing
from .models import Device, MobileSettings


class DeviceSerializer(serializers.Serializer):
    token = serializers.RegexField(r"^[A-Za-z0-9:_\-]{16,512}$")
    platform = serializers.ChoiceField(choices=Device.Platform.choices)
    environment = serializers.ChoiceField(
        choices=Device.Environment.choices, default=Device.Environment.PRODUCTION
    )
    app_version = serializers.CharField(max_length=32, required=False, allow_blank=True)


def device_payload(device):
    """Never the token: the app already has it."""
    return {
        "id": device.pk,
        "platform": device.platform,
        "environment": device.environment,
        "app_version": device.app_version,
        "push_ready": apns.configured() and device.platform != Device.Platform.ANDROID,
    }


class DeviceRegisterView(APIView):
    """POST /api/v1/mobile/devices/ — this install's push token, for the
    signed-in member. Idempotent: the same token again refreshes it, and a
    token last registered by someone else moves to the caller (AM-4)."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        body = DeviceSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        device, created = Device.objects.update_or_create(
            token=data["token"],
            defaults={
                "user": request.user,
                "platform": data["platform"],
                "environment": data["environment"],
                "app_version": data.get("app_version", ""),
                "disabled_at": None,
                "disabled_reason": "",
            },
        )
        if created:
            # SOC2:LOG-01 a new place a member's notifications go; never the token
            audit.record(
                "mobile.device_registered",
                request=request,
                target=device,
                metadata={"platform": device.platform},
            )
        return Response(
            device_payload(device),
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class DeviceUnregisterView(APIView):
    """POST /api/v1/mobile/devices/unregister/ {token} — on sign-out. Only
    the caller's own; an unknown token is a 204 too, so nothing is confirmed.
    A POST, so the token travels in the body and never in a URL."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        token = str(request.data.get("token") or "") if isinstance(request.data, dict) else ""
        # SOC2:AUTH-02 a member removes only their own device
        Device.objects.filter(user=request.user, token=token).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MobileSettingsView(APIView):
    """GET|PATCH /api/v1/mobile/settings/ — the caller's own app choices."""

    permission_classes = [IsAuthenticated]

    def _payload(self, prefs):
        return {"lock_screen_detail": prefs.lock_screen_detail}

    def get(self, request):
        prefs, _ = MobileSettings.objects.get_or_create(user=request.user)
        return Response(self._payload(prefs))

    def patch(self, request):
        value = request.data.get("lock_screen_detail") if isinstance(request.data, dict) else None
        if not isinstance(value, bool):
            return Response(
                {"lock_screen_detail": ["Choose on or off."]}, status=status.HTTP_400_BAD_REQUEST
            )
        prefs, _ = MobileSettings.objects.update_or_create(
            user=request.user, defaults={"lock_screen_detail": value}
        )
        return Response(self._payload(prefs))


class MobileFeedView(APIView):
    """GET /api/v1/mobile/feed/ — what the caller can answer Yes or No."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        payload = feed.build(request.user, today=today_for(request.user.organisation))
        payload["as_of"] = timezone.now().isoformat()
        return Response(payload)


class DecideSerializer(serializers.Serializer):
    ref = serializers.CharField(max_length=40)
    answer = serializers.ChoiceField(choices=[deciding.YES, deciding.NO])
    confirmed = serializers.BooleanField(required=False, default=False)


class MobileDecideView(APIView):
    """POST /api/v1/mobile/decide/ {ref, answer, confirmed?} — Yes or No on
    one item (`deciding.py`).

    200 `{status: "done", summary}`; 200 `{status: "already_decided"}` when
    someone got there first; 409 `{status: "needs_confirmation", confirm}`
    when Yes would send something outside Alfred and `confirmed` is not
    true; 404 and 403 as the web's own routes answer."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        body = DecideSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        data = body.validated_data
        outcome = deciding.decide(
            request.user,
            data["ref"],
            data["answer"],
            confirmed=data["confirmed"],
            request=request,
        )
        if outcome.refusal is not None:
            code, refusal = outcome.refusal
            return Response(refusal, status=code)
        if outcome.status == deciding.NEEDS_CONFIRMATION:
            return Response(
                {"ref": data["ref"], "status": outcome.status, "confirm": outcome.confirm},
                status=status.HTTP_409_CONFLICT,
            )
        return Response({"ref": data["ref"], "status": outcome.status, "summary": outcome.summary})


class PairingView(APIView):
    """POST /api/v1/mobile/pairing/ — a code to sign a watch in as the
    caller (`pairing.py`). Answers the code, once, and when it stops
    working. Asking again withdraws the last one."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        claims = getattr(request, "auth", None)
        mfa = bool(claims.get("mfa")) if hasattr(claims, "get") else False
        code, expires_at = pairing.issue(request.user, mfa=mfa)
        # SOC2:LOG-01 a new way in was opened; never the code
        audit.record("mobile.pairing_created", request=request)
        return Response(
            {"code": code, "expires_at": expires_at.isoformat()}, status=status.HTTP_201_CREATED
        )


class PairingClaimView(APIView):
    """POST /api/v1/mobile/pairing/claim/ {code} — the watch's sign-in.
    Public; `{access, refresh, user}` like `/auth/login/`, or 401 for any
    code that is wrong, expired or used, without saying which. Throttled as
    sign-in is, per source address."""

    permission_classes = [AllowAny]
    authentication_classes = []

    throttle_classes = [LoginIPThrottle]  # SOC2:AUTH-06

    def post(self, request):
        from rest_framework_simplejwt.tokens import RefreshToken

        from services.accounts.serializers import UserSerializer

        raw = request.data.get("code") if isinstance(request.data, dict) else ""
        paired = pairing.claim(raw)
        if paired is None or not paired.user.is_active:
            audit.record(
                "mobile.pairing_claimed", request=request, outcome="failure", anonymous=True
            )
            return Response(
                {"detail": "That code is wrong or has expired. Get a new one on your phone."},
                status=status.HTTP_401_UNAUTHORIZED,
            )
        refresh = RefreshToken.for_user(paired.user)
        if paired.mfa:
            refresh["mfa"] = True
        audit.record("mobile.pairing_claimed", request=request, actor=paired.user)  # SOC2:LOG-01
        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": UserSerializer(paired.user).data,
            }
        )
