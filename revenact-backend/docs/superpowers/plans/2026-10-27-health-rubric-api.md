# Configurable health rubric, delivery 1 ("The rubric"): API contract

Backend plan: `docs/superpowers/plans/2026-10-27-health-rubric-backend.md`. Frontend plan: react-ts-app
`docs/superpowers/plans/2026-10-27-health-rubric-frontend.md`. Spec: react-ts-app
`docs/superpowers/specs/2026-10-27-health-rubric-design.md` §1-§14 (branch `feat/health-rubric` in both
repos). The health contracts in `docs/API_CONTRACTS.md` (`## customers — Organizations`, the Health
Overview and snapshot routes) still hold except where this file changes them. Every path is under
`/api/v1/`, every route is `IsAuthenticated`, every body is JSON.

Merge order: backend PR, then frontend PR. Between the two merges an old frontend reads the new
`rubric` key on health breakdowns and ignores it; every existing score is unchanged (HR-11), so nothing
breaks and nothing looks different.

## What the merged code does today (backend main 15042d8; frontend main a747c2ac)

| # | Piece D1 needs | State | Evidence |
|---|---|---|---|
| 1 | A pure, query-free scorer | exists | `customers/health.py` `breakdown_from`, `score_from` |
| 2 | Five components, weights fixed at 10 | exists, replaced here | `health.COMPONENTS`, `assert sum(...) == MAX_SCORE` |
| 3 | Unmeasurable component dropped, remainder rescaled | exists, kept | `score_from` `available_weight` |
| 4 | Largest-remainder apportionment | exists, kept | `health._allocate_points` |
| 5 | Inputs annotated once per page | exists, extended | `customers/models.with_health_inputs`; conditional precedent in `organizations/book.py:274` |
| 6 | Band cutoffs | exists, made configurable | `Customer.HEALTH_THRESHOLDS = ((7, GOOD), (4, AVERAGE))`, `models.health_category_for` |
| 7 | Human override beating the computed score | exists, kept | `Customer.health_score_override` |
| 8 | Per-date history | exists, extended | `customers.HealthSnapshot` |
| 9 | Per-tenant admin-defined configuration precedent | exists | `attributes.AIAttribute` (`api_name` unique per org, `applies_to_*`) |
| 10 | Registry pattern for a catalogue | exists | `segments/registry.py`, `metrics/registry.py` |
| 11 | Capability-gated writes | exists | `accounts.Role`, `manage_org_settings` and siblings |
| 12 | Segment membership | viewer-scoped, asked as the organisation | `segments/evaluate.member_ids` + `customers.scoping.SystemActor` — see HRA-3 |
| 13 | NPS / CSAT / CES as rolling figures | exists, not in health | `surveys/scores.refresh`, `Customer.nps_score` / `csat_score` / `ces_percentage` |

## Decisions narrowing the spec (D1)

- **HRA-1** Mount at `/api/v1/health/`. A new app `services/health` holds configuration; `customers/health.py`
  stays the scorer. Cross-app FKs are lazy strings (`"segments.Segment"`, `"health.RubricVersion"`) because
  `customers` → `health` → `segments` → `customers` is circular at import time.
- **HRA-2** Reads are open to any member; writes require the new capability `manage_health_rubric` (HR-13). A
  CSM must be able to see why a score is what it is without being able to change it.
- **HRA-3** *(amended 2026-10-28; the original is kept below because it was wrong in a way worth
  recording.)* Rubric resolution calls `health/resolve.members_for_rubric(segment, *, today)`, which asks
  the **existing** viewer-scoped `segments.evaluate.member_ids` as `customers.scoping.SystemActor` — "an
  organisation acting as itself", the principal already used by the nightly metric snapshots, Brain's
  company scope, `attributes/fill.py`, `work/sources.py` and `agents/evidence.py`. **Nothing is added to
  `services/segments`.** The reason resolution must not run through a person stands: a record would score
  differently per viewer and `HealthSnapshot` would record whichever viewer triggered the write. Two things
  the correction buys:
  - Viewer-scoping in that module is threaded *inside* the rule compiler, not only around the outer
    queryset (`compiler.py:124` compiles open-ticket counts "that `user` may read under the department
    rule"; `compiler.py:425` scopes id-literal rules). A second unscoped outer entry point would have
    looked whole-tenant while still narrowing by whoever was passed in.
  - Impersonating a person — the segment's owner, or an admin — "would tie a job to whichever person
    happens to hold a role" (`SystemActor`'s own docstring). So the owner's role, department, org-chart
    position, `view_all_accounts` capability and active state do not change which records a rubric covers.
  `members_for_rubric` carries the `# SOC2:AUTH-02` note: deliberately beyond any one person's book, called
  only from rubric resolution and the nightly job, never reaching a list or detail response, with a grep
  test over `services/` holding that line.
  > **Superseded:** "Rubric resolution calls a new unscoped `segments.evaluate.all_member_ids(segment, *,
  > today)`." No such function exists and none should be added.
- **HRA-4** Components are replaced wholesale (`PUT .../components/`), never patched per row. A rubric is read
  as one thing; a per-row PATCH invites a half-saved scorecard.
- **HRA-5** `weight` is any `Decimal > 0`; the API never requires a total (HR-4). Responses carry a computed
  `share` (this weight over the sum of enabled weights, to one decimal place) because the raw number means
  nothing on its own.
- **HRA-6** Publish is the only write that changes a score. `PATCH` and `PUT .../components/` touch the working
  definition only. A rubric that has never been published is not resolvable and is reported as `draft`.
- **HRA-7** `DELETE` archives (HR-12) and is refused with `400 {"detail": "..."}` for the tenant default of
  either record type. A tenant always has a default.
- **HRA-8** Preview is `POST` because it computes over the whole book, but it writes nothing. It excludes
  records carrying `health_score_override` from the movement counts and says so in the payload
  (`overridden_excluded`).
- **HRA-9** `applies_to` is immutable after creation. Changing it would silently re-point a published version
  at a different record type.
- **HRA-13 D1 accepts `applies_to="organization"` only** (HR-2). `"account"` is refused with
  `400 {"applies_to": ["Account scorecards are not available yet."]}`. The field, its constraint and the
  catalogue's per-entry `applies_to` all ship now so delivery 2 needs no schema change, but nothing in this
  delivery scores an Account: there is no Account score to reconfigure, only one to introduce, and doing
  that here would move every stored `Account.health_score` on deploy. The catalogue response still reports
  each entry's true `applies_to`, because that describes the entry, not the rubric.
- **HRA-10** A segment rubric whose segment's rules reference health itself is refused at validation time
  (spec §13.2), `400 {"segment": ["..."]}`.
- **HRA-11** Error shape is DRF's default throughout: `{"detail": "..."}` or `{"field": ["..."]}`.
- **HRA-12** Every publish and archive writes one audit row (HR-14). Metadata carries rubric id, version
  number and the component keys added, removed or re-weighted. **No customer name, id or score.**

## Routes

### `GET /api/v1/health/catalogue/`

Auth: any member. The catalogue (spec §5), so the editor can render rows without hard-coding them.

```json
{
  "components": [
    {
      "key": "customer_touch",
      "label": "Customer Touch",
      "description": "How recently anyone touched this record.",
      "applies_to": ["organization", "account"],
      "default_weight": "4.0",
      "default_enabled": true,
      "settings": [
        {"key": "horizon_days", "label": "Days to zero", "type": "integer",
         "default": 90, "min": 7, "max": 730}
      ]
    }
  ]
}
```

`ces` is present in the catalogue with `"available": false` and
`"unavailable_reason": "Polarity not yet confirmed"` until spec §13.1 is settled. The editor renders it
disabled rather than hiding it, so the decision is visible rather than forgotten.

### `GET /api/v1/health/rubrics/?applies_to=&include_archived=`

Auth: any member. Scoped to the caller's tenant.

```json
{
  "count": 2,
  "results": [
    {
      "id": 1, "name": "Alfred default", "applies_to": "organization",
      "segment": null, "priority": 0, "is_default": true, "is_archived": false,
      "status": "published", "latest_version": {"number": 1, "published_at": "2026-10-27T09:00:00Z"},
      "has_unpublished_changes": false,
      "bands": {"good_min": "7.0", "average_min": "4.0"}
    },
    {
      "id": 2, "name": "Enterprise", "applies_to": "organization",
      "segment": {"id": 11, "name": "Enterprise"}, "priority": 10, "is_default": false,
      "is_archived": false, "status": "published",
      "latest_version": {"number": 3, "published_at": "2026-10-27T11:20:00Z"},
      "has_unpublished_changes": true,
      "bands": {"good_min": "7.5", "average_min": "5.0"}
    }
  ]
}
```

Ordered: default first, then segment rubrics by `priority` descending — the order resolution reads them in,
so the list is the explanation (HR-10).

### `POST /api/v1/health/rubrics/`

Auth: `manage_health_rubric`. Body `{name, applies_to, segment?, priority?}`. Created as a draft, seeded
with the catalogue's `default_enabled` components so the editor opens on something sensible. `201`.

### `GET /api/v1/health/rubrics/<id>/`

Auth: any member. The working definition.

```json
{
  "id": 2, "name": "Enterprise", "applies_to": "organization",
  "segment": {"id": 11, "name": "Enterprise"}, "priority": 10,
  "is_default": false, "is_archived": false, "status": "published",
  "bands": {"good_min": "7.5", "average_min": "5.0"},
  "has_unpublished_changes": true,
  "latest_version": {"number": 3, "published_at": "2026-10-27T11:20:00Z",
                     "published_by": "Tushar Aggarwal", "note": "Weighted tickets up"},
  "components": [
    {"key": "customer_touch", "label": "Customer Touch", "enabled": true,
     "weight": "4.0", "share": 40.0, "when_missing": "exclude",
     "settings": {"horizon_days": 90}, "position": 0},
    {"key": "nps", "label": "NPS", "enabled": true,
     "weight": "1.0", "share": 10.0, "when_missing": "zero",
     "settings": {}, "position": 5}
  ]
}
```

### `PATCH /api/v1/health/rubrics/<id>/`

Auth: `manage_health_rubric`. `{name?, segment?, priority?, bands?}`. `applies_to` is rejected (HRA-9).

### `PUT /api/v1/health/rubrics/<id>/components/`

Auth: `manage_health_rubric`. Replaces the working set (HRA-4).

```json
{"components": [
  {"key": "customer_touch", "weight": "4.0", "when_missing": "exclude",
   "settings": {"horizon_days": 120}, "position": 0},
  {"key": "csat", "weight": "2.0", "when_missing": "neutral", "settings": {}, "position": 1}
]}
```

Refused with `400` when: a key is not in the catalogue, a key repeats, a key does not apply to the rubric's
record type, a weight is `<= 0`, a setting is outside its catalogue bounds, the list is empty, or `ces`
appears while `available` is false. Answers the full rubric, as `GET`.

### `POST /api/v1/health/rubrics/<id>/preview/`

Auth: `manage_health_rubric`. No body. Scores the records this rubric would resolve for, under the
**working** definition. Writes nothing (HRA-8).

```json
{
  "scored": 412,
  "overridden_excluded": 7,
  "unscorable": 3,
  "distribution": {
    "before": {"good": 180, "average": 160, "poor": 72},
    "after":  {"good": 150, "average": 182, "poor": 80}
  },
  "moved": {"up": 41, "down": 73, "unchanged": 298},
  "movers": [
    {"id": 904, "name": "Initech", "before": "8.1", "after": "6.4",
     "before_band": "good", "after_band": "average", "change": "-1.7"}
  ]
}
```

`movers` is the twenty largest absolute changes. `unscorable` counts records where every component was
excluded for want of data — a number worth showing, because a rubric that cannot score anything is a
configuration mistake, not an empty book.

### `POST /api/v1/health/rubrics/<id>/publish/`

Auth: `manage_health_rubric`. Body `{note?}`. Freezes a `RubricVersion` with its components, recomputes
today's scores for the records it resolves for, leaves `HealthSnapshot` untouched (HR-7, HR-8), writes one
audit row (HRA-12). Refused with `400` when there are no unpublished changes, or when the working set is
empty.

```json
{"version": {"number": 4, "published_at": "2026-10-27T12:05:00Z",
             "published_by": "Tushar Aggarwal", "note": "Weighted tickets up"},
 "recomputed": 412, "overrides_kept": 7}
```

### `GET /api/v1/health/rubrics/<id>/versions/`

Auth: any member. Newest first: `number`, `published_at`, `published_by`, `note`, `bands`, and `components`
as frozen. The frontend diffs adjacent entries itself; the API stores no diff.

### `DELETE /api/v1/health/rubrics/<id>/`

Auth: `manage_health_rubric`. Archives (HRA-7). `204`, or `400` for a tenant default.

## Changes to existing responses

Health breakdown payloads — `customers` Organization and Account detail, and wherever
`HealthBreakdown.tsx` is fed — gain:

```json
"rubric": {"id": 2, "name": "Enterprise", "version": 3}
```

Null for a score computed before this feature existed, or for one set from `health_score_override`. The
component rows inside the breakdown keep their existing shape; `label` now comes from the rubric's frozen
component, not from a module constant, so a renamed catalogue label never rewrites history.

`HealthSnapshot` responses gain `"rubric_version": 3` (nullable, HR-7) so the trend chart can draw the
marker described in spec §11.

## Not in this delivery

Per-record pinning (HR-1), a formula language or custom-field inputs (HR-3), historical recomputation
(HR-7), a configurable scale (HR-6), and anomaly- or activity-derived components. `ces` ships disabled
pending spec §13.1.
