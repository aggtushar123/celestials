"""Live health: re-score a record within minutes of something happening to it.

Spec 2026-11-22 (live health signals), delivery 1. Three steps:

1. **A filed record becomes a `Signal`.** Every connector already files its own
   row (`customers.Email`, `Ticket`, `Call`, `Activity`, `SlackConversation`),
   through push, poll, the API or a person's own entry. Their saves and
   deletes land here (`on_saved`, `on_deleted`, connected in `apps.py`), so
   every ingest path is covered without each one remembering to call us, and
   a new connector that files one of these rows is covered on its first day.
   Classification already runs on arrival in the sync paths
   (`classify_records`); its save brings the sentiment here too.
2. **The record is marked dirty** (`DirtyRecord`). An interaction filed on an
   Account also marks every Organization it belongs to, because an
   Organization's health reads its Accounts' touches too (`contact.py`).
3. **The `health` tick re-scores what is dirty** (`refresh_dirty`, every two
   minutes from Cloud Scheduler via `core/ticks.py`) and writes today's
   `DailyHealth` row. The nightly job does the same for every record
   (`rescore`, `record_daily`), because time alone moves health.
4. **A drop becomes a To-Do item** (delivery 2: `raise_drops`, `drops.py`),
   in the same pass, for the records just re-scored.

Bookkeeping never breaks a filing: it runs after the filing commits, in one
batch per transaction (`flush`), a failure is logged rather than raised, and
the nightly job re-scores everything regardless.
"""

import datetime
import logging
import threading
from dataclasses import dataclass

from django.db import models, transaction
from django.utils import timezone

from . import catalogue
from .models import DailyHealth, DirtyRecord, Signal

logger = logging.getLogger(__name__)

#: The risk flags a signal can carry: what its record states outright, and
#: (delivery 2) what the classifier read in it, `AIClassified.ai_risk`.
P1_TICKET = "p1_ticket"
NEGATIVE = "negative"
ESCALATION = "escalation"
CANCELLATION_INTENT = "cancellation_intent"
CHAMPION_LEFT = "champion_left"
RISK_FLAGS = (P1_TICKET, NEGATIVE, ESCALATION, CANCELLATION_INTENT, CHAMPION_LEFT)

#: The fields whose change can move health. A save that names other fields
#: only (a star, a watcher count, a draft link) is not a signal.
RELEVANT_FIELDS = frozenset(
    {
        "customer",
        "customer_id",
        "account",
        "account_id",
        "sentiment",
        "ai_risk",
        "ai_classified_at",
        "not_analysable",
        "priority",
        "status",
        "resolved_at",
        "type",
        "sent_at",
        "occurred_at",
        "opened_at",
        "last_message_at",
    }
)

#: How many dirty records one tick takes; the rest wait for the next one.
TICK_LIMIT = 500

_SENTIMENT = {"negative": -1, "neutral": 0, "positive": 1}


# --- 1. Record -> signal ---------------------------------------------------------


def _as_datetime(value):
    if isinstance(value, datetime.datetime):
        return value
    return timezone.make_aware(datetime.datetime.combine(value, datetime.time()))


def _classified_sentiment(record):
    """The record's sentiment once something has read it; None before, and
    for a call with nothing to judge (its default is not a reading)."""
    if getattr(record, "ai_classified_at", None) is None:
        return None
    if getattr(record, "not_analysable", False):
        return None
    return _SENTIMENT.get(record.sentiment)


def _connector_source(record, fallback="manual"):
    connector = getattr(record, "connector", None)
    return connector.provider if connector is not None else fallback


def signal_fields(record):
    """`{kind, source, occurred_at, sentiment, severity, risk_flags}` for one
    filed record, or None for a model this does not read. Reads only the
    record (and its connector or mailbox): no text leaves it."""

    name = record._meta.model_name
    if name == "email":
        mailbox = record.mailbox if record.mailbox_id else None
        fields = {
            "kind": "email",
            "source": mailbox.provider if mailbox is not None else "manual",
            "occurred_at": record.sent_at,
            "sentiment": _classified_sentiment(record),
            "severity": "",
        }
    elif name == "ticket":
        fields = {
            "kind": "ticket",
            "source": _connector_source(record),
            "occurred_at": _as_datetime(record.opened_at),
            "sentiment": _classified_sentiment(record),
            "severity": record.priority,
        }
    elif name == "call":
        fields = {
            "kind": "call",
            "source": _connector_source(record),
            "occurred_at": record.occurred_at,
            "sentiment": _classified_sentiment(record),
            "severity": "",
        }
    elif name == "activity":
        fields = {
            "kind": "activity",
            "source": "manual",
            "occurred_at": _as_datetime(record.occurred_at),
            "sentiment": None,
            "severity": "",
        }
    elif name == "slackconversation":
        # Not the customer's voice, so no sentiment (SE1-2); still a touch.
        fields = {
            "kind": "message",
            "source": "slack",
            "occurred_at": record.last_message_at,
            "sentiment": None,
            "severity": "",
        }
    else:
        return None

    flags = []
    if (
        name == "ticket"
        and record.priority == "critical"
        and record.status
        not in (
            "resolved",
            "closed",
        )
    ):
        flags.append(P1_TICKET)
    if fields["sentiment"] == -1:
        flags.append(NEGATIVE)
    if name == "activity" and record.type == "escalation_triggered":
        flags.append(ESCALATION)
    # Read only once classified, like the sentiment: `ai_risk` is the model's.
    risk = getattr(record, "ai_risk", "")
    if risk in RISK_FLAGS and _classified_sentiment(record) is not None:
        flags.append(risk)
    fields["risk_flags"] = flags
    return fields


# Saves and deletes are collected per thread and written after the
# transaction that made them commits, in one batch: a sync filing fifty
# emails costs the same handful of queries as one, a filing that rolls back
# leaves no signal behind, and nothing here ever runs inside (or fails) the
# filing's own transaction. Outside a transaction, `on_commit` runs at once.
_pending = threading.local()


def _buffer():
    if not hasattr(_pending, "saved"):
        _pending.saved, _pending.deleted = set(), []
    return _pending


def on_saved(sender, instance, created=False, update_fields=None, raw=False, **kwargs):
    if raw:  # loaddata
        return
    if update_fields is not None and not (set(update_fields) & RELEVANT_FIELDS):
        return
    _buffer().saved.add((sender, instance.pk))
    transaction.on_commit(flush)


def on_deleted(sender, instance, **kwargs):
    _buffer().deleted.append((sender, instance.pk, instance.customer_id, instance.account_id))
    transaction.on_commit(flush)


def flush():
    """Write every collected signal and dirty mark. Safe to call any number
    of times: each call takes what is pending and leaves the buffer empty.
    A failure is logged, never raised: the nightly job re-scores everything."""
    buffer = _buffer()
    saved, deleted = buffer.saved, buffer.deleted
    buffer.saved, buffer.deleted = set(), []
    if not saved and not deleted:
        return
    try:
        with transaction.atomic():
            write(saved, deleted)
    except Exception:  # noqa: BLE001 - bookkeeping must never fail a filing
        logger.exception("live health: %d signal(s) failed", len(saved) + len(deleted))


def write(saved, deleted):
    """`saved`: {(model, pk)}; `deleted`: [(model, pk, customer_id,
    account_id)]. Re-reads the saved records, so one deleted or rolled back
    since is simply skipped; a delete that rolled back (its record is still
    there) keeps its signal, since the buffer outlives a failed transaction."""
    from services.customers.models import Account, Customer

    by_model = {}
    for model, pk in saved:
        by_model.setdefault(model, set()).add(pk)
    records = []
    for model, pks in by_model.items():
        related = [f for f in ("mailbox", "connector") if hasattr(model, f)]
        records += list(model.objects.filter(pk__in=pks).select_related(*related))

    parents = [(r.customer_id, r.account_id) for r in records]
    parents += [(customer_id, account_id) for _, _, customer_id, account_id in deleted]
    customer_ids = {c for c, _ in parents if c}
    account_ids = {a for _, a in parents if a}

    org_of_customer = dict(
        Customer.objects.filter(pk__in=customer_ids).values_list("pk", "organisation_id")
    )
    org_of_account, customers_of_account = {}, {}
    for account_id, customer_id, org_id in Account.customers.through.objects.filter(
        account_id__in=account_ids
    ).values_list("account_id", "customer_id", "customer__organisation_id"):
        org_of_account.setdefault(account_id, org_id)
        customers_of_account.setdefault(account_id, []).append(customer_id)

    signals = []
    for record in records:
        fields = signal_fields(record)
        if fields is None or fields["occurred_at"] is None:
            continue
        if record.customer_id:
            organisation_id = org_of_customer.get(record.customer_id)
        else:
            organisation_id = org_of_account.get(record.account_id)
        if organisation_id is None:  # an Account linked to no Organization yet
            continue
        signals.append(
            Signal(
                **fields,
                record_model=record._meta.model_name,
                record_id=record.pk,
                organisation_id=organisation_id,
                customer_id=record.customer_id,
                account_id=record.account_id,
            )
        )
    if signals:
        Signal.objects.bulk_create(
            signals,
            update_conflicts=True,
            unique_fields=["record_model", "record_id", "external_id"],
            update_fields=[
                "organisation",
                "customer",
                "account",
                "source",
                "kind",
                "occurred_at",
                "sentiment",
                "severity",
                "risk_flags",
                "updated_at",
            ],
        )

    deleted_by_model = {}
    for model, pk, _, _ in deleted:
        deleted_by_model.setdefault(model, set()).add(pk)
    gone = models.Q()
    for model, pks in deleted_by_model.items():
        pks -= set(model.objects.filter(pk__in=pks).values_list("pk", flat=True))
        if pks:
            gone |= models.Q(record_model=model._meta.model_name, record_id__in=pks, external_id="")
    if gone:
        Signal.objects.filter(gone).delete()

    # An interaction on an Account moves every Organization it belongs to too.
    # Only records that still exist: deleting a Customer deletes its emails
    # on the way (and lands here), and the Customer is gone by now.
    to_mark = set(org_of_customer)
    for account_id in account_ids:
        to_mark.update(customers_of_account.get(account_id, []))
    live_accounts = list(Account.objects.filter(pk__in=account_ids).values_list("pk", flat=True))
    # The rollups of the records these signals are on, so nothing that reads
    # a rollup is ever behind its signals (delivery 5).
    from . import rollups

    rollups.rebuild(customer_ids=set(org_of_customer), account_ids=live_accounts)
    mark_dirty(customer_ids=to_mark, account_ids=live_accounts)


# --- 1b. A signal with no filed record (delivery 4) -------------------------------

#: `record_model` of a signal a company's own system posted (LH-3): the
#: generic inbound webhook takes any signal, not only tickets.
INBOUND = "inbound"
#: What such a signal may be. Not "ticket": a ticket is sent as a ticket, and
#: filed. "usage" is the customer using the product.
INBOUND_KINDS = ("usage", "email", "call", "message", "activity")


def write_inbound(connector, items):
    """Upsert the signals `items` posted to `connector`'s inbound webhook and
    mark their records dirty. Each item: `{external_id, kind, occurred_at,
    sentiment, severity, risk_flags, customer, account}` with exactly one
    parent set. A sender repeating an `external_id` updates its own row.
    Returns how many were written."""
    from services.customers.models import Account

    account_ids = {item["account"].pk for item in items if item["account"] is not None}
    customers_of = {}
    for account_id, customer_id in Account.customers.through.objects.filter(
        account_id__in=account_ids
    ).values_list("account_id", "customer_id"):
        customers_of.setdefault(account_id, []).append(customer_id)

    signals, customer_ids = {}, set()
    for item in items:
        customer, account = item["customer"], item["account"]
        if customer is not None:
            customer_ids.add(customer.pk)
        else:
            customer_ids.update(customers_of.get(account.pk, []))
        # Keyed, so one batch naming an id twice writes it once (the last).
        signals[item["external_id"]] = Signal(
            organisation_id=connector.organisation_id,
            customer=customer,
            account=account,
            connector=connector,
            source=connector.provider,
            kind=item["kind"],
            record_model=INBOUND,
            record_id=connector.pk,
            external_id=item["external_id"],
            occurred_at=item["occurred_at"],
            sentiment=item["sentiment"],
            severity=item["severity"],
            risk_flags=item["risk_flags"],
        )
    if not signals:
        return 0
    with transaction.atomic():
        Signal.objects.bulk_create(
            list(signals.values()),
            update_conflicts=True,
            unique_fields=["record_model", "record_id", "external_id"],
            update_fields=[
                "customer",
                "account",
                "kind",
                "occurred_at",
                "sentiment",
                "severity",
                "risk_flags",
                "updated_at",
            ],
        )
        from . import rollups

        rollups.rebuild(
            customer_ids={item["customer"].pk for item in items if item["customer"] is not None},
            account_ids=account_ids,
        )
        mark_dirty(customer_ids=customer_ids, account_ids=account_ids)
    return len(signals)


# --- 2. Mark dirty ---------------------------------------------------------------


def mark_dirty(*, customer_ids=(), account_ids=()):
    """Upsert one DirtyRecord per record, moving `marked_at` to now."""
    now = timezone.now()
    for field, ids in (("customer", customer_ids), ("account", account_ids)):
        rows = [DirtyRecord(**{f"{field}_id": pk}, marked_at=now) for pk in set(ids)]
        if rows:
            DirtyRecord.objects.bulk_create(
                rows, update_conflicts=True, unique_fields=[field], update_fields=["marked_at"]
            )


# --- 3. Re-score -----------------------------------------------------------------


@dataclass
class Rescored:
    changed: int = 0
    unchanged: int = 0
    overridden: int = 0
    unmeasurable: int = 0


def rescore(queryset, record_type, *, today, dry_run=False, on_change=None):
    """Recompute and store `health_score` for a queryset of one record type,
    from each record's own scorecard. A pinned override is kept, and a record
    with nothing measurable keeps the score it has rather than dropping to
    zero. `on_change(record, old, new)` is told about each change (the
    command's dry run prints them)."""
    from .scoring import scored_rows

    counts = Rescored()
    for record, computed, _version in scored_rows(queryset, today=today, record_type=record_type):
        if record.health_score_override is not None:
            counts.overridden += 1
        elif computed is None:
            counts.unmeasurable += 1
        elif computed == record.health_score:
            counts.unchanged += 1
        else:
            if on_change is not None:
                on_change(record, record.health_score, computed)
            if not dry_run:
                record.health_score = computed
                record.save(update_fields=["health_score"])
            counts.changed += 1
    return counts


def record_daily(queryset, record_type, *, today):
    """Upsert today's DailyHealth row for every record in `queryset` from its
    stored score (as the app shows it) and its computed pulse, in one
    statement. Returns how many rows were written."""
    from services.customers.models import (
        with_customer_pulse_inputs,
        with_health_inputs,
        with_pulse_inputs,
    )

    from .scoring import versions_for

    is_account = record_type == catalogue.ACCOUNT
    field = "account" if is_account else "customer"
    versions = versions_for(queryset, today=today, record_type=record_type)
    rows = (
        with_pulse_inputs(queryset)
        if is_account
        else with_customer_pulse_inputs(with_health_inputs(queryset))
    )
    daily = [
        DailyHealth(
            **{field: record},
            day=today,
            health_score=record.health_score,
            pulse_value=record.account_pulse(today).value,
            csm_pulse_score=record.csm_pulse_score,
            ai_pulse_value=record.ai_pulse_value,
            rubric_version=versions.get(record.pk),
        )
        for record in rows
    ]
    if daily:
        DailyHealth.objects.bulk_create(
            daily,
            update_conflicts=True,
            unique_fields=[field, "day"],
            update_fields=[
                "health_score",
                "pulse_value",
                "csm_pulse_score",
                "ai_pulse_value",
                "rubric_version",
                "updated_at",
            ],
        )
    return len(daily)


@dataclass
class Refreshed:
    organizations: int = 0
    accounts: int = 0
    changed: int = 0
    remaining: int = 0
    alerts: int = 0

    def summary(self):
        return (
            f"re-scored {self.organizations} organization(s) and {self.accounts} account(s); "
            f"{self.changed} changed; {self.alerts} alert(s); {self.remaining} still waiting"
        )


def raise_drops(customer_ids, account_ids):
    """Delivery 2: the records just re-scored, checked for a reason someone
    should look now (`drops`), through Recommended work so the item is
    routed, de-duplicated and told the usual way. One workspace failing
    never stops the next. Returns how many recommendations were made."""
    from services.accounts.models import Organisation
    from services.customers.models import Account, Customer
    from services.work import recommend
    from services.work.clock import today_for

    by_org = {}
    for pk, org_id in Customer.objects.filter(pk__in=customer_ids).values_list(
        "pk", "organisation_id"
    ):
        by_org.setdefault(org_id, {"customers": set(), "accounts": set()})["customers"].add(pk)
    for pk, org_id in Account.customers.through.objects.filter(
        account_id__in=account_ids
    ).values_list("account_id", "customer__organisation_id"):
        by_org.setdefault(org_id, {"customers": set(), "accounts": set()})["accounts"].add(pk)

    made = 0
    for organisation in Organisation.objects.filter(pk__in=by_org):
        try:
            made += recommend.refresh(
                organisation, today=today_for(organisation), only=by_org[organisation.pk]
            ).created
        except Exception as exc:  # noqa: BLE001 - the scores are written either way
            # the class name only: an exception's text can quote a row's values
            logger.warning(
                "live health: alerts failed for organisation %s: %s",
                organisation.pk,
                type(exc).__name__,
            )
    return made


def refresh_dirty(*, limit=TICK_LIMIT):
    """Re-score up to `limit` dirty records (oldest mark first), write their
    DailyHealth rows, and clear the marks this pass read. A record marked
    again while it was being scored keeps its newer mark for the next pass."""
    from services.customers.models import Account, Customer

    started = timezone.now()
    today = timezone.localdate()
    marks = list(DirtyRecord.objects.filter(marked_at__lte=started).order_by("marked_at")[:limit])
    customer_ids = [m.customer_id for m in marks if m.customer_id]
    account_ids = [m.account_id for m in marks if m.account_id]

    result = Refreshed(organizations=len(customer_ids), accounts=len(account_ids))
    for model, ids, record_type in (
        (Customer, customer_ids, catalogue.ORGANIZATION),
        (Account, account_ids, catalogue.ACCOUNT),
    ):
        if not ids:
            continue
        queryset = model.objects.filter(pk__in=ids)
        result.changed += rescore(queryset, record_type, today=today).changed
        record_daily(queryset, record_type, today=today)

    DirtyRecord.objects.filter(pk__in=[m.pk for m in marks], marked_at__lte=started).delete()
    result.alerts = raise_drops(customer_ids, account_ids)
    result.remaining = DirtyRecord.objects.count()
    return result
