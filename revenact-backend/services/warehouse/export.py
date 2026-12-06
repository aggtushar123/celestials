"""What leaves Postgres for BigQuery, column by column.

**Not everything, every night** (live health spec LH-11). The daily tables
are date-partitioned and sent incrementally from a watermark, in pages; only
the small tables are replaced whole. What was the `interactions` table (one
row per touch, all of history, every night) is now `daily_rollups`.

**Numbers, dates and categories only.** No names, emails, subjects, bodies,
summaries or free-text reasons: the warehouse answers "how many, how fast, how
likely", never "who said what", so none of that needs to be there (data
classification: internal, see docs/data-classification.md). Records are joined
by their Postgres ids, which mean nothing outside this database.

Every table carries `organisation_id`, and every query this app writes filters
on it.
"""

from datetime import timedelta
from decimal import Decimal

from services.copilot.models import ModelCall
from services.customers.models import Account, Customer, HealthSnapshot

from . import sql
from .models import ExportWatermark


def _num(value):
    return float(value) if isinstance(value, Decimal) else value


def customers():
    for row in Customer.objects.values(
        "id",
        "organisation_id",
        "lifecycle_stage",
        "is_archived",
        "health_score",
        "csm_pulse_score",
        "ai_pulse_value",
        "joined_date",
        "renewal_date",
        "churn_date",
        "created_at",
    ).iterator():
        yield {key: _num(value) for key, value in row.items()}


def health_snapshots():
    """Organization-level snapshots: the monthly history the churn model
    learns from. Account snapshots stay behind until a model needs them."""

    rows = HealthSnapshot.objects.filter(customer__isnull=False).values(
        "customer_id",
        "customer__organisation_id",
        "captured_on",
        "health_score",
        "csm_pulse_score",
        "ai_pulse_value",
    )
    for row in rows.iterator():
        yield {
            "customer_id": row["customer_id"],
            "organisation_id": row["customer__organisation_id"],
            "captured_on": row["captured_on"],
            "health_score": _num(row["health_score"]),
            "csm_pulse_score": row["csm_pulse_score"],
            "ai_pulse_value": row["ai_pulse_value"],
        }


FLAG_COLUMNS = {
    "p1_ticket": "p1_tickets",
    "negative": "negative",
    "escalation": "escalations",
    "cancellation_intent": "cancellation_intent",
    "champion_left": "champion_left",
}


def daily_health(since=None):
    """Each organization's health and pulses on each day (health.DailyHealth),
    from `since` on. Account readings stay behind until a model needs them."""
    from services.health.models import DailyHealth

    rows = DailyHealth.objects.filter(customer__isnull=False)
    if since is not None:
        rows = rows.filter(day__gte=since)
    for row in rows.values(
        "customer_id",
        "customer__organisation_id",
        "day",
        "health_score",
        "pulse_value",
        "csm_pulse_score",
        "ai_pulse_value",
    ).iterator():
        yield {
            "organisation_id": row["customer__organisation_id"],
            "customer_id": row["customer_id"],
            "day": row["day"],
            "health_score": _num(row["health_score"]),
            "pulse_value": _num(row["pulse_value"]),
            "csm_pulse_score": row["csm_pulse_score"],
            "ai_pulse_value": row["ai_pulse_value"],
        }


def daily_rollups(since=None):
    """What each organization's signals added up to per day, source and kind
    (health.DailyRollup), from `since` on. A rollup on an account counts for
    every organization that account belongs to, as a touch on it does on
    that organization's own page; the two are separate rows that add."""
    from services.health.models import DailyRollup

    links = {}
    for account_id, customer_id, org_id in Account.customers.through.objects.values_list(
        "account_id", "customer_id", "customer__organisation_id"
    ):
        links.setdefault(account_id, []).append((customer_id, org_id))

    rows = DailyRollup.objects.all()
    if since is not None:
        rows = rows.filter(day__gte=since)
    for row in rows.values(
        "customer_id",
        "customer__organisation_id",
        "account_id",
        "day",
        "source",
        "kind",
        "count",
        "sentiment_sum",
        "sentiment_count",
        "flags",
    ).iterator():
        if row["customer_id"]:
            parents = [(row["customer_id"], row["customer__organisation_id"])]
        else:
            parents = links.get(row["account_id"], [])
        flags = row["flags"] or {}
        for customer_id, org_id in parents:
            yield {
                "organisation_id": org_id,
                "customer_id": customer_id,
                "day": row["day"],
                "source": row["source"],
                "kind": row["kind"],
                "count": row["count"],
                "sentiment_sum": row["sentiment_sum"],
                "sentiment_count": row["sentiment_count"],
                **{column: flags.get(flag, 0) for flag, column in FLAG_COLUMNS.items()},
            }


def model_calls(after_id=None):
    """Every model call's cost and outcome — never its content, which
    ModelCall does not hold either. In id order, from after `after_id`."""

    calls = ModelCall.objects.order_by("id")
    if after_id is not None:
        calls = calls.filter(id__gt=after_id)
    for row in calls.values(
        "id",
        "organisation_id",
        "purpose",
        "provider",
        "model",
        "input_tokens",
        "output_tokens",
        "latency_ms",
        "outcome",
        "tool_rounds",
        "fallback_used",
        "no_answer",
        "created_at",
    ).iterator():
        yield row


MODEL_CALLS_SCHEMA = [
    ("id", "INT64"),
    ("organisation_id", "INT64"),
    ("purpose", "STRING"),
    ("provider", "STRING"),
    ("model", "STRING"),
    ("input_tokens", "INT64"),
    ("output_tokens", "INT64"),
    ("latency_ms", "INT64"),
    ("outcome", "STRING"),
    ("tool_rounds", "INT64"),
    ("fallback_used", "BOOL"),
    ("no_answer", "BOOL"),
    ("created_at", "TIMESTAMP"),
]

#: Small tables, replaced whole each night: table -> (rows, schema). The
#: schema is the contract with the SQL in sql.py.
REPLACED = {
    "customers": (
        customers,
        [
            ("id", "INT64"),
            ("organisation_id", "INT64"),
            ("lifecycle_stage", "STRING"),
            ("is_archived", "BOOL"),
            ("health_score", "FLOAT64"),
            ("csm_pulse_score", "INT64"),
            ("ai_pulse_value", "INT64"),
            ("joined_date", "DATE"),
            ("renewal_date", "DATE"),
            ("churn_date", "DATE"),
            ("created_at", "TIMESTAMP"),
        ],
    ),
    "health_snapshots": (
        health_snapshots,
        [
            ("customer_id", "INT64"),
            ("organisation_id", "INT64"),
            ("captured_on", "DATE"),
            ("health_score", "FLOAT64"),
            ("csm_pulse_score", "INT64"),
            ("ai_pulse_value", "INT64"),
        ],
    ),
}

#: Date-partitioned tables, sent incrementally (LH-11): table -> (rows,
#: schema, how many days before the last export are sent again). A daily
#: health reading only changes on its own day; a rollup changes when an old
#: record is classified late, resolved or deleted, so five weeks are re-sent
#: nightly and everything on the 1st of each month.
DAILY = {
    "daily_health": (
        daily_health,
        [
            ("organisation_id", "INT64"),
            ("customer_id", "INT64"),
            ("day", "DATE"),
            ("health_score", "FLOAT64"),
            ("pulse_value", "FLOAT64"),
            ("csm_pulse_score", "INT64"),
            ("ai_pulse_value", "INT64"),
        ],
        2,
    ),
    "daily_rollups": (
        daily_rollups,
        [
            ("organisation_id", "INT64"),
            ("customer_id", "INT64"),
            ("day", "DATE"),
            ("source", "STRING"),
            ("kind", "STRING"),
            ("count", "INT64"),
            ("sentiment_sum", "INT64"),
            ("sentiment_count", "INT64"),
            *((column, "INT64") for column in FLAG_COLUMNS.values()),
        ],
        35,
    ),
}

#: Every table this app writes, for checks that read them all.
SCHEMAS = {
    **{table: schema for table, (_, schema) in REPLACED.items()},
    **{table: schema for table, (_, schema, _) in DAILY.items()},
    "model_calls": MODEL_CALLS_SCHEMA,
}

#: Rows per load job. A table is streamed in pages of this size instead of
#: being held in memory whole.
PAGE = 20_000


def _pages(rows, size=None):
    size = size or PAGE
    page = []
    for row in rows:
        page.append(row)
        if len(page) >= size:
            yield page
            page = []
    if page:
        yield page


def _replace(client, dataset, table, schema, rows):
    """Replace a table, a page at a time: the first page truncates, the rest
    append. An empty table is still replaced."""
    count = 0
    for index, page in enumerate(_pages(rows)):
        if index == 0:
            client.replace_table(dataset, table, schema, page)
        else:
            client.append_rows(dataset, table, schema, page)
        count += len(page)
    if count == 0:
        client.replace_table(dataset, table, schema, [])
    return count


def export_daily(client, dataset, table, *, today):
    """Send one date-partitioned table: the days since its last export, the
    few before that again, or everything (the first time, and on the 1st of
    a month). The days being sent are cleared first, so a re-run never
    doubles a row."""
    rows, schema, again = DAILY[table]
    mark = ExportWatermark.objects.filter(table=table).first()
    everything = mark is None or mark.day is None or today.day == 1
    since = None if everything else mark.day - timedelta(days=again)

    client.query(sql.create_daily(dataset, table, schema))
    if since is None:
        client.query(sql.delete_all(dataset, table))
    else:
        client.query(sql.delete_since(dataset, table), {"since": since.isoformat()})
    count = 0
    for page in _pages(rows(since)):
        client.append_rows(dataset, table, schema, page, partition="day")
        count += len(page)
    ExportWatermark.objects.update_or_create(table=table, defaults={"day": today})
    return count


def export_model_calls(client, dataset):
    """Model calls never change once written, so only the new ones are sent.
    The first time, the table is replaced (it was replaced whole before)."""
    mark = ExportWatermark.objects.filter(table="model_calls").first()
    last = mark.last_id if mark is not None else None
    count, newest = 0, last
    for index, page in enumerate(_pages(model_calls(last))):
        if last is None and index == 0:
            client.replace_table(dataset, "model_calls", MODEL_CALLS_SCHEMA, page)
        else:
            client.append_rows(dataset, "model_calls", MODEL_CALLS_SCHEMA, page)
        count += len(page)
        newest = page[-1]["id"]
    if last is None and count == 0:
        client.replace_table(dataset, "model_calls", MODEL_CALLS_SCHEMA, [])
    if newest is not None:
        ExportWatermark.objects.update_or_create(table="model_calls", defaults={"last_id": newest})
    return count


def export_all(client, dataset, *, today=None):
    """Bring the warehouse up to date; returns {table: rows sent}.

    `customers` and the month-end snapshots are replaced whole (small). The
    daily tables and the model calls are incremental. Then anything left of
    a record that no longer exists is deleted."""
    from django.utils import timezone

    today = today or timezone.localdate()
    counts = {}
    for table, (rows, schema) in REPLACED.items():
        counts[table] = _replace(client, dataset, table, schema, rows())
    for table in DAILY:
        counts[table] = export_daily(client, dataset, table, today=today)
        client.query(sql.delete_orphans(dataset, table))
    counts["model_calls"] = export_model_calls(client, dataset)
    return counts
