"""Daily rollups: what a record's signals added up to, kept after the
signals themselves are pruned (spec LH-10, delivery 5).

Three jobs, each small:

- `rebuild` recomputes the rollups of some records from their signals. It
  runs whenever a signal is written (`live.write`, `live.write_inbound`),
  so a rollup is never behind its signals, and nightly for every record as
  a sweep.
- `prune` deletes signals past their retention. Their days stay in the
  rollups.
- `sweep` makes the signal for any recent filed record that has none: one
  whose after-commit bookkeeping failed, or one filed before delivery 1.

**A day is rebuilt only while its signals can still be complete.** Inside
the retention window a record's rollups are replaced by exactly what its
signals say, so an edit, a late classification or a deletion all show. A
day older than that is written once and never again: some of its signals
may already be gone, and a rebuild would undercount it.
"""

import logging
from datetime import datetime, time, timedelta

from django.db import models, transaction
from django.utils import timezone

from . import live
from .models import DailyRollup, Milestone, Signal

logger = logging.getLogger(__name__)

#: How long a signal is kept (LH-10: 13 months).
SIGNAL_RETENTION_DAYS = 396
#: Days this close to the retention edge are left alone too: pruning runs
#: nightly, so by then a day's signals may be half gone.
EDGE_DAYS = 3
BATCH = 500


def rebuild_from(today=None):
    """The oldest day `rebuild` will replace."""
    today = today or timezone.localdate()
    return today - timedelta(days=SIGNAL_RETENTION_DAYS - EDGE_DAYS)


def _aggregate(field, ids):
    """`{(record id, day, source, kind): [count, sentiment sum, sentiment
    count, {flag: n}]}` over every signal of these records."""
    totals = {}
    rows = Signal.objects.filter(**{f"{field}_id__in": ids}).values_list(
        f"{field}_id", "occurred_at", "source", "kind", "sentiment", "risk_flags"
    )
    for pk, occurred_at, source, kind, sentiment, flags in rows.iterator():
        total = totals.setdefault((pk, occurred_at.date(), source, kind), [0, 0, 0, {}])
        total[0] += 1
        if sentiment is not None:
            total[1] += sentiment
            total[2] += 1
        for flag in flags or ():
            total[3][flag] = total[3].get(flag, 0) + 1
    return totals


def rebuild(*, customer_ids=(), account_ids=(), today=None):
    """Recompute these records' rollups from their signals. Returns how many
    rollup rows were written."""
    edge = rebuild_from(today)
    written = 0
    for field, ids in (("customer", set(customer_ids)), ("account", set(account_ids))):
        if not ids:
            continue
        recent, old = [], []
        for (pk, day, source, kind), total in _aggregate(field, ids).items():
            row = DailyRollup(
                **{f"{field}_id": pk},
                day=day,
                source=source,
                kind=kind,
                count=total[0],
                sentiment_sum=total[1],
                sentiment_count=total[2],
                flags=total[3],
            )
            (recent if day >= edge else old).append(row)
        with transaction.atomic():
            DailyRollup.objects.filter(**{f"{field}_id__in": ids}, day__gte=edge).delete()
            DailyRollup.objects.bulk_create(recent)
            # Written once: a day this old may have lost signals already.
            DailyRollup.objects.bulk_create(old, ignore_conflicts=True)
        written += len(recent) + len(old)
    return written


def rebuild_all(today=None):
    """Every record that has a signal, or a rollup recent enough to be
    rebuilt (its signals may have moved to another record), in batches. The
    nightly sweep."""
    written = 0
    edge = rebuild_from(today)
    for field in ("customer", "account"):
        ids = sorted(
            set(
                Signal.objects.filter(**{f"{field}__isnull": False})
                .order_by()
                .values_list(f"{field}_id", flat=True)
                .distinct()
            )
            | set(
                DailyRollup.objects.filter(**{f"{field}__isnull": False}, day__gte=edge)
                .order_by()
                .values_list(f"{field}_id", flat=True)
                .distinct()
            )
        )
        for start in range(0, len(ids), BATCH):
            written += rebuild(**{f"{field}_ids": ids[start : start + BATCH]}, today=today)
    return written


def prune(now=None):
    """Delete signals past their retention (LH-10). Returns how many."""
    now = now or timezone.now()
    gone, _ = Signal.objects.filter(
        occurred_at__lt=now - timedelta(days=SIGNAL_RETENTION_DAYS)
    ).delete()
    return gone


def _filed():
    """(model, its date field) for every filed record a signal is made from."""
    from services.customers.models import Activity, Call, Email, SlackConversation, Ticket

    return (
        (Email, "sent_at"),
        (Ticket, "opened_at"),
        (Call, "occurred_at"),
        (Activity, "occurred_at"),
        (SlackConversation, "last_message_at"),
    )


def sweep(*, limit=20_000, since="retention", today=None):
    """Make the missing signals of filed records, oldest first, up to `limit`
    a model. `since="retention"` (the nightly pass) looks only at records
    recent enough to keep a signal; `since=None` (the one-off backfill) at
    all of them, so their days reach the rollups before the signals are
    pruned. Returns how many signals were made."""
    today = today or timezone.localdate()
    made = 0
    for model, when in _filed():
        name = model._meta.model_name
        have = Signal.objects.filter(record_model=name, external_id="").values("record_id")
        missing = model.objects.exclude(pk__in=have).exclude(**{f"{when}__isnull": True})
        if since == "retention":
            edge = today - timedelta(days=SIGNAL_RETENTION_DAYS - EDGE_DAYS)
            if isinstance(model._meta.get_field(when), models.DateTimeField):
                edge = timezone.make_aware(datetime.combine(edge, time.min))
            missing = missing.filter(**{f"{when}__gte": edge})
        ids = list(missing.order_by(when).values_list("pk", flat=True)[:limit])
        for start in range(0, len(ids), BATCH):
            batch = ids[start : start + BATCH]
            before = Signal.objects.filter(record_model=name, record_id__in=batch).count()
            with transaction.atomic():
                live.write({(model, pk) for pk in batch}, [])
            made += Signal.objects.filter(record_model=name, record_id__in=batch).count() - before
    return made


BACKFILLED = "signals_backfilled"


def backfill_once(*, limit=200_000):
    """The first nightly run after delivery 5 carries every filed record's
    day into the rollups, whatever its age; later runs only sweep what is
    recent. Remembered with a `Milestone`, and not marked done until a pass
    finds nothing left (a very large book takes more than one night).
    Returns how many signals this run made, or None once it is done."""
    if Milestone.objects.filter(name=BACKFILLED).exists():
        return None
    made = sweep(limit=limit, since=None)
    if made == 0:
        Milestone.objects.get_or_create(name=BACKFILLED)
    return made
