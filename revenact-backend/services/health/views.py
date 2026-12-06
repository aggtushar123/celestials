"""The health rubric endpoints. See docs/API_CONTRACTS.md, `health`.

**Reads are open to every member; writes need `manage_health_rubric`** (HRA-2).
Method-gated rather than view-gated, the same arrangement
`accounts.OrganisationSettingsView` uses: a CSM has to be able to open a
scorecard and see why a customer scores what it does without being able to
change it. A screen that hides the explanation from the people who answer for
the number is a worse product than one that shows it read-only.

Scoping is the tenant and nothing finer — see `access.py` for why, and for the
404-not-403 that another tenant's id gets.

Preview and publish are deliberately absent: they are the two routes that
compute over the whole book, and they land with their own tasks (backend plan
Tasks 9 and 10) rather than as stubs here.
"""

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core import audit
from services.accounts.permissions import CanManageHealthRubric

from . import catalogue
from .access import get_rubric, rubrics_for_tenant
from .models import Rubric, RubricComponent
from .payloads import (
    catalogue_payload,
    rubric_payload,
    rubric_row,
    version_payload,
    version_summary,
)
from .preview import preview
from .publish import CannotPublish, publish
from .resolve import latest_versions, unpublished_changes
from .serializers import (
    ComponentsWriteSerializer,
    PublishSerializer,
    RubricCreateSerializer,
    RubricUpdateSerializer,
)

DEFAULT_CANNOT_BE_ARCHIVED = (
    "A workspace always has a default scorecard, so this one cannot be archived. "
    "Edit it, or archive a segment scorecard instead."
)


def _truthy(value):
    return str(value).lower() in {"1", "true", "yes"}


class WriteNeedsCapability(APIView):
    """Reads open, writes gated. Subclasses list the methods they allow."""

    def get_permissions(self):
        # SOC2:AUTH-02 reads open to the workspace, writes to the capability
        if self.request.method in ("POST", "PATCH", "PUT", "DELETE"):
            return [IsAuthenticated(), CanManageHealthRubric()]
        return [IsAuthenticated()]


class CatalogueView(WriteNeedsCapability):
    """GET /api/v1/health/catalogue/ — everything a scorecard can be made of.

    Served from code, not the database: the catalogue gains entries with a
    deploy and never with a migration, and the editor renders whatever is here
    rather than hard-coding a list that drifts from the scorer.
    """

    def get(self, request):
        record_type = request.query_params.get("applies_to")
        if record_type is not None and record_type not in catalogue.RECORD_TYPES:
            return Response(
                {"applies_to": ["Not a record type."]}, status=status.HTTP_400_BAD_REQUEST
            )
        return Response(catalogue_payload(record_type, request.user.organisation_id))


class RubricListCreateView(WriteNeedsCapability):
    """GET /api/v1/health/rubrics/?applies_to=&include_archived= — this
    workspace's scorecards, in the order resolution reads them.
    POST — a new draft, seeded so the editor opens on something sensible."""

    def get(self, request):
        rubrics = rubrics_for_tenant(
            request.user,
            include_archived=_truthy(request.query_params.get("include_archived", "")),
        )
        applies_to = request.query_params.get("applies_to")
        if applies_to is not None:
            if applies_to not in catalogue.RECORD_TYPES:
                return Response(
                    {"applies_to": ["Not a record type."]}, status=status.HTTP_400_BAD_REQUEST
                )
            rubrics = rubrics.filter(applies_to=applies_to)

        rubrics = list(rubrics.prefetch_related("components"))
        # Three queries for the whole page — the rubrics, their newest
        # versions, and every frozen component of those — rather than the three
        # *per rubric* that `status` and `has_unpublished_changes` would each
        # cost if read off the model row by row.
        versions = latest_versions(rubrics)
        pending = unpublished_changes(rubrics, versions)
        rows = [
            rubric_row(rubric, version=versions.get(rubric.pk), pending=pending[rubric.pk])
            for rubric in rubrics
        ]
        return Response({"count": len(rows), "results": rows})

    def post(self, request):
        serializer = RubricCreateSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            rubric = Rubric.objects.create(
                organisation=request.user.organisation,
                name=data["name"],
                applies_to=data["applies_to"],
                segment=data.get("segment"),
                priority=data["priority"],
                created_by=request.user,
            )
            # Seeded with the catalogue's defaults so the editor opens on a
            # working scorecard rather than an empty one the admin has to
            # assemble before they can see what any of it does.
            RubricComponent.objects.bulk_create(
                RubricComponent(
                    rubric=rubric,
                    key=key,
                    weight=weight,
                    settings=settings,
                    position=position,
                )
                for position, (key, weight, settings) in enumerate(
                    catalogue.seed_components(rubric.applies_to)
                )
            )
            audit.record(  # SOC2:LOG-01 tenant-wide scoring configuration
                "health_rubric.created",
                request=request,
                target=rubric,
                metadata={
                    "rubric_id": rubric.pk,
                    "applies_to": rubric.applies_to,
                    "segment_id": rubric.segment_id,
                },
            )
        return Response(rubric_payload(rubric), status=status.HTTP_201_CREATED)


class RubricDetailView(WriteNeedsCapability):
    """GET — the working definition. PATCH — its name, segment, priority or
    bands. DELETE — archive it (HRA-7)."""

    def get(self, request, pk):
        rubric = get_rubric(request.user, pk)
        return Response(rubric_payload(rubric))

    def patch(self, request, pk):
        rubric = get_rubric(request.user, pk)
        serializer = RubricUpdateSerializer(
            data=request.data, context={"request": request, "rubric": rubric}
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        fields = []
        for name in ("name", "priority"):
            if name in data:
                setattr(rubric, name, data[name])
                fields.append(name)
        if "segment" in data:
            rubric.segment = data["segment"]
            fields.append("segment")
        if "bands" in data:
            rubric.band_good_min = data["bands"]["good_min"]
            rubric.band_average_min = data["bands"]["average_min"]
            fields += ["band_good_min", "band_average_min"]

        if fields:
            rubric.save(update_fields=[*fields, "updated_at"])
            audit.record(  # SOC2:LOG-01
                "health_rubric.updated",
                request=request,
                target=rubric,
                metadata={"rubric_id": rubric.pk, "fields": sorted(set(fields))},
            )
        return Response(rubric_payload(rubric))

    def delete(self, request, pk):
        rubric = get_rubric(request.user, pk)
        if rubric.is_default and not rubric.is_archived:
            return Response(
                {"detail": DEFAULT_CANNOT_BE_ARCHIVED}, status=status.HTTP_400_BAD_REQUEST
            )
        if not rubric.is_archived:
            # Archived, never deleted: a published version may still be the
            # thing that scored a snapshot, and history has to stay readable.
            rubric.is_archived = True
            rubric.save(update_fields=["is_archived", "updated_at"])
            audit.record(  # SOC2:LOG-01 HRA-12
                "health_rubric.archived",
                request=request,
                target=rubric,
                metadata={"rubric_id": rubric.pk, "applies_to": rubric.applies_to},
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class RubricComponentsView(WriteNeedsCapability):
    """PUT /api/v1/health/rubrics/<id>/components/ — replace the working set."""

    def put(self, request, pk):
        rubric = get_rubric(request.user, pk, include_archived=False)
        serializer = ComponentsWriteSerializer(
            data=request.data, context={"request": request, "rubric": rubric}
        )
        serializer.is_valid(raise_exception=True)
        rows = serializer.validated_data["components"]

        with transaction.atomic():
            rubric.components.all().delete()
            RubricComponent.objects.bulk_create(
                RubricComponent(
                    rubric=rubric,
                    key=row["key"],
                    weight=row["weight"],
                    when_missing=row["when_missing"],
                    settings=row["settings"],
                    position=row["position"],
                )
                for row in rows
            )
            audit.record(  # SOC2:LOG-01 keys only, never a customer or a score
                "health_rubric.components_replaced",
                request=request,
                target=rubric,
                metadata={
                    "rubric_id": rubric.pk,
                    "component_keys": sorted(row["key"] for row in rows),
                },
            )
        rubric.refresh_from_db()
        return Response(rubric_payload(rubric))


class RubricPreviewView(WriteNeedsCapability):
    """POST /api/v1/health/rubrics/<id>/preview/ — what publishing would do.

    `POST` because it computes over the whole book, and `GET` with a body is
    not a thing; it writes nothing (HRA-8). No body: the thing being previewed
    is the working definition as stored, so a preview of something other than
    what is saved would be a preview of nothing in particular.
    """

    def post(self, request, pk):
        rubric = get_rubric(request.user, pk, include_archived=False)
        return Response(preview(rubric, today=timezone.localdate(), viewer=request.user))


class RubricPublishView(WriteNeedsCapability):
    """POST /api/v1/health/rubrics/<id>/publish/ — freeze it and re-score.

    The only write in this app that moves a score. Body `{note?}`: a sentence
    the next person reads in the version history when they ask why the book
    changed shape in March.
    """

    def post(self, request, pk):
        rubric = get_rubric(request.user, pk, include_archived=False)
        serializer = PublishSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            version, recomputed, overrides_kept, moved = publish(
                rubric,
                actor=request.user,
                note=serializer.validated_data.get("note", ""),
                today=timezone.localdate(),
            )
        except CannotPublish as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        audit.record(  # SOC2:LOG-01 HRA-12 — keys and counts, never a customer
            "health_rubric.published",
            request=request,
            target=rubric,
            metadata={
                "rubric_id": rubric.pk,
                "version": version.number,
                "recomputed": recomputed,
                "overrides_kept": overrides_kept,
                **moved,
            },
        )
        return Response(
            {
                "version": version_summary(version),
                "recomputed": recomputed,
                "overrides_kept": overrides_kept,
            }
        )


class RubricVersionsView(WriteNeedsCapability):
    """GET /api/v1/health/rubrics/<id>/versions/ — the history, newest first."""

    def get(self, request, pk):
        rubric = get_rubric(request.user, pk)
        versions = rubric.versions.select_related("published_by").prefetch_related("components")
        rows = [version_payload(version) for version in versions]
        return Response({"count": len(rows), "results": rows})


class AtRiskView(APIView):
    """GET /api/v1/health/at-risk/?applies_to=&threshold=&limit= — the records
    most likely to churn, ranked, with why (`at_risk.py`; live health LH-9).

    Any member: it names only records the caller may open. `applies_to` is
    `organization` (default) or `account`; `threshold` 0-1 (default 0.25);
    `limit` 1-100 (default 25)."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        from django.utils import timezone

        from . import at_risk

        record_type = request.query_params.get("applies_to") or catalogue.ORGANIZATION
        if record_type not in catalogue.RECORD_TYPES:
            return Response(
                {"applies_to": ["Not a record type."]}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            threshold = float(request.query_params.get("threshold", at_risk.DEFAULT_THRESHOLD))
            limit = int(request.query_params.get("limit", at_risk.DEFAULT_LIMIT))
        except ValueError:
            return Response(
                {"detail": "threshold is a number from 0 to 1 and limit a whole number."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not 0 <= threshold <= 1 or not 1 <= limit <= at_risk.MAX_LIMIT:
            return Response(
                {"detail": f"threshold is from 0 to 1 and limit from 1 to {at_risk.MAX_LIMIT}."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            at_risk.build(
                request.user,
                record_type,
                today=timezone.localdate(),
                threshold=threshold,
                limit=limit,
            )
        )
