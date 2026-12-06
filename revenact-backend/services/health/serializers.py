"""Write validation for the rubric endpoints — every `400` the contract lists.

Reads are built in `payloads.py`; these only validate what comes in. The
division is deliberate: the read shapes are nested and computed, the write
shapes are flat and need field-level rules, and one class doing both ends up
with `read_only` scattered through it.

Error shape is DRF's default throughout (HRA-11): `{"field": ["..."]}` for a
field rule, `{"detail": "..."}` for a request that is wrong as a whole.

Two rules are enforced here that the database also enforces, which is not
duplication for its own sake — a `UniqueConstraint` reaching the client is a
500, and these two are things an admin will do by accident:

* a second default for a record type (`one_default_rubric_per_org_and_type`);
* two live segment rubrics at the same priority
  (`segment_rubric_priority_is_a_total_order`).
"""

from decimal import Decimal

from rest_framework import serializers

from services.segments.models import Segment
from services.segments.rules import leaves

from . import catalogue, modules
from .models import Rubric

#: Segment rule fields that read health itself. A rubric bound to such a
#: segment would decide how to score a record from the score it is about to
#: produce — the membership would depend on the rubric, and the rubric on the
#: membership (spec §13.2, HRA-10). Refused at the bind rather than left to
#: resolve to whatever last night's score happened to be.
HEALTH_RULE_FIELDS = frozenset({"health_score", "health_category"})

#: `applies_to` ↔ `Segment.kind`. A rubric scoring Organizations bound to an
#: account segment would resolve account ids against Organization records,
#: which is not a validation nicety: the two id spaces overlap, so it would
#: silently score the wrong rows.
SEGMENT_KIND_FOR = {
    Rubric.AppliesTo.ORGANIZATION: Segment.Kind.CUSTOMER,
    Rubric.AppliesTo.ACCOUNT: Segment.Kind.ACCOUNT,
}

APPLIES_TO_IMMUTABLE = "A scorecard cannot change which record type it scores."
SEGMENT_READS_HEALTH = (
    "This segment's rules read health, so a scorecard bound to it would depend "
    "on the score it produces. Choose a segment that does not filter on health."
)


def _segment_for(user, segment, applies_to):
    """Validate a segment a rubric is being bound to, or raise."""
    if segment.organisation_id != user.organisation_id:
        # A segment from another tenant is not a segment as far as this caller
        # is concerned, so it reads as an unknown id rather than a refusal.
        raise serializers.ValidationError({"segment": ["No such segment."]})
    expected = SEGMENT_KIND_FOR[applies_to]
    if segment.kind != expected:
        raise serializers.ValidationError(
            {"segment": [f"This scorecard scores {applies_to}s, so its segment must too."]}
        )
    if any(leaf.get("field") in HEALTH_RULE_FIELDS for leaf in leaves(segment.rules)):
        raise serializers.ValidationError({"segment": [SEGMENT_READS_HEALTH]})
    return segment


def _check_priority_is_free(user, applies_to, priority, *, exclude_pk=None):
    taken = Rubric.objects.filter(
        organisation_id=user.organisation_id,
        applies_to=applies_to,
        segment__isnull=False,
        is_archived=False,
        priority=priority,
    )
    if exclude_pk is not None:
        taken = taken.exclude(pk=exclude_pk)
    if taken.exists():
        raise serializers.ValidationError(
            {
                "priority": [
                    f"Another scorecard already sits at priority {priority}. "
                    "Priorities decide which one wins, so no two can share one."
                ]
            }
        )


class BandsSerializer(serializers.Serializer):
    """Where Good starts and where Average starts, on the fixed 0-10 scale."""

    good_min = serializers.DecimalField(max_digits=3, decimal_places=1, min_value=0, max_value=10)
    average_min = serializers.DecimalField(
        max_digits=3, decimal_places=1, min_value=0, max_value=10
    )

    def validate(self, attrs):
        if attrs["good_min"] <= attrs["average_min"]:
            raise serializers.ValidationError(
                "Good has to start above Average, or a score could be called both."
            )
        return attrs


class RubricCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    applies_to = serializers.ChoiceField(choices=Rubric.AppliesTo.choices)
    segment = serializers.PrimaryKeyRelatedField(
        queryset=Segment.objects.all(), required=False, allow_null=True
    )
    priority = serializers.IntegerField(required=False, min_value=0, max_value=32767)

    def validate(self, attrs):
        user = self.context["request"].user
        applies_to = attrs["applies_to"]
        segment = attrs.get("segment")
        priority = attrs.get("priority", 0)

        if segment is None:
            if Rubric.objects.filter(
                organisation_id=user.organisation_id,
                applies_to=applies_to,
                segment__isnull=True,
                is_archived=False,
            ).exists():
                raise serializers.ValidationError(
                    {
                        "segment": [
                            "This workspace already has a default scorecard for that record "
                            "type. Pick a segment, or edit the default."
                        ]
                    }
                )
        else:
            _segment_for(user, segment, applies_to)
            _check_priority_is_free(user, applies_to, priority)
        attrs["priority"] = priority
        return attrs


class RubricUpdateSerializer(serializers.Serializer):
    """`PATCH`: name, segment, priority, bands. Never `applies_to` (HRA-9)."""

    name = serializers.CharField(max_length=120, required=False)
    segment = serializers.PrimaryKeyRelatedField(
        queryset=Segment.objects.all(), required=False, allow_null=True
    )
    priority = serializers.IntegerField(required=False, min_value=0, max_value=32767)
    bands = BandsSerializer(required=False)

    def validate(self, attrs):
        request = self.context["request"]
        user = request.user
        rubric = self.context["rubric"]

        # Changing it would silently re-point a published version at a
        # different record type, so it is refused rather than ignored: an
        # ignored field is a change the admin believes they made.
        if "applies_to" in request.data:
            raise serializers.ValidationError({"applies_to": [APPLIES_TO_IMMUTABLE]})

        segment = attrs.get("segment", "unset")
        if segment == "unset":
            segment_id = rubric.segment_id
        else:
            if segment is None and not rubric.is_default:
                raise serializers.ValidationError(
                    {
                        "segment": [
                            "A scorecard cannot become the default. Create a default, or "
                            "point this one at another segment."
                        ]
                    }
                )
            if segment is not None:
                _segment_for(user, segment, rubric.applies_to)
            segment_id = None if segment is None else segment.pk

        if segment_id is not None:
            priority = attrs.get("priority", rubric.priority)
            _check_priority_is_free(user, rubric.applies_to, priority, exclude_pk=rubric.pk)
        return attrs


class ComponentSerializer(serializers.Serializer):
    key = serializers.CharField(max_length=40)
    weight = serializers.DecimalField(max_digits=5, decimal_places=2)
    when_missing = serializers.ChoiceField(
        choices=["exclude", "zero", "neutral"], required=False, default="exclude"
    )
    settings = serializers.DictField(required=False, default=dict)
    position = serializers.IntegerField(required=False, min_value=0, max_value=32767)

    def validate_weight(self, value):
        # Any positive number; no total is required (HR-4). Zero is refused
        # rather than treated as off, because a component weighted zero is a
        # row that claims to count and does not.
        if value <= Decimal("0"):
            raise serializers.ValidationError("A weight has to be greater than zero.")
        return value


class ComponentsWriteSerializer(serializers.Serializer):
    """`PUT .../components/` — the working set, replaced wholesale (HRA-4).

    Wholesale rather than per-row because a rubric is read as one thing: a
    per-row PATCH invites a half-saved scorecard, where the weights that were
    applied are not the weights the admin was looking at.
    """

    components = ComponentSerializer(many=True, allow_empty=False)

    def validate_components(self, rows):
        applies_to = self.context["rubric"].applies_to
        seen = set()
        connected, kept = None, {}  # read once, and only if a module names a source
        for index, row in enumerate(rows):
            key = row["key"]
            if key in seen:
                raise serializers.ValidationError(
                    {index: {"key": [f"{key} is listed more than once."]}}
                )
            seen.add(key)

            if modules.is_module(key) and not modules.KEY.match(key):
                raise serializers.ValidationError(
                    {index: {"key": ["A module's key is signal: and up to 33 of a-z, 0-9 and _."]}}
                )
            entry = catalogue.entry_for(key)
            if entry is None:
                raise serializers.ValidationError(
                    {index: {"key": [f"{key} is not a component this product offers."]}}
                )
            if not entry.available:
                why = f": {entry.unavailable_reason}" if entry.unavailable_reason else ""
                raise serializers.ValidationError(
                    {index: {"key": [f"{entry.label} cannot be used yet{why}."]}}
                )
            if not entry.applies(applies_to):
                raise serializers.ValidationError(
                    {index: {"key": [f"{entry.label} cannot score a {applies_to}."]}}
                )
            try:
                row["settings"] = entry.clean_settings(row.get("settings"))
            except ValueError as exc:
                raise serializers.ValidationError({index: {"settings": [str(exc)]}}) from exc
            source = row["settings"].get("source") if modules.is_module(key) else ""
            if source:
                if connected is None:
                    rubric = self.context["rubric"]
                    connected = modules.connected_sources(rubric.organisation_id)
                    # A module already on the scorecard stays saveable after its
                    # connector is disconnected: it scores as unmeasurable, and
                    # the rest of the scorecard must remain editable.
                    kept = {
                        c.key: (c.settings or {}).get("source") for c in rubric.components.all()
                    }
                if source not in connected and kept.get(key) != source:
                    raise serializers.ValidationError(
                        {
                            index: {
                                "settings": [
                                    f"Connect {modules.SOURCES[source]} before measuring it."
                                ]
                            }
                        }
                    )
            row.setdefault("position", index)
        return rows


class PublishSerializer(serializers.Serializer):
    """`POST .../publish/` — the body is one optional sentence.

    Length-capped rather than free: the note is read in a version-history list,
    and a wall of text there is a note nobody reads.
    """

    note = serializers.CharField(max_length=500, required=False, allow_blank=True)
