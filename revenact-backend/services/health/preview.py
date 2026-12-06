"""What a scorecard would do to the book, without doing it.

A rubric is a pure function of already-loaded inputs, so re-scoring a whole
book is cheap — which is what makes this feature safe to hand to someone who is
not an engineer (spec HR-17). An admin who cannot see the consequence of moving
Customer Touch from 4.0 to 2.0 is guessing, and a guess applied to every
renewal conversation in the company is worse than no feature at all. So the UI
makes a preview mandatory before publishing.

**Nothing here writes.** No score, no snapshot, no row. The scores are computed
in memory from annotated inputs and thrown away. `tests/test_preview.py` pins
that with a query count and by re-reading every record afterwards.

**Counted, never named.** The figures are tenant-wide, because that is the
question — what does this scorecard do to the book. The *named* movers are not:
`manage_health_rubric` is its own capability and is not `view_all_accounts`, so
a role a tenant invents could hold the first without the second, and naming
every mover would hand that person the names and scores of records they cannot
open. So `movers` is narrowed to what the caller may open and `movers_hidden`
says how many were left out — the arrangement `segments.evaluate.hidden_count`
already uses for the same reason ("counted, never named"). The counts are
aggregates over records nobody is identified by; the list is the only part that
identifies anyone.

Three populations, and they partition the resolved set:

* `scored` — records this rubric would score, with a before and an after.
* `overridden_excluded` — records carrying `health_score_override`. A publish
  will not move them (HR-9), so counting them as "unchanged" would pad the
  reassuring number with records the rubric does not govern. Excluded and
  reported (HRA-8).
* `unscorable` — records where every component came back unmeasurable. Worth a
  number of its own, because a rubric that cannot score anything is a
  configuration mistake, not an empty book.
"""

from decimal import Decimal

from services.customers.health import breakdown_from, score_from
from services.customers.models import health_category_for

from . import catalogue, records
from .models import Rubric
from .resolve import latest_versions, members_for_rubric, resolution_actor

#: How many movers the payload names. Twenty is a screenful: enough to
#: recognise the pattern in what moved, few enough to read before publishing.
MAX_MOVERS = 20

BANDS = ("good", "average", "poor")


def records_for(rubric, *, today):
    """The ids this rubric would score **once published**, tenant-wide.

    Not `resolve.rubrics_for`, which answers "what scores this record today"
    and therefore skips drafts — the whole point of a preview is to see what a
    rubric that has never been published would do. So this asks the question
    the other way round and treats `rubric` as if it were already live.

    A record a *higher-priority published* segment rubric already claims is not
    this rubric's to score, so it is removed: for the tenant default that means
    every published segment rubric, and for a segment rubric only the ones
    ranked above it (HR-10). Drafts take nothing from anybody, because a draft
    does not resolve.

    The book is `live_customers` — visible, not archived, not churned — read as
    the workspace itself, the same principal resolution uses. For an Account
    scorecard it is every Account in the workspace (`records.book`).
    """
    actor = resolution_actor(rubric.organisation)
    ids = set(records.book(actor, rubric.applies_to).values_list("pk", flat=True))

    if rubric.segment_id is not None:
        ids &= set(members_for_rubric(rubric.segment, today=today, limit_to=ids))
    if not ids:
        return []

    rivals = Rubric.objects.filter(
        organisation_id=rubric.organisation_id,
        applies_to=rubric.applies_to,
        is_archived=False,
        segment__isnull=False,
    ).exclude(pk=rubric.pk)
    if rubric.segment_id is not None:
        rivals = rivals.filter(priority__gt=rubric.priority)
    rivals = list(rivals.select_related("segment"))

    published = latest_versions(rivals)
    for rival in sorted(rivals, key=lambda r: -r.priority):
        if not ids:
            break
        if rival.pk in published:
            ids -= set(members_for_rubric(rival.segment, today=today, limit_to=ids))
    return sorted(ids)


def _before_bands(rubric):
    """The cutoffs a record's *current* score is read by.

    The published version's if there is one, because that is what produced the
    band the admin is looking at now. For a rubric that has never been
    published there is nothing to read them from, so the seed default applies —
    which is also what scored the book before this feature existed.
    """
    version = rubric.latest_version
    if version is None:
        return {}
    return {"good_min": version.band_good_min, "average_min": version.band_average_min}


def preview(rubric, *, today, viewer):
    """The payload for `POST .../rubrics/<id>/preview/`. Writes nothing.

    `viewer` is the caller, and it narrows `movers` only — see this module's
    docstring. Every count is over the whole resolved set whoever asks, because
    a scorecard's effect on the book does not depend on who is looking at it,
    any more than a score does.
    """
    components = list(rubric.components.all())
    needs = catalogue.inputs_for(components)
    ids = records_for(rubric, today=today)

    # SOC2:AUTH-02 one query for the whole page: which of these the caller may
    # open. Everything outside it is counted and never named.
    openable = (
        set(
            records.tenant_records(viewer, rubric.applies_to)
            .filter(pk__in=ids)
            .values_list("pk", flat=True)
        )
        if ids
        else set()
    )

    before_bands = _before_bands(rubric)
    after_bands = {
        "good_min": rubric.band_good_min,
        "average_min": rubric.band_average_min,
    }

    distribution = {
        "before": dict.fromkeys(BANDS, 0),
        "after": dict.fromkeys(BANDS, 0),
    }
    moved = {"up": 0, "down": 0, "unchanged": 0}
    overridden_excluded = 0
    unscorable = 0
    movers = []
    movers_hidden = 0

    if ids:
        # Deliberately no `.only()`. It would save bytes, not queries, and
        # `health_inputs` reads a dozen columns plus `created_at` — one field
        # missed from the list becomes a deferred-field fetch per row, which is
        # a silent N+1 traded for a smaller SELECT. The query count is what
        # matters over a book of thousands, and a test pins it.
        rows = records.with_inputs(
            records.book(resolution_actor(rubric.organisation), rubric.applies_to).filter(
                pk__in=ids
            ),
            rubric.applies_to,
            needs=needs,
        )
        for record in rows:
            if record.health_score_override is not None:
                # A publish leaves this score exactly where it is (HR-9), so it
                # is not a record this rubric moves either way.
                overridden_excluded += 1
                continue

            after = score_from(
                breakdown_from(components, record.health_inputs(today=today, needs=needs))
            )
            if after is None:
                unscorable += 1
                continue

            before = Decimal(record.health_score)
            before_band = health_category_for(before, **before_bands)
            after_band = health_category_for(after, **after_bands)
            distribution["before"][before_band] += 1
            distribution["after"][after_band] += 1

            change = after - before
            if change > 0:
                moved["up"] += 1
            elif change < 0:
                moved["down"] += 1
            else:
                moved["unchanged"] += 1

            if change:
                if record.pk not in openable:
                    # SOC2:AUTH-02 counted in `moved` above, never named here
                    movers_hidden += 1
                    continue
                movers.append(
                    {
                        "id": record.pk,
                        "name": record.name,
                        "before": str(before),
                        "after": str(after),
                        "before_band": before_band,
                        "after_band": after_band,
                        "change": str(change),
                    }
                )

    # Largest absolute change first; ties fall to the lower id so the same book
    # and the same rubric always produce the same twenty.
    movers.sort(key=lambda row: (-abs(Decimal(row["change"])), row["id"]))

    return {
        "scored": sum(moved.values()),
        "overridden_excluded": overridden_excluded,
        "unscorable": unscorable,
        "distribution": distribution,
        "moved": moved,
        "movers": movers[:MAX_MOVERS],
        #: Movers the caller may not open. A count, so the list is visibly
        #: partial rather than quietly short.
        "movers_hidden": movers_hidden,
    }
