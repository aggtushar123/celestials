"""Why a record's health needs someone now (spec 2026-11-22, delivery 2).

Four reasons, read from what delivery 1 writes (`Signal`, `DailyHealth`) and
from the record's own contact history. Rules over data, no model call:

1. **A risk event** (LH-6.1): one of the record's signals in the last
   `STANDS_DAYS` carries a flag in `ALERT_FLAGS`. A negative tone alone is
   not one: it moves the score, and the score is what pages for it.
2. **A category change down** (LH-6.2): the score now sits in a lower band
   (Good, Average, Poor; the record's own scorecard's cutoffs) than the
   median of its last `window_days` daily readings.
3. **A score fall** (LH-6.3): the score is at least `drop` below that median.
   Against the record's own median, so a volatile record does not page.
4. **Gone quiet** (LH-8): the last contact of any kind was `quiet_days` ago,
   give or take `STANDS_DAYS`. The moment it goes quiet, not every day after.

2 and 3 are one sentence to the reader ("health fell from Good (7.8) to
Average (5.9)"). They need `MIN_READINGS` earlier readings: a record's first
days have no median to fall from.

A reason stands while it is true, so the recommendation made from it stays
open until someone decides it and expires once nothing holds.

The sentences name only the record's own figures and kinds of thing ("an
email", "a ticket"): never a subject, a sender or a word of anyone's text.
"""

import statistics
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from . import catalogue, live
from .models import DailyHealth, Signal

#: How long a risk event, or having just gone quiet, stays a reason.
STANDS_DAYS = 7
#: Earlier daily readings a record needs before its score can "fall".
MIN_READINGS = 3

#: The flags that page, and how each is put. `{kind}` is "an email", ...
ALERT_FLAGS = {
    live.CANCELLATION_INTENT: "Cancellation language in {kind}",
    live.CHAMPION_LEFT: "Their champion may be leaving, from {kind}",
    live.ESCALATION: "An escalation was logged",
    live.P1_TICKET: "A critical ticket is open",
}
KINDS = {
    "email": "an email",
    "ticket": "a ticket",
    "call": "a call",
    "message": "a Slack thread",
    "activity": "an activity",
    "usage": "a usage event",
}


@dataclass(frozen=True)
class Drop:
    """Why one record needs attention. `fall` is how far the score sits
    below its median (0 when it does not); `latest_risk` is when its newest
    risk event happened, or None."""

    reasons: tuple
    fall: Decimal = Decimal("0")
    latest_risk: object = None


def _label(category):
    return str(category.label)


def health_reason(score, readings, *, drop, window_days, good_min=None, average_min=None):
    """(sentence, fall) when `score` is a category below, or at least `drop`
    below, the median of `readings`; (None, 0) otherwise."""
    from services.customers.models import health_category_for

    if score is None or len(readings) < MIN_READINGS:
        return None, Decimal("0")
    median = Decimal(str(statistics.median(readings))).quantize(Decimal("0.1"))
    fall = median - score
    if fall <= 0:
        return None, Decimal("0")
    bands = {"good_min": good_min, "average_min": average_min}
    then, now = health_category_for(median, **bands), health_category_for(score, **bands)
    if then != now:
        return (
            f"Health fell from {_label(then)} ({median}) to {_label(now)} ({score}), "
            f"against its {window_days}-day median",
            fall,
        )
    if fall >= drop:
        return f"Health fell from {median} to {score}, against its {window_days}-day median", fall
    return None, Decimal("0")


def quiet_reason(last_contact, *, today, quiet_days):
    if last_contact is None:
        return None
    days = (today - last_contact).days
    if quiet_days <= days < quiet_days + STANDS_DAYS:
        return f"Gone quiet: no contact in {days} days"
    return None


def risk_reasons(flagged):
    """Sentences for one record's flagged signals, `[(kind, flags)]`: one per
    distinct flag and kind, in `ALERT_FLAGS` order."""
    seen = []
    for flag, sentence in ALERT_FLAGS.items():
        for kind, flags in flagged:
            line = sentence.format(kind=KINDS.get(kind, "an interaction"))
            if flag in flags and line not in seen:
                seen.append(line)
    return seen


def find(customers, accounts, *, now, drop, window_days, quiet_days):
    """`{("customer" | "account", pk): Drop}` for the records, given as
    `{pk: record}`, that have a reason. A fixed number of queries whatever
    their number."""
    from services.customers.contact import last_contact_by_account, last_contact_by_customer
    from services.health.scoring import versions_for

    today = timezone.localdate()  # the clock DailyHealth is written on
    drop = Decimal(str(drop))
    found = {}
    for field, rows, last_contact_of in (
        ("customer", customers, last_contact_by_customer),
        ("account", accounts, last_contact_by_account),
    ):
        if not rows:
            continue
        ids = sorted(rows)
        readings = {}
        for pk, score in DailyHealth.objects.filter(
            **{f"{field}_id__in": ids},
            day__lt=today,
            day__gte=today - timedelta(days=window_days),
        ).values_list(f"{field}_id", "health_score"):
            readings.setdefault(pk, []).append(score)

        flagged, latest = {}, {}
        for pk, kind, flags, when in (
            Signal.objects.filter(
                **{f"{field}_id__in": ids}, occurred_at__gte=now - timedelta(days=STANDS_DAYS)
            )
            .exclude(risk_flags=[])
            .order_by("occurred_at", "id")
            .values_list(f"{field}_id", "kind", "risk_flags", "occurred_at")
        ):
            if set(flags) & set(ALERT_FLAGS):
                flagged.setdefault(pk, []).append((kind, flags))
                latest[pk] = when

        record_type = catalogue.ACCOUNT if field == "account" else catalogue.ORGANIZATION
        queryset = type(next(iter(rows.values()))).objects.filter(pk__in=ids)
        versions = versions_for(queryset, today=today, record_type=record_type)
        last_contact = last_contact_of(ids)

        for pk, record in rows.items():
            version = versions.get(pk)
            sentence, fall = health_reason(
                record.health_score,
                readings.get(pk, []),
                drop=drop,
                window_days=window_days,
                good_min=getattr(version, "band_good_min", None),
                average_min=getattr(version, "band_average_min", None),
            )
            reasons = risk_reasons(flagged.get(pk, []))
            if sentence:
                reasons.append(sentence)
            quiet = quiet_reason(last_contact.get(pk), today=today, quiet_days=quiet_days)
            if quiet:
                reasons.append(quiet)
            if reasons:
                found[(field, pk)] = Drop(tuple(reasons), fall, latest.get(pk))
    return found
