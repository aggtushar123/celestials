"""Which rubrics a caller may read, and the 404 that hides the rest.

A rubric belongs to a tenant and to nobody inside it: unlike a customer or a
segment, there is no per-person visibility to apply, because a scorecard is not
a record — it is the rule every record in the workspace is read by. So the only
boundary here is the tenant, and the only question a view asks is whether the
caller holds `manage_health_rubric` before it writes (HRA-2, gated in views.py).

Another tenant's rubric is a **404, not a 403**: the same answer as for an id
that does not exist, following the convention `services/customers/scoping.py`
sets out — a record you cannot see does not exist as far as the API is
concerned, and a 403 would confirm it does.
"""

from django.db.models import Case, IntegerField, Value, When
from django.shortcuts import get_object_or_404

from .models import Rubric


def rubrics_for_tenant(user, *, include_archived=False):
    """Every rubric in the caller's workspace, in resolution order."""
    # SOC2:AUTH-02 the tenant is the whole boundary for a scorecard
    rubrics = Rubric.objects.filter(organisation_id=user.organisation_id)
    if not include_archived:
        rubrics = rubrics.filter(is_archived=False)
    # Default first, then by the priority resolution reads them in (HR-10), so
    # the list *is* the explanation of which scorecard wins.
    #
    # The flag is annotated rather than ordered on `segment_id` directly: a
    # default has `segment_id IS NULL`, and PostgreSQL sorts nulls last under
    # ASC, which puts the default at the bottom — the opposite of the order
    # resolution reads. Saying "is it the default" out loud also keeps the
    # ordering readable next to the rule it mirrors.
    return (
        rubrics.select_related("segment")
        .annotate(
            _default_first=Case(
                When(segment__isnull=True, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
        .order_by("applies_to", "_default_first", "-priority", "id")
    )


def get_rubric(user, pk, *, include_archived=True):
    """One rubric, or a 404 that reads the same for missing and for not yours.

    Archived ones are reachable by id: the list hides them by default, and a
    screen showing one must still be able to open it (HR-12).
    """
    return get_object_or_404(rubrics_for_tenant(user, include_archived=include_archived), pk=pk)
