"""The news scout over the Agent2Agent protocol, v0.3: its agent card, and
JSON-RPC 2.0 on one POST. `message/send` takes a company's name as text and
answers with a Message: a text part to read and a data part to use
(`{"company", "items": [{"text", "source", "url"}]}`)."""

import json
import uuid

from django.conf import settings
from django.http import JsonResponse
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core import audit
from core.throttling import A2aThrottle
from services.a2a.views import (
    INVALID_PARAMS,
    INVALID_REQUEST,
    METHOD_NOT_FOUND,
    PARSE_ERROR,
    TASK_NOT_FOUND,
    _error,
    _text_of,
)

from . import agent, auth


def card():
    base = settings.FRONTEND_URL.rstrip("/")
    return {
        "protocolVersion": "0.3.0",
        "name": "News scout",
        "description": (
            "Finds recent public news about one company on the web, each item with the "
            "page it came from. Give it a company's name."
        ),
        "url": f"{base}/api/v1/scout/",
        "preferredTransport": "JSONRPC",
        "version": "1.0.0",
        "capabilities": {"streaming": False, "pushNotifications": False},
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain", "application/json"],
        "skills": [
            {
                "id": "company-news",
                "name": "Recent news about a company",
                "description": "Up to three items from the last 90 days, with sources.",
                "tags": ["news", "research"],
                "examples": ["Twilio"],
            }
        ],
    }


class AgentCardView(APIView):
    """GET /api/v1/scout/agent-card.json."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request):
        if not settings.SCOUT_ENABLED:
            return Response({"detail": "Not found."}, status=404)
        return Response(card())


class ScoutView(APIView):
    """POST /api/v1/scout/: the agent itself."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [A2aThrottle]

    def post(self, request):
        if not settings.SCOUT_ENABLED:
            return Response({"detail": "Not found."}, status=404)
        caller = auth.caller_for(request)
        if not caller:
            response = Response({"detail": "This agent answers known services only."}, status=401)
            response["WWW-Authenticate"] = "Bearer"
            return response
        try:
            body = json.loads(request.body or b"")
        except ValueError:
            return Response(_error(None, PARSE_ERROR, "Parse error"))
        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
            return Response(_error(None, INVALID_REQUEST, "Invalid Request"))
        rpc_id, method = body.get("id"), body.get("method")
        params = body.get("params") if isinstance(body.get("params"), dict) else {}
        if method in ("tasks/get", "tasks/cancel"):
            return Response(_error(rpc_id, TASK_NOT_FOUND, "Task not found"))
        if method != "message/send":
            return Response(_error(rpc_id, METHOD_NOT_FOUND, "Method not found"))
        company = _text_of(params.get("message"))
        if not company:
            return Response(_error(rpc_id, INVALID_PARAMS, "The message has no text."))
        found = agent.news(company)
        # SOC2:LOG-01 that a service asked and how much came back, never the company
        audit.record(
            "scout.asked", metadata={"caller": caller, "items": len(found)}, outcome="success"
        )
        return JsonResponse(
            {
                "jsonrpc": "2.0",
                "id": rpc_id,
                "result": {
                    "kind": "message",
                    "role": "agent",
                    "messageId": str(uuid.uuid4()),
                    "parts": [
                        {"kind": "text", "text": agent.words(company[: agent.NAME_CHARS], found)},
                        {
                            "kind": "data",
                            "data": {"company": company[: agent.NAME_CHARS], "items": found},
                        },
                    ],
                },
            }
        )
