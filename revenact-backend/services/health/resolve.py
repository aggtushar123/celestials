"""Which rubric applies to which record, and who that question is asked as.

A health score must not depend on who is looking. If a segment rubric's
membership were computed through a viewer, the same Organization would score
differently for a CSM and for an admin, and `customers.HealthSnapshot` would
record whichever viewer happened to trigger the write. That is a correctness
bug, not a performance one.

Every path in `services/segments/evaluate.py` is viewer-scoped, deliberately
(`visible_records` is applied twice, last of all). The answer is not a new
unscoped entry point there — it is to ask the existing one as the right
principal. `customers.scoping.SystemActor` is that principal and already
exists for exactly this reason: "an organisation acting as itself ... picking
some admin to impersonate would tie a job to whichever person happens to hold
a role". The nightly metric snapshots, Brain's company scope, attribute fills
and the agent evidence builder all read the book this way.

So binding a rubric to a segment is a **tenant-wide statement**: the segment's
rules are evaluated over every record in the tenant, not over the admin's own
book, and not over the segment owner's. The segment owner's role, department,
org-chart position and `view_all_accounts` capability change nothing about
which records a rubric covers — which is what makes the score explainable.
The UI says this in as many words (see the frontend plan, Task 4).
"""

from services.customers.scoping import SystemActor
from services.segments.evaluate import members_queryset

from .models import Rubric, RubricVersion, signature_of


def resolution_actor(organisation):
    """The principal every rubric question is asked as."""
    return SystemActor(organisation)


def members_for_rubric(segment, *, today, limit_to=None):
    """The ids a segment rubric covers: sorted, tenant-wide, viewer-independent.

    Pins and exclusions keep their meaning — a pinned record is in whatever
    the rules say, an excluded one is out — and because the principal spans
    the tenant, a pin is never dropped for being invisible to someone. That
    is the point: the rubric covers what the segment says it covers.

    `limit_to` narrows the question to a set of ids without changing the
    answer for any of them. Resolution for a page of 25 asks only about those
    25, so a tenant with forty thousand matching records does not read forty
    thousand ids to colour one screen. Left out, the whole tenant comes back,
    which is what the nightly job and a full re-score want.

    # SOC2:AUTH-02 This deliberately returns ids beyond any one person's book.
    # It answers "what is this record scored out of", never "what may this
    # person see", so its result must not reach a list or detail response.
    # Callers are rubric resolution and the nightly health job only; views and
    # serializers filter their own querysets, and test_resolve.py greps the
    # app to keep it that way.
    """
    members = members_queryset(segment, resolution_actor(segment.organisation), today=today)
    if limit_to is not None:
        members = members.filter(pk__in=sorted(limit_to))
    return sorted(set(members.order_by().values_list("pk", flat=True)))


def latest_versions(rubrics):
    """`{rubric_id: RubricVersion}` for the newest version of each.

    One query for all of them, rather than `rubric.latest_version` per rubric.
    A rubric missing from the result has never been published and so never
    resolves — that is what `status == "draft"` means (HRA-6), and leaving it
    out here is how the rule is enforced rather than remembered.
    """
    ids = [rubric.pk for rubric in rubrics]
    if not ids:
        return {}
    newest = {}
    rows = (
        RubricVersion.objects.filter(rubric_id__in=ids)
        # `published_by` is joined here rather than left to the caller: the
        # list payload reads `version.published_by.name`, which is one query
        # per rubric without it — an N+1 that only shows up once a tenant has
        # more than one published scorecard. The scoring path pays one LEFT
        # JOIN on a small table for it, which is the cheaper mistake.
        .select_related("published_by", "rubric")
        # Same argument, one level down: every caller that scores a record
        # walks `version.components`, so a page of 25 would be 25 queries for
        # a set of rows a tenant has a handful of. Bounded by the rubrics in
        # play, not by the records being scored.
        .prefetch_related("components")
        # Ascending by number, so the last row written per rubric is its newest.
        .order_by("rubric_id", "number")
    )
    for version in rows:
        newest[version.rubric_id] = version
    return newest


def unpublished_changes(rubrics, versions):
    """`{rubric_id: bool}` — which of these rubrics has an unedited version.

    `Rubric.has_unpublished_changes()` answers this for one rubric in two
    queries. A list of them would be two per row, so this compares in Python.
    Same rule, same `signature_of`; only the number of round trips differs.

    Both sides arrive already loaded — the working components prefetched onto
    `rubrics` by the caller, the frozen ones prefetched onto the versions by
    `latest_versions`. Reading the frozen rows again here would be a second
    query for rows already in memory, which is what it used to do.
    """
    frozen = {version.pk: list(version.components.all()) for version in versions.values()}

    pending = {}
    for rubric in rubrics:
        version = versions.get(rubric.pk)
        if version is None:
            # Nothing published, so everything in it is unpublished.
            pending[rubric.pk] = True
            continue
        bands_moved = (rubric.band_good_min, rubric.band_average_min) != (
            version.band_good_min,
            version.band_average_min,
        )
        pending[rubric.pk] = bands_moved or signature_of(rubric.components.all()) != signature_of(
            frozen.get(version.pk, [])
        )
    return pending


def rubrics_for(organisation, applies_to, record_ids, *, today):
    """`{record_id: RubricVersion}`: which scorecard scores each record.

    Segment rubrics first, highest `priority` first, **first match wins**; every
    record still unclaimed gets the tenant default (HR-10). Priority is a total
    order among a tenant's live segment rubrics — the database refuses a tie —
    so "first match wins" is a complete rule and never falls back on a name or
    an id, which is the thing nobody could explain in a QBR.

    A rubric is a candidate only if it is not archived, matches `applies_to`,
    and has been published at least once. An id that resolves to nothing is
    absent from the result: either the tenant has no published default yet, or
    the id is not theirs. Callers read a `.get()`, not a `[]`.

    **Cost is O(rubrics), never O(records)**: two queries for the rubrics and
    their versions, then one membership evaluation per segment rubric, each
    narrowed to the records actually asked about. A page of 25 and a page of 2
    cost the same, which `test_resolve.py` pins with a query count.

    `record_ids` must already be a set the caller is entitled to — this
    function does not scope. The caller's queryset did that; see the
    `# SOC2:AUTH-02` note on `members_for_rubric`.

    `organisation` may be an `Organisation` **or** its id. Taking the id is
    what lets a list page skip fetching tenant rows it would otherwise only use
    to name the filter below — a whole query saved on the hottest endpoint in
    the product. The segment's own organisation is joined instead, for the one
    place that genuinely needs the object.
    """
    record_ids = list(dict.fromkeys(record_ids))
    if not record_ids:
        return {}

    candidates = list(
        Rubric.objects.filter(
            organisation_id=getattr(organisation, "pk", organisation),
            applies_to=applies_to,
            is_archived=False,
        ).select_related("segment", "segment__organisation")
    )
    published = latest_versions(candidates)

    resolved = {}
    unclaimed = set(record_ids)
    segment_rubrics = sorted(
        (rubric for rubric in candidates if rubric.segment_id and rubric.pk in published),
        key=lambda rubric: -rubric.priority,
    )
    for rubric in segment_rubrics:
        if not unclaimed:
            break
        covered = members_for_rubric(rubric.segment, today=today, limit_to=unclaimed)
        for record_id in covered:
            resolved[record_id] = published[rubric.pk]
        unclaimed -= set(covered)

    default = next(
        (rubric for rubric in candidates if not rubric.segment_id and rubric.pk in published),
        None,
    )
    if default is not None:
        for record_id in unclaimed:
            resolved[record_id] = published[default.pk]
    return resolved
