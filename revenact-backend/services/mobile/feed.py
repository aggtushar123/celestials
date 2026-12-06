"""What can be answered Yes or No, small enough for a wrist (AM-6).

Alfred's suggestions and agents' waiting bundles that the reader may decide,
newest first. Who sees what is not decided here: both lists come from the
same sources Work's own feed reads (`work.feed_suggest.Suggestions`,
`work.feed_decide.Bundles`), with their rights checks.

Each item says what Yes and No will do and whether Yes needs a second,
explicit confirmation (`confirm`, AM-7), so the apps hold no rules."""

from services.metrics.models import AgentAction
from services.work.feed_decide import Bundles
from services.work.feed_suggest import Suggestions

SUGGESTION, BUNDLE = "suggestion", "bundle"
LIMIT = 30
REASONS = 2

#: Step kinds that reach outside Alfred when run: a customer's inbox, Slack,
#: Jira. One of these in a bundle means Yes must be confirmed (AM-7).
LEAVES = frozenset(
    {
        "mail.send_reply",
        "mail.send_draft",
        "slack.reply",
        "jira.create",
        "jira.assign",
        "jira.comment",
        "survey.send",
        "survey.record",
        "campaign.send",
    }
)
KIND_LABELS = dict(AgentAction.Kind.choices)


def ref_of(kind, pk):
    return f"{kind}:{pk}"


def parse_ref(ref):
    """`("suggestion", 12)` for `"suggestion:12"`, or None."""
    kind, _, raw = str(ref or "").partition(":")
    if kind not in (SUGGESTION, BUNDLE) or not raw.isdigit():
        return None
    return kind, int(raw)


def leaving(steps):
    """What running these waiting steps would send outside, as the labels a
    person reads, in step order and each once."""
    seen = []
    for step in steps:
        if step.kind in LEAVES:
            label = KIND_LABELS.get(step.kind, step.kind)
            if label not in seen:
                seen.append(label)
    return seen


def waiting_steps(bundle_ids):
    """`{bundle id: [its proposed steps, in order]}` in one query."""
    steps = {}
    rows = AgentAction.objects.filter(
        bundle_id__in=bundle_ids, status=AgentAction.Status.PROPOSED
    ).order_by("bundle_id", "position")
    for step in rows:
        steps.setdefault(step.bundle_id, []).append(step)
    return steps


def _record(record):
    if record is None:
        return None
    return {"type": record["type"], "id": record["id"], "name": record["name"]}


def build(reader, *, today, limit=LIMIT):
    """The payload for `GET /mobile/feed/`."""
    suggestions = Suggestions(reader, today)
    bundles = Bundles(reader)

    items = []
    for (at, _pk), row in suggestions.page(None, limit):
        facts = (row["detail"].get("why") or {}).get("facts") or row["detail"].get("facts") or []
        items.append(
            (
                at,
                {
                    "ref": ref_of(SUGGESTION, row["id"]),
                    "kind": SUGGESTION,
                    "title": row["title"],
                    "reasons": [str(fact) for fact in facts][:REASONS],
                    "record": _record(row["record"]),
                    "at": row["at"],
                    "yes": "Assign it",
                    "no": "Dismiss",
                    "confirm": [],
                },
            )
        )

    page = list(bundles.readable.order_by("-created_at", "-id")[:limit])
    steps = waiting_steps([bundle.pk for bundle in page])
    for row in bundles.items(page):
        waiting = steps.get(row["id"], [])
        items.append(
            (
                next(b.created_at for b in page if b.pk == row["id"]),
                {
                    "ref": ref_of(BUNDLE, row["id"]),
                    "kind": BUNDLE,
                    "title": row["title"],
                    "reasons": [KIND_LABELS.get(s.kind, s.kind) for s in waiting][:REASONS],
                    "record": _record(row["record"]),
                    "at": row["at"],
                    "yes": "Run it",
                    "no": "Reject",
                    "confirm": leaving(waiting),
                },
            )
        )

    items.sort(key=lambda pair: pair[0], reverse=True)
    return {
        "count": suggestions.count() + bundles.readable.count(),
        "items": [item for _, item in items[:limit]],
    }
