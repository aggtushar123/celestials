# Configurable health rubric Design

**Goal:** A tenant's admin defines what their health score is made of, instead of inheriting
ours. They choose components from a fixed catalogue, weight them, tune each one's thresholds,
say what to do when a component has no data, and move the Good/Average/Poor cutoffs. One
tenant can hold several rubrics, bound to segments, so Enterprise and SMB can be scored
differently. Publishing a change freezes a version; history keeps the version that produced it,
so a chart never silently re-states the past.

**Status:** design. Implementation plans derive from this (`revenact-backend-main
docs/superpowers/plans/`), one for the API contract and one for the backend, per the
established pair.

---

## 1. Vocabulary

This feature sits exactly on the project's known naming collision, so the terms are fixed here
and used consistently below.

| This document | Product / UI label | Backend model |
|---|---|---|
| **tenant** | (implicit; the workspace) | `accounts.Organisation` |
| **Organization** | "Organizations" | `customers.Customer` |
| **Account** | "Accounts" | `customers.Account` |

"Company" is not used: `CompanyViewTab.tsx` already means something else. `docs/API_CONTRACTS.md`
line 641 (`## customers — Organizations`) is the existing statement of this mapping; nothing is
renamed by this work.

**Record type** means Organization or Account. Both carry their own health today.

---

## 2. What exists today

`services/customers/health.py` is a pure function: five components, weights totalling 10.

```
Customer Touch       4.0   linear decay over TOUCH_HORIZON_DAYS = 90
AI Pulse             2.0   1-5 normalised over AI_PULSE_MIN/MAX
Licence Utilization  2.0   active_seats / contracted_seats, capped at 1.0
Adoption             1.5   products / ADOPTION_TARGET_PRODUCTS = 4
Support Tickets      0.5   1 - open / TICKET_CEILING = 20
```

Three properties are load-bearing and **must survive this change**:

1. **It runs no queries.** Related-row inputs are annotated once per page by
   `with_health_inputs` so a list endpoint does not run two queries per row.
2. **An unmeasurable component is dropped and the remainder rescaled**, not scored zero. The
   docstring's reasoning stands: punishing an empty field makes the score a measure of how
   completely the CRM was filled in.
3. **Points use largest-remainder apportionment** (`_allocate_points`) so the displayed tenths
   sum to the headline. This was a real bug once; do not regress it.

Also already present and reused rather than rebuilt:

- `Customer.health_score_override` — a human decision, kept distinct from the computed score.
- `customers.HealthSnapshot` — one row per record per `captured_on`, the history behind the
  Movement view.
- `health_category_for()` and `Customer.HEALTH_THRESHOLDS = ((7, GOOD), (4, AVERAGE))` — the
  band cutoffs this work makes configurable. Customer, Account and HealthSnapshot all read
  through that one function, so there is a single place to change.
- `services/attributes.AIAttribute` — the existing precedent for per-tenant admin-defined
  configuration (`api_name` unique per tenant, `applies_to_customer` / `applies_to_account`,
  typed values). The models below deliberately mirror its shape.
- Registry pattern: `services/segments/registry.py`, `services/metrics/registry.py`.

**NPS, CSAT and CES are not currently health components at all.** They exist as
`Customer.nps_score` / `csat_score` / `ces_percentage`, maintained as rolling 90-day figures by
`services/surveys/scores.py`, and nothing folds them into health.

**Accounts have no computed health at all** (found while building the catalogue, 2026-10-27).
`health_inputs()` and `health_breakdown()` are defined only on `Customer` (models.py:450, :568);
`Account.health_score` is a plain `DecimalField(default=5.0)` that is typed or seeded and never
calculated. `run_health_maintenance` gives `Customer` `with_health_inputs` and gives `Account`
only `with_pulse_inputs`. Accounts also carry none of `contracted_seats`, `active_seats`,
products or `ces_percentage`.

That changes the shape of this work: an Account scorecard is not a configuration change, it is
the introduction of a score, and every Account's stored 5.0 would move on the day it shipped.
It is therefore **delivery 2**, with its own migration story, and HR-2 below says so.

---

## 3. Decisions

Every decision below is a requirement, not a suggestion. Numbered for reference from the
implementation plans.

**HR-1 Two resolution levels, not three.** A tenant has one default rubric per record type, and
may add rubrics bound to a segment. There is **no per-record pin** — dropped deliberately to
remove about a third of the resolution and test surface.

**HR-2 Separate rubrics per record type, Organizations only in delivery 1.** A rubric declares
`applies_to` and may only be resolved for that type. **D1 accepts `organization` alone**; an
Account rubric is refused. The column, the constraint and the catalogue's per-entry `applies_to`
all ship now, so D2 adds Accounts without a schema change — but nothing scores an Account in
this delivery. §2 says why: there is no Account score to reconfigure, only one to introduce, and
mixing that into D1 would break HR-11 on the day it shipped.

**HR-3 Catalogue only.** Components come from a fixed catalogue in code. No free-form field
references, no formula language. An admin controls which entries are on, their weight, their
thresholds, and their missing-data policy.

**HR-4 Weights are arbitrary positive numbers, normalised at compute time.** The
`assert sum(weight) == 10` goes. `score_from` already rescales by the weight that was actually
measurable, so this is a smaller change than it looks — and an admin switching a component off
must not have to rebalance the other four by hand.

**HR-5 Missing-data policy is per component**: `exclude` (default, today's behaviour), `zero`,
or `neutral` (0.5). Some tenants genuinely want "no survey response in 90 days" to count as bad
rather than to vanish.

**HR-6 Scale stays 0-10. Band cutoffs are configurable.** Changing the scale would invalidate
every stored `HealthSnapshot` and every chart axis; moving the cutoffs does not.

**HR-7 Publishing freezes a version.** Scores reference the version that produced them.
`HealthSnapshot` gains a nullable FK to it. Old snapshots are never recomputed and never
rewritten.

**HR-8 On publish, today's scores recompute immediately; history is untouched.**

**HR-9 `health_score_override` still wins** over any rubric, at any level. It records that a
human decided, and a rubric change must not quietly overwrite that.

**HR-10 Resolution order:** segment rubric (highest `priority` wins ties) → tenant default. A
record matching no segment rubric gets the default. Tie-breaking is on an explicit integer, never
on name or id — nobody can explain an id tie-break in a QBR.

**HR-11 Every existing tenant is seeded with a "Alfred default" rubric reproducing today's
exact numbers.** No score moves on deploy. Non-negotiable.

**HR-12 Rubrics are soft-archived, never hard-deleted**, or versioned history becomes
unreadable.

**HR-13 A new capability, `manage_health_rubric`,** gates every write. Not folded into
`manage_org_settings`: the CS leader who tunes a rubric is usually not the person who manages
currency and billing.

**HR-14 Every publish is audited** (`SOC2:LOG-01`) with the version number and the component
keys that changed. The rubric definition is tenant configuration, not customer data, so it may
appear in audit metadata — but no customer name or score ever does.

**HR-15 NPS, CSAT and CES ship in the catalogue, off by default** (HR-11 requires this: on by
default would move every existing score).

**HR-16 CSM Pulse and Renewal Proximity also ship, off by default.** Both read one stored field
and need no new query path.

**HR-17 A dry run is mandatory before publish in the UI**, and available as an endpoint. The
rubric is a pure function, so re-scoring a book is cheap; this is what makes the feature safe to
hand to a non-engineer.

**HR-18 Segment membership for rubric binding is evaluated as the organisation itself**, through
the `SystemActor` principal that already exists for whole-workspace jobs. See §6. This was written
up as the one genuinely hard problem in the design; it was not one, and nothing is added to
`services/segments`.

---

## 4. Data model

New Django app `services/health`. Configuration lives there; `customers/health.py` stays the
pure scorer. Cross-app FKs use Django's lazy string form (`"segments.Segment"`) to avoid an
import cycle — `customers` → `health` → `segments` → `customers` is circular at import time but
fine as strings.

```
Rubric                      the working definition an admin edits
  organisation      FK accounts.Organisation
  name              CharField
  applies_to        organization | account              (HR-2; only "organization" in D1)
  segment           FK segments.Segment, null           null = the tenant default
  priority          PositiveSmallInteger, default 0     (HR-10)
  is_archived       Boolean, default False              (HR-12)
  band_good_min     Decimal, default 7.0                (HR-6)
  band_average_min  Decimal, default 4.0
  created_by, created_at, updated_at

  constraint: one non-archived rubric with segment IS NULL per (organisation, applies_to)
  constraint: band_good_min > band_average_min

RubricComponent             the working component set
  rubric            FK Rubric
  key               CharField, validated against the catalogue
  weight            Decimal, > 0                        (HR-4)
  when_missing      exclude | zero | neutral            (HR-5)
  settings          JSONField, validated per catalogue entry
  position          PositiveSmallInteger

  constraint: unique (rubric, key)

RubricVersion               an immutable published snapshot      (HR-7)
  rubric            FK Rubric, related_name="versions"
  number            PositiveInteger, unique per rubric
  band_good_min, band_average_min     copied at publish
  note              TextField, blank                    why it changed
  published_by, published_at

RubricVersionComponent      frozen copy of the components at publish
  version           FK RubricVersion
  key, weight, when_missing, settings, position
```

Working rows and frozen rows are **two tables, not one with a nullable version FK**. The nullable
form is shorter and reads as a puzzle; two tables make "what is live" and "what is being edited"
obvious at a glance, which matters more in a model somebody reads once a year.

`customers.HealthSnapshot` gains:

```
rubric_version    FK "health.RubricVersion", null=True, on_delete=PROTECT
```

Null means "scored before this feature existed". `PROTECT` plus HR-12 means a referenced version
can never disappear.

---

## 5. The catalogue

`services/health/catalogue.py`, following the existing registry pattern. Each entry declares its
key, label, description, which record types it applies to, the inputs it needs, a `ratio()`
function, and a settings schema with defaults and bounds.

| Key | Label | Input | Ratio | Settings | Default |
|---|---|---|---|---|---|
| `customer_touch` | Customer Touch | `days_since_touch` | `1 - days/horizon` | `horizon_days` (90) | **on**, 4.0 |
| `ai_pulse` | AI Pulse | `ai_pulse_value` | 1-5 normalised | — | **on**, 2.0 |
| `licence_utilization` | Licence Utilization | seats | `active/contracted`, capped | — | **on**, 2.0 |
| `adoption` | Aggregate Adoption | products | `products/target` | `target_products` (4) | **on**, 1.5 |
| `support_tickets` | Support Tickets Volume | `open_ticket_count` | `1 - open/ceiling` | `ticket_ceiling` (20) | **on**, 0.5 |
| `csm_pulse` | CSM Pulse | `csm_pulse_score` | 1-5 normalised | — | off |
| `nps` | NPS | `nps_score` | `(nps + 100) / 200` | — | off |
| `csat` | CSAT | `csat_score` | `score / 100` | — | off |
| `ces` | CES | `ces_percentage` | **see below** | — | off |
| `renewal_proximity` | Contract Runway | `renewal_date` / `contract_end_date` | `days_remaining / horizon`, capped | `horizon_days` (365) | off |

The first five reproduce today's behaviour exactly (HR-11).

**CES polarity is an open question — do not implement it on a guess.** `ces_percentage` is
documented only as `"0-100 (%)"`. Customer Effort Score conventionally runs *lower effort is
better*, which would make the ratio `1 - score/100`; but a field named "percentage" in this
schema may well mean "% who found it easy", which is `score/100`. These are opposite. §13 carries
this as the one blocking question.

**Renewal Proximity is deliberately named "Contract Runway" in the UI.** It scores time remaining
on the contract, not urgency: a customer eleven months out is more secure than one two weeks out
with nothing booked. A record with no renewal date is unmeasurable (HR-5 then applies).

---

## 6. Resolution, and the viewer-scoping problem

`services/health/resolve.py`.

For a set of records of one type in one tenant:

1. Candidate rubrics = non-archived, published at least once, `applies_to` matching.
2. For each segment rubric, in descending `priority`, take the ids of its members.
3. First match wins; everything unmatched gets the tenant default (HR-10).

**The hard part.** `services/segments/evaluate.py` exposes `members_queryset(segment, user, *,
today)` and `member_ids(segment, user, *, today)` — **every path is scoped to a viewer**, by
design, so a segment only ever yields records its viewer may open.

A health score must not depend on who is looking. If rubric selection ran through a viewer-scoped
membership call, the same Organization would score differently for a CSM and an admin, and
`HealthSnapshot` would record whichever viewer happened to trigger the write. That is a
correctness bug, not a performance one.

**Resolved — and not by a new unscoped function** (amended 2026-10-28). This section first
required adding `evaluate.all_member_ids(segment, *, today)` to `services/segments`. That was the
wrong fix twice over:

1. Viewer-scoping in that module is threaded *inside* the rule compiler, not just around the outer
   queryset. `compiler.py:124` compiles the open-ticket count as the tickets "that `user` may read
   under the department rule"; `compiler.py:425` scopes rules that name records by id. An unscoped
   outer entry point would have read as whole-tenant while still narrowing by whoever was passed in
   — the worst kind of wrong, because it would have looked right.
2. The codebase already answers "a job that is the whole workspace, not a person":
   `customers.scoping.SystemActor`. Its docstring is this problem, word for word — "picking 'some
   admin' to impersonate would tie a job to whichever person happens to hold a role. This is the
   honest alternative: a principal that *is* the organisation, sees all of it, and can never be
   confused with a person." The nightly metric snapshots, Brain's company scope,
   `attributes/fill.py`, `work/sources.py` and `agents/evidence.py` all read the book this way.

**What ships:** `services/health/resolve.py` holds `members_for_rubric(segment, *, today)`, one call
to the existing `evaluate.member_ids(segment, SystemActor(segment.organisation), today=today)`. Two
small changes let the compiler run as that principal: `SystemActor` gains `organisation_id` (the
same fact as `organisation`, under the name the compiler reads), and `visible_tickets` gains the
`SystemActor` branch `activity_tracking.readable` already had — the organisation belongs to no
department and reads every department's. `function` stays absent from `SystemActor` on purpose, so
a rule that asks a job for its department fails loudly instead of quietly narrowing.

The product consequence is worth saying out loud in the UI: **binding a rubric to a segment is a
tenant-wide statement**, evaluated over all records — not over the admin's own book, and not over
the segment owner's. The segment owner's role, department, position in the org chart,
`view_all_accounts` capability and active state change nothing about which records a rubric covers.
That is what makes a score explainable: two people looking at the same Organization see it scored
out of the same things.

**Performance.** Resolution must not run per row. For a page of 25 records, resolve by computing
each segment rubric's id set **once per request** (bounded: a handful of rubrics per tenant),
building an id → rubric map in Python, then scoring. That is O(rubrics) queries per page, not
O(rows). `with_health_inputs` keeps its job of annotating the inputs.

**Input annotation.** The catalogue is fixed and small, so `with_health_inputs` annotates the
union of inputs required by the rubrics actually in play for that request, not the full superset.
`services/organizations/book.py` already drops the CSAT prefetch when no row reads it, so there
is precedent for conditional annotation in this codebase; follow it rather than widening every
list query.

---

## 7. Scoring changes

`services/customers/health.py` keeps its shape and loses its hard-coded tuple.

- `COMPONENTS` is no longer a module constant; `breakdown_from` takes a resolved version.
- `MAX_SCORE` stays `Decimal("10.0")`.
- The `assert` on weights is deleted (HR-4); normalisation is by total weight of the components
  that were measurable, which is what `score_from` already does.
- `when_missing` is applied **before** apportionment: `zero` yields ratio `0.0` and `neutral`
  yields `0.5`, both of which are *measured* values and participate in the denominator;
  `exclude` yields `None` and drops out, exactly as today.
- `_allocate_points` is untouched.
- Thresholds come from each component's `settings`, not from module constants. The constants stay
  in the catalogue as defaults so the seeded rubric reproduces them.
- `health_category_for()` takes the version's band cutoffs rather than reading
  `Customer.HEALTH_THRESHOLDS`. The class attribute stays as the seed default.

Signature becomes roughly `breakdown_from(version, *, **inputs)`, still running no queries.

---

## 8. Preview (HR-17)

`POST /api/v1/health/rubrics/<id>/preview/` scores the tenant's book under the **working**
definition without publishing, and returns:

- the band distribution before and after,
- the count that moved band in each direction,
- the twenty largest movers, by absolute change, with record name, old and new score and band.

Because the scorer is pure, this is one annotated queryset and a loop. It is capped at the
tenant's live records and paginated for the movers list. The preview must say explicitly that
overridden records (HR-9) are excluded from the movement counts, or the numbers will be read as
wrong.

---

## 9. API contract

Mounted at `/api/v1/health/`. Full request and response shapes go in the API plan; the surface is:

| Call | Capability | Purpose |
|---|---|---|
| `GET catalogue/` | any member | Catalogue entries, their settings schemas and defaults |
| `GET rubrics/?applies_to=&include_archived=` | any member | List; read is open so a CSM can see why a score is what it is |
| `POST rubrics/` | `manage_health_rubric` | Create (name, applies_to, optional segment, priority) |
| `GET rubrics/<id>/` | any member | Working definition, components, bands, latest version |
| `PATCH rubrics/<id>/` | `manage_health_rubric` | Name, segment, priority, bands |
| `PUT rubrics/<id>/components/` | `manage_health_rubric` | Replace the working component set wholesale |
| `POST rubrics/<id>/preview/` | `manage_health_rubric` | Dry run (§8) |
| `POST rubrics/<id>/publish/` | `manage_health_rubric` | Freeze a version, recompute today, audit |
| `GET rubrics/<id>/versions/` | any member | Version history with notes and published_by |
| `DELETE rubrics/<id>/` | `manage_health_rubric` | Archive (HR-12); refused for the tenant default |

Components are replaced wholesale rather than patched individually: a rubric is read as one
thing, and per-row PATCH invites a half-saved scorecard.

The existing health breakdown responses gain `rubric: {id, name, version}` so the UI can say
which scorecard produced a number. `HealthBreakdown.tsx` currently has nowhere to put that.

---

## 10. Migration and seeding (HR-11)

1. Schema migrations for the four new tables and `HealthSnapshot.rubric_version`.
2. A data migration creating, for every existing tenant, one rubric named "Alfred default"
   (`applies_to="organization"`, HR-2) with the five current components at their current weights
   and thresholds, `when_missing="exclude"`, bands at 7.0 / 4.0, published immediately as
   version 1.
3. Existing `HealthSnapshot` rows keep `rubric_version = NULL`. They are not backfilled: nobody
   knows which definition produced them, and inventing one would be a lie in a history table.

Verification for the implementation plan: a test that scores a fixture book under the seeded
default and asserts the scores are **byte-identical** to the pre-change rubric. That test is the
gate on HR-11.

---

## 11. Frontend (`react-ts-app`)

Existing conventions: `src/pages/settings/<Name>Page.tsx` with a sibling `.test.tsx`, a feature
slice in `src/features/`, and `WorkspaceSettingsLayout.tsx` for the settings shell.
`AIAttributesPage.tsx` is the closest analogue — admin-defined, typed, per-tenant — and should be
read first for layout and table idiom.

**New: `src/pages/settings/HealthScoringPage.tsx`**

- A list of rubrics: the default first, then segment rubrics ordered by priority, each showing
  its segment, priority, last published version and date. Archived hidden behind a toggle.
- No record-type tabs in D1 (HR-2): the page is Organizations. The route is shaped as a tab
  parent anyway, so D2 adds Accounts as a sibling rather than restructuring the page.

**New: `src/pages/settings/health/RubricEditor.tsx`**

- One row per catalogue entry: on/off, weight input, a live **normalised share** percentage
  recomputed as weights change (HR-4 means raw weights are meaningless on their own — the share
  is the number an admin is actually reasoning about), threshold inputs from the settings schema,
  and the missing-data select.
- A band editor: two cutoffs on a 0-10 strip, with the constraint `good > average` enforced in
  the UI and again server-side.
- Footer: **Preview changes** and **Publish**. Publish is disabled until a preview has been run
  in the current edit session — this is the UI half of HR-17.

**New: `src/pages/settings/health/PreviewDrawer.tsx`**

- Before/after band distribution, movement counts, and the movers table.
- A plain sentence stating that overridden records are excluded.

**New: `src/pages/settings/health/VersionHistory.tsx`**

- Versions newest first with note, who published, and a component-level diff against the previous
  version.

**Changed: `src/components/organizations/detail/HealthBreakdown.tsx`**

- Show which rubric and version produced the score. This is the smallest change with the largest
  support payoff: "why is this 6.2" currently has no answer visible anywhere.

**Changed: `src/features/health/healthSlice.ts`** — rubric CRUD, preview and publish thunks.

**Changed: `src/pages/dashboard/tabs/health-overview/charts/HealthChangeOverTimeStacked.tsx`** —
draw a marker where a rubric version changed, so a step in the trend is explained rather than
investigated. This is the visible payoff of HR-7 and the reason not to recompute history.

---

## 12. Testing

Per the project's three tiers, all required:

**Unit** (`services/health/tests/`, `SimpleTestCase` where no DB is needed)
- Each catalogue entry's `ratio()` at its boundaries, including `None` inputs.
- `when_missing` across all three policies, including that `zero` and `neutral` stay in the
  denominator while `exclude` leaves it.
- Weight normalisation: arbitrary weights, a single component, a component of weight 0 rejected.
- Largest-remainder apportionment still sums to the headline under configurable weights — port
  the existing regression case.
- Band mapping at exactly 7.0 and exactly 4.0.
- Settings-schema validation rejects out-of-bounds thresholds.

**Integration** (`APITestCase`)
- Every endpoint's shape against §9.
- `manage_health_rubric` enforced on all writes; a member without it gets 403, reads still 200.
- Archiving the tenant default is refused.
- Publish creates exactly one version, copies components, recomputes today's scores, leaves
  `HealthSnapshot` untouched, and writes one audit row.
- A record with `health_score_override` is unchanged by publish (HR-9).
- Two segment rubrics matching one record: higher `priority` wins (HR-10).
- **Query-count assertions on the list endpoints** — the regression this design is most exposed
  to is resolution going per-row. Pin the counts.

**End-to-end** (`e2e/test_health_rubric_flow.py`, `LiveServerTestCase`)
- Admin creates a segment rubric, edits components, previews, publishes; a record in the segment
  scores under the new rubric while one outside it keeps the default; the snapshot written
  afterwards carries the new version; the version history reads back.

**Frontend** — `.test.tsx` beside each new component, per existing convention, plus an
`src/e2e/` flow mirroring the above.

---

## 13. Open questions

1. **CES polarity (blocking).** Is `ces_percentage` "effort" (lower is better) or "% who found it
   easy" (higher is better)? §5 cannot be implemented without this. Everything else in the
   catalogue can ship while it is settled.
2. Should a segment rubric be allowed to bind to a segment whose rules reference health itself?
   That is circular. Recommend: refuse at validation time rather than detect at runtime.
3. Should publishing be rate-limited? A tenant republishing hourly makes the version marker on the
   trend chart unreadable. Recommend: no hard limit, but surface the version count in the UI.

---

## 14. Out of scope

- **The Account scorecard (HR-2), which is delivery 2.** It introduces a computed score where
  there is none today, so it needs its own answer to "what happens to every stored 5.0" and its
  own default built from the entries Accounts can actually feed: touch, AI pulse, tickets, CSM
  pulse, NPS, CSAT and contract runway. The catalogue already declares all of that.
  *Shipped 2026-11-03* (revenact-backend #192): the Account default is created as a **draft**, so
  every stored score stands until an admin previews and publishes it, and there is no
  shipped-default fallback for Accounts. See `revenact-backend
  docs/superpowers/plans/2026-11-03-health-rubric-accounts.md`.
- Per-record rubric pinning (HR-1, dropped on purpose).
- A formula language, or components referencing custom fields, AI attributes or custom objects
  (HR-3). The catalogue is designed to grow by adding entries; revisit only if real tenants ask
  for an input that cannot be an entry.
- Recomputing or backfilling historical snapshots (HR-7).
- Changing the 0-10 scale (HR-6).
- Anomaly- and activity-derived components: both need aggregation rather than one stored field,
  and belong in a later delivery.
