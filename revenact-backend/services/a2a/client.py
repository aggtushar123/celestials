"""Alfred asking another agent (A2A spec A-3): the news scout, over the
Agent2Agent protocol, during a diagnosis. Alfred sends one thing, the
customer's company name, and reads back public news items with their
pages. Nothing else about the customer, the person or the workspace leaves.

Only for workspaces the owner listed (`SCOUT_ORGS`): a customer's name
going to a web search is that workspace's choice. Alfred signs in as his
own service account with a Google identity token made for the scout
(`SCOUT_AUDIENCE`). Whatever goes wrong, the answer is no news: a diagnosis
never fails or waits long because another agent did."""

import logging
import uuid

import httpx
from django.conf import settings

from core import audit

logger = logging.getLogger(__name__)

AGENT = "News scout"
TIMEOUT_SECONDS = 12
TOKEN_SECONDS = 3
ITEMS = 3
TEXT_CHARS = 300
IDENTITY = (
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
)


def on_for(organisation):
    """Whether Alfred may ask the scout about this workspace's customers."""
    if not settings.SCOUT_A2A_URL or organisation is None:
        return False
    return organisation.name in settings.SCOUT_ORGS


def _token():
    """This service's own Google identity token, made for the scout."""
    response = httpx.get(
        IDENTITY,
        params={"audience": settings.SCOUT_AUDIENCE, "format": "full"},
        headers={"Metadata-Flavor": "Google"},
        timeout=TOKEN_SECONDS,
    )
    response.raise_for_status()
    return response.text.strip()


def _items(body):
    """The items of the scout's Message, each checked: a sentence and an
    https page. Anything else it says is ignored."""
    result = body.get("result") if isinstance(body, dict) else None
    parts = result.get("parts") if isinstance(result, dict) else None
    for part in parts if isinstance(parts, list) else []:
        data = part.get("data") if isinstance(part, dict) and part.get("kind") == "data" else None
        rows = data.get("items") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            continue
        kept = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            text, url = row.get("text"), row.get("url")
            if not isinstance(text, str) or not text.strip():
                continue
            if not isinstance(url, str) or not url.startswith("https://"):
                continue
            source = row.get("source") if isinstance(row.get("source"), str) else ""
            kept.append({"text": text.strip()[:TEXT_CHARS], "source": source[:80], "url": url})
        return kept[:ITEMS]
    return []


def news(organisation, company, *, actor=None):
    """Public news about `company` from the news scout: a list, possibly empty."""
    if not on_for(organisation) or not str(company or "").strip():
        return []
    request = {
        "jsonrpc": "2.0",
        "id": str(uuid.uuid4()),
        "method": "message/send",
        "params": {
            "message": {
                "kind": "message",
                "role": "user",
                "messageId": str(uuid.uuid4()),
                "parts": [{"kind": "text", "text": str(company).strip()}],
            }
        },
    }
    found, outcome = [], "ok"
    try:
        response = httpx.post(
            settings.SCOUT_A2A_URL,
            json=request,
            headers={"Authorization": f"Bearer {_token()}"},
            timeout=TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        found = _items(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        outcome = "failed"
        logger.warning("a2a: the news scout did not answer: %s", type(exc).__name__)
    # SOC2:LOG-01 that Alfred asked another agent and how much came back, never the name
    audit.record(
        "a2a.asked",
        actor=actor,
        organisation=organisation,
        outcome="success" if outcome == "ok" else "failure",
        metadata={"agent": AGENT, "outcome": outcome, "items": len(found)},
    )
    return found
