"""Alfred over the Agent2Agent protocol, v0.3 (A2A spec A-1): the agent
card, and JSON-RPC 2.0 on one POST.

`message/send` answers with a Message; nothing here is a long-running
task, so `tasks/get` and `tasks/cancel` only ever say there is no such
task. `message/stream` is answered with the same Message as one
server-sent event, for a caller that streams whatever the card says.
"""

import json
import uuid

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.throttling import A2aThrottle

from . import agent, auth

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
TASK_NOT_FOUND = -32001
TASK_NOT_CANCELABLE = -32002

CONTEXT_CHARS = 128


def card():
    base = settings.FRONTEND_URL.rstrip("/")
    return {
        "protocolVersion": "0.3.0",
        "name": "Alfred",
        "description": (
            "Alfred looks after your customers with you. Ask what is waiting on you, "
            "have him find out why a customer's health fell, and send the reply he "
            "drafts once you confirm it."
        ),
        "url": f"{base}/api/v1/a2a/",
        "preferredTransport": "JSONRPC",
        "version": "1.0.0",
        "capabilities": {"streaming": False, "pushNotifications": False},
        "defaultInputModes": ["text/plain"],
        "defaultOutputModes": ["text/plain"],
        "skills": [
            {
                "id": "whats-waiting",
                "name": "What needs me",
                "description": "Lists the customer work waiting on you, most urgent first.",
                "tags": ["customer success", "brief"],
                "examples": ["What needs me today?"],
            },
            {
                "id": "run-a-step",
                "name": "Work through an item",
                "description": (
                    "Diagnoses a customer, drafts the email or reply, and sends it only "
                    'after you answer yes and then "confirm".'
                ),
                "tags": ["customer success", "diagnosis", "email"],
                "examples": ["Start with Uber.", "Yes, write the email.", "Confirm."],
            },
            {
                "id": "customer-summary",
                "name": "Look up a customer",
                "description": "Finds a customer you may see and summarises their record.",
                "tags": ["customer success", "lookup"],
                "examples": ["How is Twilio doing?"],
            },
        ],
    }


class AgentCardView(APIView):
    """GET /api/v1/a2a/agent-card.json: what Alfred is and where to reach him."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request):
        if not settings.A2A_ENABLED:
            return Response({"detail": "Not found."}, status=404)
        return Response(card())


def _error(rpc_id, code, message):
    return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": code, "message": message}}


def _text_of(message):
    """The words of an A2A Message: its text parts, joined."""
    if not isinstance(message, dict) or not isinstance(message.get("parts"), list):
        return ""
    words = [
        part["text"]
        for part in message["parts"]
        if isinstance(part, dict)
        and part.get("kind", "text") == "text"
        and isinstance(part.get("text"), str)
    ]
    return "\n".join(words).strip()


class A2aView(APIView):
    """POST /api/v1/a2a/: the agent itself."""

    authentication_classes: list = []
    permission_classes = [AllowAny]
    throttle_classes = [A2aThrottle]

    def post(self, request):
        if not settings.A2A_ENABLED:
            return Response({"detail": "Not found."}, status=404)
        user = auth.user_for(request)
        if user is None:
            response = Response({"detail": "Sign in with Google to use Alfred."}, status=401)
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
        if method in ("message/send", "message/stream"):
            return self._message(user, rpc_id, params, stream=method == "message/stream")
        if method == "tasks/get":
            return Response(_error(rpc_id, TASK_NOT_FOUND, "Task not found"))
        if method == "tasks/cancel":
            return Response(_error(rpc_id, TASK_NOT_FOUND, "Task not found"))
        return Response(_error(rpc_id, METHOD_NOT_FOUND, "Method not found"))

    def _message(self, user, rpc_id, params, *, stream):
        message = params.get("message")
        text = _text_of(message)
        if not text:
            return Response(_error(rpc_id, INVALID_PARAMS, "The message has no text."))
        given = message.get("contextId")
        context_id = (
            given[:CONTEXT_CHARS] if isinstance(given, str) and given else str(uuid.uuid4())
        )
        answer = agent.reply(user, context_id, text)
        result = {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {
                "kind": "message",
                "role": "agent",
                "messageId": str(uuid.uuid4()),
                "contextId": context_id,
                "parts": [{"kind": "text", "text": answer}],
            },
        }
        if not stream:
            return JsonResponse(result)
        return HttpResponse(f"data: {json.dumps(result)}\n\n", content_type="text/event-stream")
