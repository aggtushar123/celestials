"""One-click sign-in for a hackathon prototype link (judges pick a seat).

**Off unless configured.** `DEMO_LOGIN_EMAILS` names the seats; empty (the
default) and both endpoints answer 404, so the feature does not exist. The
owner sets it for the judging window and clears it afterwards.

Only the listed, active people can be signed in this way, and only while
listed. The session is the same one a password login returns, without the
`mfa` claim, so it never opens platform (staff) endpoints. Every sign-in is
audited as `auth.demo_login` and throttled per IP like the login form.
"""

from django.conf import settings
from django.http import Http404
from rest_framework import status, views
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework_simplejwt.tokens import RefreshToken

from core import audit
from core.throttling import LoginIPThrottle

from .models import Organisation, User
from .serializers import UserSerializer


def demo_emails():
    return [e.strip().lower() for e in settings.DEMO_LOGIN_EMAILS if e.strip()]


def demo_seats():
    """The listed people who can sign in now, in the configured order."""
    emails = demo_emails()
    if not emails:
        return []
    people = {
        u.email.lower(): u
        for u in User.objects.filter(email__in=emails, is_active=True).select_related(
            "role", "organisation"
        )
    }
    seats = []
    for email in emails:
        user = people.get(email)
        if user is None:
            continue
        org = user.organisation
        if org is not None and org.status != Organisation.Status.ACTIVE:
            continue
        seats.append(user)
    return seats


def _enabled():
    if not demo_emails():
        raise Http404


class DemoAccountsView(views.APIView):
    """GET /api/v1/auth/demo-accounts/ — the seats the login page offers:
    `[{email, name, role}]`. 404 while the feature is off."""

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        _enabled()
        return Response(
            [
                {"email": u.email, "name": u.name, "role": u.role.name if u.role_id else ""}
                for u in demo_seats()
            ]
        )


class DemoLoginView(views.APIView):
    """POST /api/v1/auth/demo-login/ {email} → {access, refresh, user}, the
    login response. 404 while off; 400 for anyone not a current seat."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [LoginIPThrottle]  # SOC2:AUTH-06

    def post(self, request):
        _enabled()
        email = str(request.data.get("email", "") or "").strip().lower()
        user = next((u for u in demo_seats() if u.email.lower() == email), None)
        if user is None:
            audit.record(  # SOC2:LOG-01
                "auth.demo_login",
                request=request,
                outcome="failure",
                metadata={"reason": "not_a_seat"},
            )
            return Response(
                {"code": "NOT_A_DEMO_SEAT", "detail": "That account isn't available in the demo."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        refresh = RefreshToken.for_user(user)
        audit.record("auth.demo_login", request=request, actor=user)  # SOC2:LOG-01
        return Response(
            {
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": UserSerializer(user).data,
            }
        )
