"""Scoring a book with each tenant's own scorecard.

The one place that puts the three halves of this feature together: resolution
says which rubric governs a record, the frozen version says what that rubric
is made of, and `customers.health` does the arithmetic. Every caller that
re-scores more than one record goes through here — the nightly recalculation,
the snapshot stamp, and the detail payloads of Task 13 — so none of them can
disagree about which version produced a number.

**A tenant with no published rubric scores exactly as it did before this
feature existed**, on the catalogue's shipped defaults, and its rows carry no
version. That is not a stopgap: it is what makes the seeding migration safe to
run and what makes HR-11 true on the day of deploy. A record that scored 7.3
yesterday scores 7.3 today, and `HealthSnapshot.rubric_version` stays null
rather than claiming a version that did not produce the number.

Cost is O(tenants + rubrics), not O(records): the rubrics resolve in two
queries per tenant, their frozen components in one more, and the records come
back in a single annotated read carrying only the inputs those rubrics name.

**Accounts (delivery 2) have no fallback.** An Organization with no published
rubric is scored on the shipped defaults because that is what scored it before
this feature. An Account was never scored at all — its `health_score` was typed
or seeded — so with no published Account scorecard it is simply not scored, and
whatever is stored stands. That is what keeps HR-11 true for Accounts: their
numbers move when an admin publishes, after the preview, and not on deploy.
"""

from collections import defaultdict

from services.customers.health import breakdown_from, score_from

from . import catalogue, modules, records
from .models import RubricVersionComponent
from .resolve import rubrics_for


def components_for_versions(versions):
    """`{version_id: [components]}` for these versions, in one query.

    One query rather than one per version, and read from
    `RubricVersionComponent` rather than the working rows: a score has to be
    explainable by the version it was stamped with, which means reading what
    that version froze and not what somebody has edited since.
    """
    ids = {version.pk for version in versions}
    if not ids:
        return {}
    frozen = defaultdict(list)
    for component in RubricVersionComponent.objects.filter(version_id__in=ids):
        frozen[component.version_id].append(component)
    return dict(frozen)


#: Where `attach_versions` parks its answer, and where
#: `Customer.resolved_rubric_version` looks for it before resolving alone.
RESOLVED_ATTR = "_resolved_rubric_version"


def attach_versions(rows, *, today, record_type=catalogue.ORGANIZATION):
    """Set each record's governing `RubricVersion` on it, in bounded queries.

    A list page resolves **once for the page** rather than once per row: the
    ids are already loaded, so this groups them in Python and asks resolution
    O(tenants + rubrics) questions however many records there are. Without it,
    `Customer.health_breakdown` would resolve per row and a page of 25 would
    pay for 25 resolutions to render one column.

    Returns the list it was given, so a view can wrap its page in place.
    """
    rows = list(rows)
    if not rows:
        return rows

    if record_type == catalogue.ACCOUNT:
        # An Account has no `organisation_id` of its own; one query for the page.
        tenant_of = records.tenants_of(record_type, [row.pk for row in rows])
    else:
        tenant_of = {row.pk: row.organisation_id for row in rows}

    grouped = defaultdict(list)
    for row in rows:
        if row.pk in tenant_of:
            grouped[tenant_of[row.pk]].append(row.pk)

    # Ids, not `Organisation` rows. Fetching the tenants only to name them in a
    # filter would be a whole extra query on the hottest endpoint in the
    # product, and `rubrics_for` joins the one object that is genuinely needed
    # (a segment's own organisation, for the resolution principal) itself.
    resolved = {}
    for organisation_id, record_ids in grouped.items():
        resolved |= rubrics_for(organisation_id, record_type, record_ids, today=today)
    for row in rows:
        setattr(row, RESOLVED_ATTR, resolved.get(row.pk))

    # A scorecard with a module reads the record's signals; load them once for
    # the page, for the rows that need them (components come prefetched).
    with_modules = [
        row
        for row in rows
        if resolved.get(row.pk) is not None
        and any(modules.is_module(c.key) for c in resolved[row.pk].components.all())
    ]
    if with_modules:
        modules.attach(with_modules, record_type, today=today)
    return rows


def by_tenant(queryset, record_type=catalogue.ORGANIZATION):
    """`{organisation: [record_id]}` — resolution is a per-tenant question.

    A queryset handed to these functions may span the whole installation;
    `recalculate_health` without `--org-email` does exactly that. A rubric
    belongs to one tenant, so the ids are split before anything resolves.
    """
    from services.accounts.models import Organisation

    if record_type == catalogue.ACCOUNT:
        pairs = records.tenants_of(record_type, queryset.values_list("pk", flat=True)).items()
    else:
        # The tenant is a column here, so ids and tenants come back together.
        pairs = queryset.values_list("pk", "organisation_id")
    ids = defaultdict(list)
    for record_id, organisation_id in pairs:
        ids[organisation_id].append(record_id)
    organisations = Organisation.objects.in_bulk(ids)
    return {
        organisations[organisation_id]: record_ids
        for organisation_id, record_ids in ids.items()
        if organisation_id in organisations
    }


def versions_for(queryset, *, today, record_type=catalogue.ORGANIZATION):
    """`{record_id: RubricVersion}` for a queryset of one record type, across tenants.

    What the snapshot stamp needs and nothing more: which scorecard governs
    each record, without scoring anything. A record whose tenant has no
    published rubric is **absent**, not mapped to `None`, so a caller reading
    `.get()` stamps a null rather than claiming a version that does not exist.
    """
    resolved = {}
    for organisation, record_ids in by_tenant(queryset, record_type).items():
        resolved |= rubrics_for(organisation, record_type, record_ids, today=today)
    return resolved


def scored_rows(queryset, *, today, record_type=catalogue.ORGANIZATION):
    """Iterate `(record, score, version)` over a queryset of one record type.

    `score` is `None` when nothing could be measured — the caller decides what
    that means, and every caller so far decides to leave the stored score
    alone rather than drop a record to zero for an empty CRM row. For
    Organizations, `version` is `None` when the record's tenant has no
    published rubric, in which case the shipped defaults did the scoring.

    For Accounts there are no shipped defaults (see this module's docstring),
    so an Account no published scorecard governs is **not yielded at all**:
    nothing scored it, and a caller should not be handed a None that reads like
    "nothing was measurable".
    """
    is_account = record_type == catalogue.ACCOUNT
    defaults = () if is_account else catalogue.default_components(record_type)

    for organisation, record_ids in by_tenant(queryset, record_type).items():
        versions = rubrics_for(organisation, record_type, record_ids, today=today)
        if is_account:
            record_ids = [pk for pk in record_ids if pk in versions]
            if not record_ids:
                continue
        frozen = components_for_versions(set(versions.values()))

        # The union across every rubric in play *and* the defaults, because
        # records in the same tenant can resolve to different rubrics and the
        # unresolved ones still need the defaults' inputs.
        needs = set(catalogue.inputs_for(defaults))
        for components in frozen.values():
            needs |= catalogue.inputs_for(components)

        rows = records.with_inputs(queryset.filter(pk__in=record_ids), record_type, needs=needs)
        for record in rows:
            version = versions.get(record.pk)
            components = defaults if version is None else frozen.get(version.pk, [])
            score = score_from(
                breakdown_from(components, record.health_inputs(today=today, needs=needs))
            )
            yield record, score, version
