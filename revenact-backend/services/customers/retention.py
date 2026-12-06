"""Filed content of customers who left (live health spec LH-10; SOC2 DATA-04).

Emails, tickets, calls, Slack threads and notes are kept while the record
is a customer and for `MONTHS` after it churned. `eligible` says what has
passed that; `prune` deletes it.

**Nothing here runs with `apply` on its own.** The nightly job only reports
the counts (`run_health_maintenance`), and deleting takes
`manage.py prune_churned_content --apply`: this removes people's words for
good, so it is switched on by a person who has read the count, not by a
deploy.

What survives a deletion: the organization itself, its health history and
its daily rollups older than the signals' own 13 months, which hold counts
and never text.
"""

from datetime import timedelta

from django.utils import timezone

MONTHS = 24
DAYS_PER_MONTH = 30.44


def _content_models():
    from .models import Call, Email, Note, SlackConversation, Ticket

    return (Email, Ticket, Call, SlackConversation, Note)


def cutoff(today=None, months=MONTHS):
    today = today or timezone.localdate()
    return today - timedelta(days=round(months * DAYS_PER_MONTH))


def eligible(today=None, months=MONTHS):
    """`{model: queryset}` of content filed on an organization that churned
    on or before the cutoff."""
    from .models import Customer

    gone = Customer.objects.filter(churn_date__lte=cutoff(today, months)).values("pk")
    return {model: model.objects.filter(customer_id__in=gone) for model in _content_models()}


def counts(today=None, months=MONTHS):
    """`{model name: how many}`, only the ones with any."""
    found = {
        model._meta.model_name: queryset.count()
        for model, queryset in eligible(today, months).items()
    }
    return {name: count for name, count in found.items() if count}


def prune(today=None, months=MONTHS):
    """Delete what `eligible` finds. Returns `{model name: how many}`."""
    from core import audit

    deleted = {}
    for model, queryset in eligible(today, months).items():
        count = 0
        # Row by row through the ORM, so files, links and health signals
        # that hang off a record go with it.
        for record in queryset.iterator():
            record.delete()
            count += 1
        if count:
            deleted[model._meta.model_name] = count
    if deleted:
        # SOC2:DATA-04 retention, audited with counts only
        audit.record("retention.content_pruned", metadata={"months": months, **deleted})
    return deleted
