"""The read shapes, built by hand rather than by ModelSerializer.

Every one of these is nested or computed — `bands` is two columns under one
key, `segment` is an object or null, `share` is arithmetic over the whole set,
`status` and `has_unpublished_changes` are model properties. A ModelSerializer
would be a field list plus five `SerializerMethodField`s, which is longer than
the dict it produces. `services/segments/payloads.py` makes the same call for
the same reason.

The shapes here are the contract
(`docs/superpowers/plans/2026-10-27-health-rubric-api.md`), field for field.
The tests assert against that document, not against these functions.
"""

from decimal import Decimal

from . import catalogue, modules
from .catalogue import label_of


def _decimal(value):
    """A Decimal as the API spells it: a string, so no client rounds it."""
    return None if value is None else str(value)


def catalogue_payload(record_type=None, organisation_id=None):
    """Every catalogue entry, so the editor renders rows without hard-coding.

    `applies_to` is the entry's own, not the rubric's — it describes what the
    entry can measure, which is true whichever rubric is being edited (HRA-13).
    An unavailable entry is present and says why, rather than being hidden: a
    hidden entry is a decision nobody is reminded of.
    """
    entries = catalogue.CATALOGUE
    if record_type is not None:
        entries = catalogue.entries_for(record_type)
    return {
        # Live health, delivery 3: what a workspace can build modules from.
        "modules": None if organisation_id is None else modules.payload(organisation_id),
        "components": [
            {
                "key": entry.key,
                "label": entry.label,
                "description": entry.description,
                "applies_to": list(entry.applies_to),
                "default_weight": _decimal(entry.default_weight),
                "default_enabled": entry.default_enabled,
                "available": entry.available,
                "unavailable_reason": entry.unavailable_reason,
                "settings": [
                    {
                        "key": field.key,
                        "label": field.label,
                        "type": field.kind,
                        "default": field.default,
                        "min": field.minimum,
                        "max": field.maximum,
                    }
                    for field in entry.settings
                ],
            }
            for entry in entries
        ],
    }


def version_summary(version):
    """The one-line form that hangs off a rubric."""
    if version is None:
        return None
    return {
        "number": version.number,
        "published_at": version.published_at,
        "published_by": version.published_by.name if version.published_by_id else None,
        "note": version.note,
    }


def _shares(components):
    """`{key: share}` — each weight as a percentage of the enabled total.

    A raw weight means nothing on its own once no total is required (HRA-5), so
    every component row carries this instead. One decimal place, and the shares
    are deliberately **not** forced to sum to 100: three equal components are
    33.3 each, and inventing a 33.4 to make the arithmetic tidy would be a
    number the admin did not configure.
    """
    total = sum((Decimal(component.weight) for component in components), Decimal("0"))
    if not total:
        return {}
    return {
        component.key: float((Decimal(component.weight) * 100 / total).quantize(Decimal("0.1")))
        for component in components
    }


def component_rows(components):
    """A rubric's components, enabled-first because a stored row *is* enabled.

    There is no `enabled` column: switching a component off removes its row
    (`PUT .../components/` replaces the set wholesale, HRA-4). The flag is in
    the payload anyway, because the editor renders one row per *catalogue*
    entry and merges this list into it — so it needs to read the state rather
    than infer it from a key's absence.
    """
    components = list(components)
    shares = _shares(components)
    rows = []
    for component in components:
        rows.append(
            {
                "key": component.key,
                "label": label_of(component),
                "enabled": True,
                "weight": _decimal(component.weight),
                "share": shares.get(component.key, 0.0),
                "when_missing": component.when_missing,
                "settings": component.settings or {},
                "position": component.position,
            }
        )
    return rows


def _rubric_core(rubric, version):
    return {
        "id": rubric.pk,
        "name": rubric.name,
        "applies_to": rubric.applies_to,
        "segment": (
            None
            if rubric.segment_id is None
            else {"id": rubric.segment_id, "name": rubric.segment.name}
        ),
        "priority": rubric.priority,
        "is_default": rubric.is_default,
        "is_archived": rubric.is_archived,
        "status": "draft" if version is None else "published",
        "latest_version": version_summary(version),
        "bands": {
            "good_min": _decimal(rubric.band_good_min),
            "average_min": _decimal(rubric.band_average_min),
        },
    }


def rubric_row(rubric, *, version=None, pending=None):
    """The list shape. `version` and `pending` are passed in so a list of
    rubrics costs a bounded number of queries rather than three per row."""
    payload = _rubric_core(rubric, version)
    payload["has_unpublished_changes"] = (
        rubric.has_unpublished_changes() if pending is None else pending
    )
    return payload


def rubric_payload(rubric):
    """The detail shape: the list shape plus the working definition."""
    version = rubric.latest_version
    payload = _rubric_core(rubric, version)
    payload["has_unpublished_changes"] = rubric.has_unpublished_changes()
    payload["components"] = component_rows(rubric.components.all())
    return payload


def version_payload(version):
    """One entry of the history, with its components as frozen.

    The frontend diffs adjacent entries itself; the API stores no diff, so a
    diff can never disagree with the versions it claims to describe.
    """
    payload = version_summary(version)
    payload["bands"] = {
        "good_min": _decimal(version.band_good_min),
        "average_min": _decimal(version.band_average_min),
    }
    payload["components"] = component_rows(version.components.all())
    return payload
