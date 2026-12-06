# Configurable health rubric, delivery 1 ("The rubric"): Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for
> tracking.

**Goal:** A tenant's admin defines what their health score is made of. Components come from a fixed
catalogue; the admin switches them on, weights them, tunes their thresholds, chooses what happens when one
has no data, and moves the Good/Average/Poor cutoffs. Rubrics score **Organizations only in this delivery**
(HR-2, HRA-13: Accounts have no computed health today, so a scorecard for them introduces a score rather
than configuring one, and belongs in D2 with its own migration story). Scorecards are per record type,
and a tenant may add rubrics bound to a segment. Publishing freezes a version; `HealthSnapshot` records which
version produced it and old rows are never rewritten. On deploy nobody's score moves.

**Architecture:** A new app `services/health` holds configuration — `Rubric` and `RubricComponent` (the
working definition), `RubricVersion` and `RubricVersionComponent` (the frozen copy), a `catalogue.py`
registry in the shape of `segments/registry.py`, and `resolve.py`. `services/customers/health.py` stays the
pure, query-free scorer and loses its module-level `COMPONENTS` tuple, taking a resolved version instead.
`customers.HealthSnapshot` gains a nullable `PROTECT` FK to `health.RubricVersion`. `services/segments`
gains one deliberately unscoped membership function. Cross-app FKs are lazy strings: `customers` → `health`
→ `segments` → `customers` is circular at import time.

**Tech Stack:** Python 3.13, Django 5.2, DRF 3.18, Postgres 16 (CI/prod; local may be 15). Tests:
`django.test`, `rest_framework.test`, `LiveServerTestCase` + `e2e/http.py`. **No new dependency, no new env
var.**

**Spec:** react-ts-app `docs/superpowers/specs/2026-10-27-health-rubric-design.md`, decisions HR-1 to HR-18.
**Binding contract:** `docs/superpowers/plans/2026-10-27-health-rubric-api.md` (this repo). Read its "What
the merged code does today" and "Decisions narrowing the spec" (HRA-1 to HRA-12) before any task; every
decision there is a requirement here.

## Global Constraints

- Work on branch `feat/health-rubric`, cut from main `15042d8`. Never merge, never open a PR, never touch
  the servers on ports 8000 or 5173 (the owner uses them).
- Python: `PY=venv/bin/python`. Ruff: `venv/bin/ruff`.
- `.env` points at the shared dev database: **never migrate it, never write to it.** Tests use their own
  test database; read-only shell queries are fine.
- Run tests as `$PY manage.py test <labels> --parallel auto --noinput`. Never the whole suite serially (it
  passes the 30-minute mark). The last task runs it once with `--parallel auto`.
- Lint before each commit: `venv/bin/ruff check . && venv/bin/ruff format --check .` (`ruff format` also
  formats Python blocks inside Markdown; run `venv/bin/ruff format .` if the check fails, docs included).
- Every commit message is a conventional commit (`commit-messages` skill) and ends with exactly
  `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`. Stage explicit paths (`git add <paths>`, `git rm`
  for deletions); never `git add -A` or `git add .`. Never `git stash` (shared across worktrees).
- Every visibility filter and gate carries `# SOC2:AUTH-02`; every audited write `# SOC2:LOG-01`;
  minimisation `# SOC2:DATA-04`. **Never** a customer name, id or score in audit metadata or a log line.
- **Postgres 16:** no visibility rule may be a join made unique with `DISTINCT`; use plain column filters or
  `id IN (subquery)`.
- **The three invariants of `customers/health.py` survive this change** (spec §2): it runs no queries, an
  unmeasurable component is dropped and the remainder rescaled, and points use largest-remainder
  apportionment. Each has a test already; none may be weakened.
- **HR-11 is the gate.** No score moves on deploy. Task 12 proves it.
- User-facing sentences are exactly the contract's. No em dash in any sentence a person reads.

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `services/health/__init__.py`, `apps.py` | create | the app |
| `services/health/catalogue.py` | create | the ten entries, their ratios and settings schemas (spec §5) |
| `services/health/models.py`, `migrations/0001_initial.py` | create | `Rubric`, `RubricComponent`, `RubricVersion`, `RubricVersionComponent` |
| `services/health/resolve.py` | create | segment-then-default resolution, batched per request (HR-10) |
| `services/health/publish.py` | create | freeze a version, recompute today, audit |
| `services/health/preview.py` | create | the dry run (HRA-8) |
| `services/health/serializers.py`, `views.py`, `urls.py` | create | the contract |
| `services/health/access.py` | create | `manage_health_rubric` gate |
| `config/urls.py` | modify | mount `/api/v1/health/` |
| `services/accounts/models.py`, `migrations/` | modify | the new capability in the Admin system role |
| `services/segments/evaluate.py` | modify | `all_member_ids`, deliberately unscoped (HRA-3) |
| `services/customers/health.py` | modify | version-driven scoring; `COMPONENTS` and the weight `assert` go |
| `services/customers/models.py`, `migrations/` | modify | `HealthSnapshot.rubric_version`; `health_category_for` takes cutoffs; `with_health_inputs` conditional |
| `services/customers/migrations/00XX_seed_default_rubrics.py` | create | HR-11 data migration |
| `services/customers/serializers.py` | modify | `rubric` on breakdowns, `rubric_version` on snapshots |
| `services/organizations/book.py` | modify | pass resolved rubrics through the book query |
| `services/customers/management/commands/run_health_maintenance.py` | modify | resolve per record type, stamp the version |
| tests | create/modify | listed per task |
| `e2e/test_health_rubric_flow.py` | create | the journey |
| docs | modify | Task 15 |

## Tasks

### Task 1 — The app and the catalogue

- [x] Create `services/health` (app config, added to `INSTALLED_APPS` after `services.segments`).
- [x] `catalogue.py`: a frozen `CatalogueEntry` dataclass (key, label, description, applies_to, inputs,
      `ratio` callable, settings schema, `default_weight`, `default_enabled`, `available`) and the ten
      entries of spec §5. The first five reproduce today's maths exactly, reading their thresholds from
      `settings` with the current module constants as defaults.
- [x] `ces` is registered with `available=False` and `unavailable_reason` (spec §13.1 unresolved).
- [x] **Tests** (`SimpleTestCase`): every entry's `ratio()` at 0, 1, mid, out-of-range and `None`; the five
      ported entries match the current `health.py` functions for a table of inputs; settings-schema bounds
      reject out-of-range values; `ces` cannot be enabled.

### Task 2 — Models and migration

- [x] The four models of spec §4, with the two constraints (one non-archived default per
      `(organisation, applies_to)`; `band_good_min > band_average_min`) and `unique (rubric, key)`.
- [x] `applies_to` is validated to `organization` in this delivery (HRA-13). The column keeps both choices
      so D2 adds Accounts without a schema change; only the serializer refuses.
- [x] Lazy string FKs for `segments.Segment` (HRA-1).
- [x] **Tests**: constraints fire; a second default is refused; archiving frees the constraint; a rubric with
      no published version reports `status == "draft"`.

### Task 3 — The capability

- [x] Add `manage_health_rubric` to the capability vocabulary beside `manage_org_settings` and siblings, and
      to the `Admin` system role for every existing tenant (data migration).
- [x] ~~`services/health/access.py`~~ → `accounts/permissions.CanManageHealthRubric`. The gate lives beside its five siblings rather than in this app: that is where the vocabulary is defined and where every view already looks. The 403-on-write half of HRA-2 is proved in Task 8, where the views exist.
- [x] **Tests**: a member without it is 403 on every write and 200 on every read (HRA-2); Admin has it after
      migration.

### Task 4 — Tenant-wide segment membership — **done** (amended)

**The plan was wrong here and this task shipped differently.** It called for a new unscoped
`segments/evaluate.all_member_ids`. `services/segments` needs no change at all: the viewer-scoped
API already gives the right answer when asked as the right principal, and
`customers.scoping.SystemActor` — "an organisation acting as itself", the principal the nightly
metric snapshots, Brain's company scope, `attributes/fill.py`, `work/sources.py` and
`agents/evidence.py` already read the book as — *is* that principal. See HRA-3 and spec §6, both
amended.

- [x] `services/health/resolve.py`: `members_for_rubric(segment, *, today)`, a thin call to the
      existing `evaluate.member_ids(segment, SystemActor(segment.organisation), today=today)`, plus
      `resolution_actor(organisation)`. Carries the `# SOC2:AUTH-02` note saying it deliberately
      returns ids beyond any one person's book and must not reach a response.
- [x] `customers/scoping.py`: `SystemActor` gains an `organisation_id` property. The segment
      compiler reads that name on every compile (`registry.attributes_for`) and again in `_parent`.
      Same fact as `organisation`, which it already carried; `function` stays deliberately absent so
      a rule that asks a job for its department still fails loudly.
- [x] `customers/personal.py`: `visible_tickets` gets a `SystemActor` branch, mirroring the one
      `activity_tracking.readable` has had all along — the organisation belongs to no department and
      reads every department's. **No person's rights move**: unlike `visible_tasks`,
      `view_all_accounts` still does not widen this rule, and no caller reached it with a
      `SystemActor` before today.
- [x] **Tests** (`services/health/tests/test_resolve.py`, 17): it covers records the segment's owner
      cannot open while `member_ids` for that owner still does not; the answer is identical for three
      different segment owners and unchanged when an owner is deactivated; a departmental ticket rule
      does not narrow it; a pin the owner cannot open stands, one from another tenant does not;
      exclusions still win; another tenant is never included; and a grep test over `services/` that
      no `views.py` or `serializers.py` calls it.

**What this deletes.** The owner's role, department, org-chart position, `view_all_accounts`
capability and active state are all out of the question, so neither of the two wrinkle-closers the
owner-based design needed (bind-time capability validation, pause-to-default on an inactive owner) is
built, and there is no new unscoped function to contain.

### Task 5 — Version-driven scoring — **done**

- [x] `customers/health.py`: `breakdown_from(components, inputs)`. `COMPONENTS`, `COMPONENTS_BY_KEY`,
      the weight `assert`, the five private ratio functions and their four module constants are gone;
      `MAX_SCORE`, `_allocate_points`, `_round`, `_exact_points`, `ComponentScore` and `score_from`
      stay.
- [x] **Signature deviation.** The plan said `breakdown_from(version, **inputs)`. It takes a sequence
      of components and an inputs *mapping* instead, for two reasons. Handed a version it would have
      to walk `version.components`, so it could no longer promise to be query-free unless every caller
      remembered to prefetch — and query-free is one of the three invariants this task is supposed to
      keep. And Task 9's preview scores the **working** definition, whose rows are `RubricComponent`,
      not `RubricVersionComponent`; a function typed on a published version could only do that by
      fabricating one. Both model rows duck-type to the shape, so nothing converts on the normal path.
- [x] `catalogue.ScoringComponent` for the callers that have no rows at all, and
      `catalogue.default_components()` — today's five, at today's weights and thresholds, with no
      database involved.
- [x] `customers/health.default_breakdown_from(inputs)` and `Customer.health_breakdown` built on it.
      The bridge until Task 13 threads a resolved version through the model and the serializers: every
      existing caller scores exactly what it scored before, which is HR-11 stated as code.
- [x] `when_missing` applied before apportionment: `zero` → `0.0`, `neutral` → `0.5`, both measured and
      both in the denominator; `exclude` → `None` and dropped (HR-5). `ComponentScore.imputed` says
      which of those a ratio is, so the UI can read "no data, counted as zero" rather than imply a
      measurement. **Not serialized yet** — response shape is Task 13's and HRA-5's.
- [x] Thresholds come from each component's `settings`, layered over the entry's defaults so a row
      stored before a threshold existed still scores.
- [x] Two stored-row cases a hard-coded rubric never had, both excluded *whatever* `when_missing`
      says, because counting an uncomputable component as zero or neutral would be inventing a
      number: a **retired key** (`RubricComponent.key` carries no `choices` on purpose) and an
      **unavailable entry** (`ces` raises by design; a stored row must not turn that trip-wire into a
      nightly job that dies per tenant).
- [x] **`points` semantics unchanged.** Points stay out of each component's own raw weight, so
      `test_an_unmeasured_component_makes_the_score_exceed_the_visible_points` still passes untouched.
      Normalising them onto the 0–10 scale would have made the rows always sum to the score, which is
      tempting now that weights are arbitrary — but it is a product change to what the breakdown
      displays, and HRA-5 already answers it: a row shows its `share` of the enabled total beside its
      weight. Left to the spec rather than decided here.
- [x] **Tests** (`services/customers/tests/test_health.py`, 51): every pre-existing test ported and
      passing, now driven through `default_components()`; the three invariants each keep a named test
      (query-free — `StoredRowTests` scores unsaved model rows inside a `SimpleTestCase`, where any
      database access raises; rescale — `test_rescales_to_the_weight_actually_measured`;
      apportionment — the sweep over 11×10×7 input combinations); arbitrary weights normalise, and only
      their proportions matter; a single component scores out of itself; an empty rubric scores `None`
      rather than dividing by zero; all three `when_missing` policies plus an unrecognised one.
- [x] **The HR-11 reference table is now frozen** (`services/health/tests/test_catalogue.py`). That
      file's `PortedEntriesMatchTodayTests` compared the catalogue against the private functions this
      task deletes, exactly as its docstring said it would until Task 5. The expected values are now
      literals captured from `HEAD:services/customers/health.py` at full float precision before the
      deletion — a stronger test, because two live code paths can drift together and a frozen table
      cannot drift at all. A companion test pins the three threshold defaults those values were
      produced at, so a changed default cannot quietly make the table a test of nothing.

### Task 6 — Resolution — **done**

- [x] `health/resolve.rubrics_for(organisation, applies_to, record_ids, *, today)` → `{record_id:
      RubricVersion}`. Segment rubrics by `priority` descending, first match wins, remainder to the
      default (HR-10).
- [x] `health/resolve.latest_versions(rubrics)`: `{rubric_id: RubricVersion}` in **one** query rather
      than `rubric.latest_version` per rubric. A rubric absent from it has never been published and so
      never resolves — HRA-6's "a draft is not resolvable" enforced rather than remembered.
- [x] `members_for_rubric` gains `limit_to`. Resolution for a page of 25 asks the segment about those
      25 ids only, so a tenant with forty thousand matching records does not read forty thousand ids
      to colour one screen. The full-book paths (nightly, re-score) leave it out and get the tenant.
- [x] An id that resolves to nothing is **absent** from the result rather than mapped to `None` —
      either the tenant has no published default yet, or the id is not theirs. Callers read `.get()`.
- [x] **Tests** (18 more in `test_resolve.py`, 35 in the file): the default takes the remainder; a
      segment rubric beats it for its members; the higher priority wins when two match, and a tie is
      refused by the database so "first match wins" is a complete rule; the newest published version
      is the one that resolves; a draft never resolves; an archived rubric never resolves; a tenant
      with no published default resolves nothing for the rest; another tenant's and the other record
      type's rubrics are not candidates; no records costs no queries; duplicate ids are asked once;
      and a segment rubric covers records its own owner cannot open (HRA-3, now through resolution).
- [x] **Query counts**, four tests rather than one: a page of 25 costs *exactly* what a page of 2
      costs; one segment rubric resolves in **exactly 4 queries** (pinned to the number, not bounded
      loosely, so a per-rubric or per-row regression fails here rather than merely running slower);
      adding a segment rubric adds at most 3; and the SQL is checked to confirm membership really was
      narrowed to the records asked about rather than `limit_to` being ignored.

### Task 7 — Inputs and the band cutoffs — **done**

- [x] `catalogue.inputs_for(components)`: the union of input names a set of configured components reads.
      A retired or unavailable entry contributes nothing, because `breakdown_from` will not call its
      ratio either — the two have to agree or a page pays for an input nobody reads.
- [x] `with_health_inputs(queryset, *, needs=None)`. **Only two of the catalogue's inputs cost
      anything** (`ANNOTATED_HEALTH_INPUTS`: the last touch and the open-ticket count, both related-row
      figures); every other input is a plain column, which is what makes this small. `needs` gates
      those two and drops the CSAT prefetch, since nothing in the catalogue reads survey rows — they
      are for `csat_breakdown`, which this function has always bundled as a convenience. That is the
      same saving `organizations/book.py:274` already takes by hand with `.prefetch_related(None)`,
      made sayable rather than undone afterwards.
- [x] `Customer.health_inputs(today=None, needs=None)` gates the same two, in the **other** place they
      can be paid for: the per-row fallback when the annotation is absent. Gating the annotation alone
      would have moved the cost rather than removed it. A gated-out input is **absent** from the
      mapping rather than present as `None`, so a component reading one it was not promised is
      unmeasurable rather than scored against a zero nobody computed.
- [x] `health_inputs` now supplies all twelve inputs the catalogue can read, not the seven the
      hard-coded rubric needed: `csm_pulse_score`, `nps_score`, `csat_score`, `ces_percentage` and
      `days_to_renewal` were previously absent, so the five newer entries would have been silently
      unmeasurable on every record. All five are plain columns (`renewal_date` for the last).
- [x] `health_category_for(score, *, good_min=None, average_min=None)`. Both cutoffs are inclusive
      lower bounds; the database guarantees `good_min > average_min`
      (`rubric_bands_are_ordered`), so the order of the two tests is the whole rule. The defaulted and
      configured paths are **one** piece of arithmetic rather than two that can disagree —
      `HEALTH_THRESHOLDS` is unpacked into the same two values the arguments supply.
      `Customer.HEALTH_THRESHOLDS` is now only the seed default, with a test saying so.
- [x] **Tests**: 21 in `services/customers/tests/test_health_inputs.py` — `needs=None` is byte-identical
      to before (both annotations, the prefetch, two queries); the seeded default annotates both and
      saves the prefetch query; a rubric with no ticket component produces no `customers_ticket` in the
      SQL; a rubric of plain columns annotates nothing; a skipped input runs **no fallback query**; the
      annotation is preferred over the fallback; `days_to_renewal` counts forward from today; and
      `inputs_for` over unions, retired keys, unavailable entries and the empty rubric. Plus 11 in
      `test_models.ConfiguredBandTests` — exactly `good_min`, just below it, exactly `average_min`,
      just below it, a demanding tenant, a forgiving one, a one-tenth-wide Average band that still has
      three outcomes, omitting both, and a string score coerced rather than compared as text.
- [x] **"Counts must not move"** is held by the tests that already existed:
      `test_views.py`'s `assertNumQueries(4)` (×2) and `assertNumQueries(5)` on the Organization health
      endpoints, and the Account endpoints' own. They are the ratchet, and the point of `needs=None`
      behaving exactly as before is that they keep passing untouched — they do. The "or lower" half
      arrives with Task 13, when the endpoints start passing `needs`.

### Task 8 — Serializers, views, urls — **done**

- [x] Seven routes, mounted at `/api/v1/health/`: the catalogue, the rubric list and create, the
      detail with `PATCH` and `DELETE`, `PUT .../components/`, and `.../versions/`. **Preview and
      publish are deliberately not here** — they are the two routes that compute over the whole book,
      and they land with Tasks 9 and 10 rather than as stubs.
- [x] Reads open to any member, writes gated on `manage_health_rubric`, **method-gated** on a shared
      `WriteNeedsCapability` base, the arrangement `accounts.OrganisationSettingsView` already uses.
      This is the half of HRA-2 that Task 3 could not prove: a CSM now has a test saying 200 on every
      read and 403 on every write.
- [x] `access.py`: the tenant is the whole boundary — a rubric is not a record, it is the rule every
      record is read by, so there is no per-person visibility to apply. Another tenant's id is a
      **404, not a 403**, on reads *and* writes (the capability check passes and scoping still
      refuses), because a 403 confirms the id exists.
- [x] `payloads.py` for the read shapes, `serializers.py` for write validation. Hand-built payloads
      for the reason `services/segments/payloads.py` gives: every shape here is nested or computed,
      and a ModelSerializer would be a field list plus five `SerializerMethodField`s.
- [x] `PUT .../components/` replaces wholesale (HRA-4), with every `400` the contract lists, and a
      refused request leaves the stored set untouched rather than half-replaced.
- [x] `applies_to` immutable (HRA-9) — **rejected, not ignored**, because an ignored field is a change
      the admin believes they made. Segment-referencing-health refused (HRA-10, on `health_score` and
      `health_category`). The tenant default cannot be archived (HRA-7).
- [x] **Three validations the contract did not list**, added because each would otherwise be a 500 or
      a silent wrong answer: a second default and a taken priority are caught in the serializer rather
      than by the `UniqueConstraint` (a constraint reaching the client is a 500); and a segment whose
      `kind` does not match `applies_to` is refused, because the Customer and Account id spaces
      overlap, so an account segment on an Organization rubric would silently score the wrong rows.
- [x] **Tests** (69 in `services/health/tests/test_views.py`): every shape asserted against the
      contract field for field — deliberately not against `payloads.py`, since a test that reads the
      code it tests proves only self-consistency; every `400`; the 404-not-403 on read and write; a
      CSM's 403 on all four write routes with the stored state checked afterwards; and two query-count
      tests on the list (four queries for one published rubric and for four, three for a draft-only
      list).
- [x] `docs/API_CONTRACTS.md`: a Status row and a full `## health` section, per the `api-contracts`
      skill.

**Two notes on the schema and the list envelope.**

- The list is `{count, results}` with no `next`/`previous`, deviating from the house pagination
  convention, and the deviation is documented in `API_CONTRACTS.md`. A tenant has a handful of
  scorecards and the order *is* the resolution rule, so paging it would hide the rule rather than
  save anything.
- `manage.py spectacular` reports `unable to guess serializer ... Ignoring view for now` for the
  health views. **Corrected in Task 16 after actually reading the generated schema:** that message
  is narrower than it sounds. Every route *is* in the schema — path, method, docstring description,
  `jwtAuth` security and status codes — and what is missing is only the response **body** schema,
  which renders as `description: No response body`. So the routes are discoverable and callable from
  the schema; their shapes are in `API_CONTRACTS.md`. This is the repo's existing state for
  APIView-based endpoints, not something this delivery introduced: 263 views across 30 apps are in
  it, including 15 in `customers` and 8 in `segments`. Not worth bending five views into
  `GenericAPIView` while 258 others stay as they are; worth a separate task that gives the whole
  repo `@extend_schema` responses.

### Task 9 — Preview — **done**

- [x] `health/preview.py`: `preview(rubric, *, today)` and `records_for(rubric, *, today)`, plus
      `POST .../rubrics/<id>/preview/`. Writes nothing.
- [x] **`records_for` is not `resolve.rubrics_for`**, and that is the task's one real design point.
      `rubrics_for` answers "what scores this record today", so it skips drafts — and previewing a
      draft is the whole point of the feature. So this asks the question the other way round and
      treats the rubric as if it were already live: the live book, narrowed to the segment's members
      if it has one, minus whatever a **higher-priority published** segment rubric already claims
      (every published segment rubric, for the default). A draft takes nothing from anybody.
- [x] `scored`, `overridden_excluded` and `unscorable` **partition** the resolved set, with a test
      asserting they sum to it. Overridden records are excluded because a publish leaves their scores
      exactly where they are (HR-9), so counting them as "unchanged" would pad the reassuring number
      with records the rubric does not govern.
- [x] A rubric with **no components** reports every record as `unscorable` rather than being refused:
      "this scorecard can score nothing" is the most useful thing a preview can say about a
      configuration mistake, and a 400 would say less.
- [x] `before` bands are the **published** version's, because those produced the band the admin is
      looking at; `after` bands are the working definition's. So moving a cutoff and previewing shows
      records changing band with no score moving at all — which is what moving a cutoff does. A test
      pins exactly that.
- [x] No `.only()` on the scoring queryset, deliberately: it would save bytes, not queries, and one
      field missed from the list becomes a deferred-field fetch per row — a silent N+1 traded for a
      smaller SELECT.
- [x] **A leak the Task 4 containment test caught.** `movers` names records, and
      `manage_health_rubric` is not `view_all_accounts` — a role a tenant invents can hold the one
      that edits scorecards without the one that widens which records a person may open, so the first
      draft would have handed that person the names and scores of records outside their book. The
      grep test written in Task 4 ("no new caller of `members_for_rubric`") fired the moment
      `preview.py` imported it, which is exactly what it was for. Fixed the way
      `segments.evaluate.hidden_count` already does it: every **count** stays tenant-wide, because a
      scorecard's effect on the book does not depend on who is looking; `movers` is narrowed to what
      the caller may open; and **`movers_hidden`** says how many were left out, so the list is
      visibly partial rather than quietly short. Contract amended with the reason.
- [x] **Tests** (42 in `services/health/tests/test_preview.py`). "Writes nothing" is proved three
      ways rather than asserted: every record is re-read and compared field by field (including
      `updated_at`), the payload is computed twice and must be identical, and the captured SQL is
      searched for any statement that is not a SELECT. Plus: the cost does not grow with the book; a
      draft previews; archived and churned records are out of the book; another tenant's never are;
      a published rival takes records and a draft rival does not; only a *higher*-priority rival
      takes them; the three populations partition; up/down/unchanged; the before and after
      distributions; moving a cutoff moves no score; movers carry the contract's fields, are the
      largest absolute changes either way, cap at twenty while the counts stay whole-population, and
      tie-break on the lower id; the endpoint's shape, a CSM's 403, another tenant's 404, an archived
      rubric's 404, and the endpoint writing nothing either. Plus
      `NamedMoversAreScopedTests`, which builds a tenant-invented role holding `manage_health_rubric`
      and **not** `view_all_accounts`, asserts that combination really exists, and then checks the
      counts cover the whole book while only openable movers are named, `movers_hidden` accounts for
      the rest, an admin sees them all, the endpoint scopes them too, and the unopenable record's
      name appears **nowhere** in the payload.
- [x] Two query-count tests: the cost does not grow with the book, and it is exactly six. The first
      warms the baseline before measuring — `User.has_capability` memoises on the user object, so a
      cold first call costs one query the next does not, and measuring from cold would hide a real
      per-row regression behind an inflated baseline.

### Task 10 — Publish — **done**

- [x] `health/publish.py`: `publish(rubric, *, actor, note, today)` and
      `POST .../rubrics/<id>/publish/`. One transaction, **under a row lock on the rubric** — two
      admins publishing at once would otherwise both read the same latest number and race for it.
      `one_row_per_version_number` is the backstop, but a constraint reaching the client is a 500,
      so the lock means the second publish queues and takes the next number.
- [x] `RubricVersion` + `RubricVersionComponent` frozen as a **copy**, bands, settings and
      `when_missing` included, so a later edit cannot rewrite what a published version said.
- [x] Recomputes `health_score` for every record that resolves to the rubric, through
      `resolve.rubrics_for` over the whole tenant — archived and churned included. *Corrected
      2026-10-30:* this first reused `preview.records_for`, the same population the admin had just
      previewed, which is the book only. But `Customer.resolved_rubric_version` resolves off-book
      records too, so an archived or churned record showed "version N+1" on its breakdown over a
      score version N produced, until the nightly job re-scored it. The preview still counts the
      book; `recomputed` can now exceed its `scored`. `bulk_update` in batches of 500, the shape
      `run_health_maintenance` uses. A record already at the right score is not rewritten, and one
      whose every component is unmeasurable keeps the score it has rather than dropping to zero for
      an empty CRM row — the rule `Customer.recalculate_health` has always followed.
- [x] `health_score_override` is never overwritten (HR-9), and `overrides_kept` reports how many.
- [x] `HealthSnapshot` left untouched (HR-7, HR-8), with a test that an existing snapshot still reads
      3.0 after today's number became 10.0. History is what the score *was*; recomputing it would
      rewrite the past to match a decision taken today.
- [x] Refused with `400 {"detail": ...}` when there are no unpublished changes or the working set is
      empty (HRA-6), and a refused publish writes **no** audit row. A moved band or threshold alone
      counts as a change and is enough to publish: nothing about any score moves, only what the
      scores are *called*, which is why the cutoffs are versioned at all.
- [x] One audit row carrying exactly `rubric_id`, `version`, `recomputed`, `overrides_kept`,
      `components_added`, `components_removed`, `components_reweighted`. A changed threshold or
      `when_missing` counts as a re-weight — the component still counts, and what changed is how much
      or on what terms. Three lists rather than one, because "support_tickets changed" does not say
      whether somebody switched it on, off, or doubled it, and those are different decisions to have
      to explain later.
- [x] **Tests** (36 in `services/health/tests/test_publish.py`): version numbering and one version
      per publish; components copied not referenced (different rows in a different table); editing or
      deleting the working set afterwards leaves the frozen copy intact; bands, settings and policy
      frozen; both refusals and both "a moved cutoff is enough" cases; rescoring the governed records
      only, with another tenant's and a segment rubric's non-members left alone and archived and
      churned records re-scored (score and label agree after a publish); an override kept; an unmeasurable record keeping its score; snapshots untouched; the
      endpoint's shape, the optional and overlong note, a CSM's 403, another tenant's and an archived
      rubric's 404; and the published version appearing in the history afterwards.
- [x] **The audit test is an exact key allow-list, not a value hunt.** Searching the metadata values
      for the customer's id fails on a coincidence in a fresh database — a pk of 1 collides with a
      version number of 1 — and would *pass* on a real leak once ids are bigger. The allow-list
      cannot be fooled either way, and is backed by checking the customer's name appears in neither
      the metadata nor `target_repr`, and that every component key named is a catalogue key.

### Task 11 — Snapshots and the nightly job — **done**

- [x] `HealthSnapshot.rubric_version`, nullable, **`PROTECT`** (migration
      `customers/0066`). PROTECT and not CASCADE or SET_NULL: a published version is the only
      explanation a historical score has, so deleting one must be refused rather than silently
      unexplaining a year of history. There is a test that `version.delete()` raises
      `ProtectedError` once a snapshot names it.
- [x] **Schema only, no data migration.** Existing rows stay null and are not backfilled (spec
      §10.3) — nobody knows which scorecard scored last March, because there were none then, and a
      backfill would have to invent an answer. The version marker on the trend chart is only worth
      drawing if it is true. The migration file says so in a comment.
- [x] **The task turned out to be bigger than written, and had to be.** The plan said "stamps the
      version it used" — but the version the nightly job *used* was nothing, because
      `recalculate_health` still scored on the shipped defaults via `Customer.health_breakdown`.
      Stamping a resolved version onto a score the defaults computed would have been a lie in the
      database, so making the recomputation rubric-driven belongs here rather than in Task 13.
- [x] `services/health/scoring.py`, the one place the three halves meet — resolution says which
      rubric governs a record, the frozen version says what it is made of, `customers.health` does
      the arithmetic. `by_tenant`, `versions_for`, `components_for_versions` and `scored_rows`. Every
      caller that re-scores more than one record goes through it, so none of them can disagree about
      which version produced a number.
- [x] **A tenant with no published rubric scores exactly as before**, on the catalogue's defaults,
      and its rows carry no version. Not a stopgap: it is what makes Task 12's seeding migration safe
      and HR-11 true on the day of deploy. Tested against `default_components()` rather than against
      a remembered number.
- [x] The frozen components do the scoring, never the edited ones — a score has to be explainable by
      the version it was stamped with.
- [x] `recalculate_health` rewritten onto `scored_rows`; its override, unmeasurable, unchanged and
      dry-run behaviour all unchanged, with tests.
- [x] `run_health_maintenance._capture` stamps `versions_for(queryset, today=...)` — one resolution
      for the whole book, O(tenants + rubrics), never per customer, through the same function the
      scores were computed with. Its Account batch is untouched, so an Account snapshot keeps
      `rubric_version` null (HRA-13), with a test.
- [x] **Tests** (19 in `services/health/tests/test_scoring.py`): the defaults path and that a draft
      does not take over; `versions_for` omitting an unresolved record rather than mapping it to
      `None`, so a caller stamps a null instead of claiming a version; a published default taking
      over; two tenants with different scorecards scoring identical records differently; a segment
      rubric outranking the default per record; tenant grouping and the empty queryset; the snapshot
      stamp agreeing with the score; null when nothing is published; Accounts always null; existing
      rows not backfilled; `PROTECT` holding; and the four `recalculate_health` behaviours.
- [x] One test needed fixing rather than the code: a `--dry-run` assertion failed because `publish()`
      had already re-scored the record, which is its job. The test now pushes the score back by hand
      first, or it would have been testing the publish and not the dry run.
- [ ] **Tests**: a snapshot written after a publish carries the new version; one written before carries null;
      a referenced version cannot be deleted.

### Task 12 — Seeding, and the HR-11 gate — **done**

- [x] `health/migrations/0002_seed_default_rubrics.py`: for every existing tenant, one rubric named
      "Alfred default" (`applies_to="organization"`, HRA-13) holding the five current components at
      their current weights and thresholds, `when_missing="exclude"`, bands 7.0 / 4.0, **published as
      version 1** — not left a draft, because a draft does not resolve, so a tenant holding one would
      fall back to the shipped defaults while their settings page described something that was not
      scoring their book. `published_by` is null: nobody chose this, it is what they already had.
- [x] Skips a tenant that already has a non-archived Organization default, so re-running is a no-op
      rather than a second default the constraint would refuse. An *archived* default does not block
      seeding.
- [x] Reversible, narrowly: `unseed` removes only rubrics with the shipped name, no segment, one
      version, numbered 1, published by nobody — a rubric somebody has since republished is left
      alone, with a test. If a `HealthSnapshot` already names a seeded version, `PROTECT` makes the
      reversal fail rather than proceed, which is right: unwinding this feature is not a reason to
      leave a stored score with no explanation.

**Deviation from the plan, deliberately.** The plan said `seed_components(ORGANIZATION)` must be the
single source and the migration must not restate the weights. It restates them anyway, because the
repo's own rule outranks that one: `accounts/0005` and `0018` both say a data migration must not read
a live module, since it has to keep meaning what it meant the day it ran — a catalogue that gains an
entry or re-weights one next year would silently make this migration seed something different on a
database created later than on one migrated today. The drift the plan was worried about is handled
instead by `FrozenTableMatchesCatalogueTests`, which asserts the frozen table still equals
`seed_components(ORGANIZATION)` key for key, weight for weight, setting for setting. **Both
properties, rather than either**: the migration is deterministic forever, and drift becomes a failing
test naming both sides rather than two tenants quietly scoring differently.

- [x] **The gate test** (`services/health/tests/test_seed_gate.py`, 17 tests). `PRE_CHANGE` holds ten
      books' scores *and* full breakdowns, captured from `services/customers/health.py` **at commit
      776ba60** — the last state before the rubric became configurable — and never regenerated from
      the new code, because a gate computed from the thing it is gating proves nothing. The books
      cover full marks, rock bottom, each component unmeasurable in turn, every threshold boundary,
      and the rounding case that once summed five components to 5.5 under a headline of 5.4. The ugly
      floats (`0.011111111111111072`, `0.050000000000000044`) are kept exactly: rounding them would
      hide the drift the file exists to catch.
- [x] **The gate was verified to fail**, not just to pass. Changing one seeded weight from 2.0 to 2.1
      breaks 14 assertions. The instructive part is *which*: the per-breakdown-row test fails for all
      ten books, while the **score** test fails for only one — because `score_from` rescales by the
      measured weight, so a uniform weight change cancels out wherever every component could be
      measured. A gate on the headline alone would have waved that through on nine books in ten while
      every popover in the product showed different numbers. That is why the plan demanded
      per-component points, and the finding is written into the test.
- [x] Three layers, because "nothing moves" has three meanings: the seeded rubric scores identically
      row by row (`SimpleTestCase`, no database); the migration really produces that rubric for every
      tenant, published, with the working set and frozen copy agreeing; and the frozen table still
      matches the live catalogue.

### Task 13 — Existing responses

- [ ] `rubric: {id, name, version}` on health breakdowns, null for a pre-feature or overridden score.
      Component labels come from the frozen component, so a renamed catalogue label never rewrites history.
- [ ] `rubric_version` on snapshot responses.
- [ ] `organizations/book.py` passes resolved rubrics through without widening its query.
- [ ] **Tests**: shapes against the contract; the book's query count is unchanged.

### Task 14 — End to end — **done**

**This tier found a real bug, which is the whole reason it exists.** The seeding migration covers
every organisation that existed when it ran and **nobody after**. A tenant signing up later had no
scorecard at all: their scores were still right (scoring falls back to the catalogue's shipped
defaults) but Settings > Health scoring opened on an empty list, and the first thing their admin
would have to do is rebuild from scratch the scorecard the product was already using on them. No
unit or integration test could have caught it — every one of them builds its own fixture data, and
only signing up over real HTTP exposed the gap. Fixed with
`services/health/provisioning.ensure_default_rubric`, called from signup beside
`ensure_system_roles`, with `test_provisioning.py` (11 tests) including one asserting it produces
exactly what the migration produces, so a tenant that signed up yesterday and one that signs up
today are scored the same way.

- [x] `e2e/test_health_rubric_flow.py` (`LiveServerTestCase`): twelve steps over real HTTP — signup
      finds the seeded scorecard already published; three organisations; a segment and a scorecard
      bound to it; components replaced, and a **refused** edit leaving the saved set untouched;
      preview, with nothing written; publish; a record inside the segment scored by it while one
      outside keeps the default and the hand-pinned one does not move; a nightly pass stamping the
      snapshots; the history reading back with its components frozen against a later edit; a CSM
      reading everything and refused all six writes; archiving handing records back to the default
      while the default itself cannot be archived; and a tenant next door seeing none of it, with
      404s rather than 403s.
- [x] `e2e/http.py` gains `http_put`, which `PUT .../components/` needed.
- [x] **Two of my own assumptions were wrong, not the code.** A segment with an empty `conditions`
      list matches *everything* (an empty `Q`), not nothing — so a record I meant to leave out was
      silently inside the segment. And the API's write field for a pinned score is `health_score`,
      not `health_score_override`; passing the model field name was ignored, so the override never
      applied. Both were test bugs and were fixed in the test.
- [x] **Query counts re-pinned honestly.** Two pre-existing tests pinned the customers list at
      exactly 4 queries. This feature took it to 6; dropping an `Organisation` fetch used only to
      name a filter brought it to **5**, and the fifth is irreducible — you cannot report which
      scorecard produced a score without asking whether the tenant has one. The pins moved to 5 with
      that reason written in, keeping the half that matters: the count does not move between 8 rows
      and 30. As a side effect, joining `segment__organisation` saved a query inside resolution,
      which went back to 4.
      [superseded plan text follows] admin creates a segment rubric, replaces its
      components, previews, publishes; a record inside the segment scores under it while one outside keeps
      the default; the snapshot afterwards carries the new version; the version history reads back; a CSM can
      read the rubric and is refused every write.

### Task 15 — Documents — **done**

- [x] `docs/API_CONTRACTS.md`: the Status row and a full `## health` section written as each route
      landed (Tasks 8–10), plus, now, **A new tenant's scorecard** and **Changes to existing
      responses** — `health_rubric`, the per-row `imputed` flag, `rubric_version` on a snapshot, and
      the list's query cost going from 4 to 5, flat with the page.
- [x] `docs/audit-events.md`: all **five** events, not the two the plan listed — `created`,
      `updated`, `components_replaced`, `published` and `archived` — with a note on why `published`
      carries counts rather than ids, why the three `components_*` lists are kept apart, and that a
      refused publish writes nothing.
- [x] `docs/data-classification.md`: the four tables as **internal — tenant configuration, not
      customer data**, with the reasoning that makes that classification true (no row references a
      customer, and the same four tables would be identical for a tenant with an empty book), plus
      `HealthSnapshot.rubric_version` on the existing row.
- [x] `.soc2/CONTROL_MAP.md` (AUTH-02): the new capability, reads-open/writes-gated,
      404-not-403, and the `movers`/`movers_hidden` narrowing — with its evidence row naming the
      capability, view, preview, containment and e2e tests.
- [x] **The control map records a withdrawal, not a justification.** The plan said to justify "the
      unscoped-membership" decision. There is nothing to justify: the design first called for an
      unscoped `segments.evaluate.all_member_ids`, and that was withdrawn in Task 4. An audit
      artifact that explained a bypass this product does not have would be worse than useless, so
      the row says what was proposed, why it was wrong (viewer-scoping is threaded *inside* the rule
      compiler, so an unscoped outer function would have read as whole-tenant while still narrowing
      by whoever was passed in) and what shipped instead (`SystemActor`, nothing added to
      `services/segments`).
- [x] `docs/product/05-backend-schema.md`: a `### health` section with the four tables, the
      constraints that carry the rules, the lazy-string FKs and the abstract base that keeps the
      working and frozen rows from drifting; and `HealthSnapshot.rubric_version` with the PROTECT
      and no-backfill reasoning.

### Task 16 — The gate — **done** (2026-10-28)

- [x] `manage.py test --parallel auto --noinput` — **8767 tests, 3 failures, all three reproduce on
      `main` at `15042d8`** (this branch's own base). Verified rather than assumed: each was re-run
      from a throwaway worktree checked out at `main`, not reasoned about from the diff.
- [x] `makemigrations --check --dry-run` — no changes detected.
- [x] `manage.py spectacular` — generates; all 15 health paths present.
- [x] `ruff check .` — all checks passed. `ruff format --check .` — 1871 files already formatted.

**The three failures, none of them this delivery's.**

| Test | Symptom | On `main`? |
|---|---|---|
| `services.connectors…test_a_reply_to_a_waiting_thread_is_left_to_the_catch_up` | an `UnmatchedItem` is not created | yes |
| `e2e.test_agent_round2_flow…test_a_jira_comment_is_found_again_and_a_404_is_not_found` | preview reads `link: 'none'`, test wants `'off'` | yes |
| `services.agents…test_a_slack_thread_costs_a_ticket_thread_s_queries_and_its_channel_s_flag` | `1 != 34` queries | yes |

The third is worth a bug of its own, because it is **order-dependent** and the serial run hides
it: it *passes* under `manage.py test services e2e`, and fails in isolation on this branch **and
on `main`**, and fails in the parallel run. So it only passes when some earlier test leaves state
behind. Running the suite the way this task specifies — `--parallel auto` rather than serially —
is what surfaced it; a serial-only gate would have reported two failures and missed this one
entirely.

**A correction recorded here rather than quietly fixed.** Task 8 claimed the health views were
"absent from the generated OpenAPI schema", read off spectacular's `Ignoring view for now`
message. Reading the generated schema shows that is wrong: every route is present with its path,
method, docstring description, `jwtAuth` security and status codes, and only the response **body**
shape is missing (`description: No response body`). Task 8's note is corrected in place.

**A collision found here and documented, not changed.** `core.urls` is included at `api/v1/` and
owns `GET /api/v1/health/` — the unauthenticated liveness probe — registered before this app, so
it wins the exact match while everything under the prefix routes here. Nothing is shadowed,
because this app defines no root route, but "health" means two unrelated things at one prefix.
HRA-1 fixed the mount before anyone noticed. Documented in `API_CONTRACTS.md` with the direction
of any future fix: move **this** app, not the probe, whose URL external uptime monitoring may
already point at. Not changed unilaterally — it is a binding contract path and the frontend plan
is written against it.

**Nothing is pushed and there is no PR**, so the record above stands in place of a PR body; it is
written to be pasted into one.

## Open question carried from the spec

**CES polarity (spec §13.1) blocks only the `ces` catalogue entry.** It ships `available=False` and every
other task proceeds. When settled, enabling it is a one-line change to `catalogue.py` plus its ratio test —
deliberately scoped that small so the answer is cheap to apply whenever it arrives.
