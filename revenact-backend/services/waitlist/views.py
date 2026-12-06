"""The public waitlist on tryalfred.co: join, then answer the questions.

Both routes are reached by the marketing site's own server, never by the
browser directly, so neither needs CORS and both carry a shared key
(`X-Alfred-Site-Key`) the site holds and nothing else does. That is not
authentication — a waitlist is open by definition — it is what keeps a
drive-by bot from filling the table with addresses that never read the
page, which would make every answer in it worthless.

The second route is identified by the signup's token (tokens.py), looked
up by hash only, and every bad token reads the same 404 body: a URL that
has been shared, bookmarked or pasted into a chat must not be a way to
ask whether an address is on the list.
"""

import hmac
import logging

from django.conf import settings
from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core import audit
from core.throttling import WaitlistAskThrottle, WaitlistEmailThrottle, WaitlistThrottle

from . import answering
from .models import WaitlistQuestion, WaitlistSignup
from .serializers import AskSerializer, JoinSerializer, WaitlistFeedbackSerializer
from .tokens import MAX_TOKEN_LENGTH, hash_token, new_token

logger = logging.getLogger(__name__)

#: One body for every unusable token: unknown, malformed, over-long.
UNKNOWN = {"detail": "This link is no longer valid."}
#: WAITLIST_SITE_KEY unset. Answered rather than raised at startup, so a
#: deploy that forgets the variable loses the form and nothing else.
CLOSED = {"code": "WAITLIST_CLOSED", "detail": "The waitlist isn't open yet."}
WRONG_KEY = {"detail": "Not allowed."}


class _PublicWaitlistView(APIView):
    # SOC2:AUTH-02 public by design: the site's shared key gates it, no user
    # is read, and no reply says anything about who is already on the list
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [WaitlistThrottle]  # SOC2:AUTH-06

    def site_key_refusal(self, request):
        """None when the caller is the site, else the Response to return."""
        expected = settings.WAITLIST_SITE_KEY
        if not expected:
            logger.warning("waitlist: WAITLIST_SITE_KEY is unset, refusing %s", request.path)
            return Response(CLOSED, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        given = request.headers.get("X-Alfred-Site-Key", "")
        if not hmac.compare_digest(given, expected):
            return Response(WRONG_KEY, status=status.HTTP_403_FORBIDDEN)
        return None


class WaitlistJoinView(_PublicWaitlistView):
    """POST /api/v1/public/waitlist/ — `{email, name?, source?, landing_path?}`.

    Answers `{token, position, returning}`: `token` is what the thank-you
    page needs to attach the answers, `position` is how many people are on
    the list including this one (the page shows it; it is a count, not an
    ordering anyone is held to), and `returning` says this address was
    already there, so the page can say "you're already in" instead of
    pretending it just happened.

    An address that signs up again keeps its original token and position
    rather than being given new ones — the link in the first "you're in"
    email has to keep working.
    """

    throttle_classes = [WaitlistThrottle, WaitlistEmailThrottle]  # SOC2:AUTH-06

    @extend_schema(
        operation_id="waitlist_join",
        summary="Join the public waitlist (the site's shared key; no sign-in)",
        auth=[],
        request=JoinSerializer,
        responses={
            201: OpenApiTypes.OBJECT,
            200: OpenApiTypes.OBJECT,
            403: None,
            429: None,
            503: OpenApiTypes.OBJECT,
        },
    )
    def post(self, request):
        refusal = self.site_key_refusal(request)
        if refusal is not None:
            return refusal
        serializer = JoinSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        token = new_token()
        with transaction.atomic():
            signup, created = WaitlistSignup.objects.get_or_create(
                email=data["email"],
                defaults={
                    "name": data["name"],
                    "source": data["source"],
                    "landing_path": data["landing_path"],
                    "token_hash": hash_token(token),
                },
            )
            if not created:
                # Second time round: fill in only what was blank, so a
                # first signup that gave a name doesn't lose it to a
                # second that didn't, and keep the original token.
                changed = []
                for field in ("name", "source", "landing_path"):
                    if data[field] and not getattr(signup, field):
                        setattr(signup, field, data[field])
                        changed.append(field)
                if changed:
                    signup.save(update_fields=[*changed, "updated_at"])
            position = WaitlistSignup.objects.filter(created_at__lte=signup.created_at).count()

        audit.record(  # SOC2:LOG-01
            "waitlist.joined",
            # public: no user is read on this path, ever
            anonymous=True,
            request=request,
            target=signup,
            target_repr=f"signup {signup.pk}",  # never the address itself
            metadata={"created": created, "source": signup.source or None},
        )
        return Response(
            {
                "token": token if created else None,
                "position": position,
                "returning": not created,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class WaitlistFeedbackView(_PublicWaitlistView):
    """POST /api/v1/public/waitlist/<token>/feedback/ — the questions on the
    thank-you page. Answers 204, or the same 404 for every bad token."""

    @extend_schema(
        operation_id="waitlist_feedback",
        summary="Answer the waitlist questions (identified by the signup's token)",
        auth=[],
        request=WaitlistFeedbackSerializer,
        responses={
            204: None,
            403: None,
            404: OpenApiTypes.OBJECT,
            429: None,
            503: OpenApiTypes.OBJECT,
        },
    )
    def post(self, request, token):
        refusal = self.site_key_refusal(request)
        if refusal is not None:
            return refusal
        if len(token) > MAX_TOKEN_LENGTH:
            return Response(UNKNOWN, status=status.HTTP_404_NOT_FOUND)
        signup = WaitlistSignup.objects.filter(token_hash=hash_token(token)).first()
        if signup is None:
            return Response(UNKNOWN, status=status.HTTP_404_NOT_FOUND)
        serializer = WaitlistFeedbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        feedback = serializer.save(signup=signup)
        audit.record(  # SOC2:LOG-01
            "waitlist.feedback",
            anonymous=True,
            request=request,
            target=signup,
            target_repr=f"signup {signup.pk}",
            # the answers themselves stay in the table, not in the log
            metadata={"feedback": feedback.pk, "answered": sorted(serializer.validated_data)},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class WaitlistAskView(_PublicWaitlistView):
    """POST /api/v1/public/waitlist/ask/ — a follow-up under one FAQ answer.

    Answers `{answer, answered}`: `answer` is always a sentence worth
    showing (see answering.DEFERRAL) and `answered` says whether it came
    from the material or is the deferral, so the page can style an honest
    "we'll come back to you" differently from a real answer.

    This is the only endpoint in the API that costs money to call and has
    no account behind it, so it carries its own tight throttle on top of
    the shared one and the question is capped at 400 characters. Both
    matter more than they look: without them, a public form is a free
    model endpoint with our billing details on it.

    The row is written whether or not the answer worked. A question nobody
    could answer is the most useful thing on this page — it is the page's
    own gap, in a stranger's words — so losing it to a model failure would
    be the wrong trade every time.
    """

    throttle_classes = [WaitlistThrottle, WaitlistAskThrottle]  # SOC2:AUTH-06

    @extend_schema(
        operation_id="waitlist_ask",
        summary="Ask a follow-up under one FAQ answer (the site's shared key; no sign-in)",
        auth=[],
        request=AskSerializer,
        responses={
            200: OpenApiTypes.OBJECT,
            400: None,
            403: None,
            429: None,
            503: OpenApiTypes.OBJECT,
        },
    )
    def post(self, request):
        refusal = self.site_key_refusal(request)
        if refusal is not None:
            return refusal
        serializer = AskSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # A token is a convenience, never a requirement: an unknown or
        # stale one attaches the question to nobody rather than refusing
        # it. Asking must not depend on having joined.
        signup = None
        if data["token"] and len(data["token"]) <= MAX_TOKEN_LENGTH:
            signup = WaitlistSignup.objects.filter(token_hash=hash_token(data["token"])).first()

        result = answering.answer(data["question"], data["faq_key"])
        question = WaitlistQuestion.objects.create(
            faq_key=data["faq_key"],
            question=data["question"],
            answer=result.text,
            outcome=result.outcome,
            rejected_answer=result.rejected,
            guard=result.guard,
            category=result.category,
            signup=signup,
        )
        audit.record(  # SOC2:LOG-01
            "waitlist.question",
            anonymous=True,
            request=request,
            target=question,
            target_repr=f"question {question.pk}",
            # The question and the answer stay in the table. What belongs
            # in the log is which answer prompted it and how it went, so a
            # run of guarded or unavailable outcomes is visible here
            # without the log carrying published copy.
            metadata={
                "faq_key": question.faq_key,
                "outcome": question.outcome,
                "guard": question.guard or None,
                # Which input category refused it, when one did. Safe to log
                # where the question itself is not: it is our own label for
                # a subject, not a word the visitor typed.
                "category": question.category or None,
                "joined": signup is not None,
            },
        )
        return Response(
            {
                "answer": result.text,
                "answered": result.outcome == WaitlistQuestion.Outcome.ANSWERED,
            },
            status=status.HTTP_200_OK,
        )
