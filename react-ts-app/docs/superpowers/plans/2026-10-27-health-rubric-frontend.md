# Configurable health rubric, delivery 1 (frontend): the scorecard is yours Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In Settings › Health scoring, an admin sees their tenant's Organization scorecards: the default first, then any segment rubrics in the order resolution reads them. (Organizations only in this delivery, HR-2 and HRA-13: Accounts have no computed health today, so their scorecard is D2. The route is shaped as a tab parent so D2 adds it as a sibling rather than restructuring the page.) Opening one gives a row per catalogue component with a switch, a weight, its **live share of the total**, its thresholds and what to do when it has no data, plus the two band cutoffs. Changing anything enables **Preview changes**, which draws the band distribution before and after, how many moved each way, and the twenty biggest movers. Only after a preview does **Publish** come alive; publishing names the version and offers a note. A CSM sees all of it and can change none of it. On an Organization or Account, the health breakdown finally says which scorecard and version produced the number, and the health trend chart marks where a version changed, so a step in the line is explained rather than investigated.

**Architecture:** One pure module, `features/health/rubricText.ts` (the words, the share maths, the publish-gate rule, the refusals). One slice extension, `features/health/healthSlice.ts` (rubric list, one rubric, preview, publish, versions; no new slice). One new page, `pages/settings/HealthScoringPage.tsx`, with three components under `pages/settings/health/`: `RubricEditor.tsx`, `PreviewDrawer.tsx`, `VersionHistory.tsx`. `components/organizations/detail/HealthBreakdown.tsx` and `pages/dashboard/tabs/health-overview/charts/HealthChangeOverTimeStacked.tsx` gain small guarded additions. The route goes through the existing `SettingsTabsRoute`, the way `settings/work` and `settings/agents` already do, with one child in D1. Every new key is optional in the types, so an older backend leaves every screen exactly as it is today.

**Tech Stack:** React 19, TypeScript (strict, `noUnusedLocals`, `noUnusedParameters`, `verbatimModuleSyntax`), Redux Toolkit (no new slice), Tailwind v4 tokens, Vitest + Testing Library (jsdom) + user-event, lucide-react (`aria-hidden="true"` on every icon).

**Spec:** `docs/superpowers/specs/2026-10-27-health-rubric-design.md` §1-§14, decisions HR-1 to HR-18, on this branch. **API contract (binding, read-only):** `/Users/tusharaggarwal/Desktop/Projects/Revenact/revenact-backend-main/docs/superpowers/plans/2026-10-27-health-rubric-api.md` (backend branch `feat/health-rubric`). Read its survey table and "Decisions narrowing the spec" (HRA-1 to HRA-12) first; the Routes section is the stubs' and types' source of truth.

Backend plan: `revenact-backend-main/docs/superpowers/plans/2026-10-27-health-rubric-backend.md`. Merge order: backend PR, then this one.

## What exists

| Piece | State | Here |
|---|---|---|
| Settings route tree with capability gates (`settingsRoutes`, `RequireCapability`, `gated('manage_users', …)`) | exists | one new gated branch (Task 2) |
| Tabbed settings pages (`SettingsTabsRoute`, as `settings/work`, `settings/agents`) | exists | the route parent, one child in D1 (Task 2) |
| `Capability` union (`features/auth/authSlice.ts:47`) | exists | gains `manage_health_rubric` (Task 2) |
| Admin-defined config page idiom (`pages/settings/AIAttributesPage.tsx`, `AttributesTable.tsx`) | exists | read first; the list and editor follow it (Tasks 3, 4) |
| `features/health/healthSlice.ts`, `toHealthDataRow.ts` | exists | extended, not replaced (Task 1) |
| `components/organizations/detail/HealthBreakdown.tsx` | exists | gains the rubric line (Task 7) |
| `pages/dashboard/tabs/health-overview/charts/HealthChangeOverTimeStacked.tsx` | exists | gains the version marker (Task 8) |
| `pages/health/HealthDistribution.tsx` | exists | reused by the preview, not forked (Task 5) |
| Design tokens (`components/ui/styles.ts`: `BUTTON`, `QUIET`, `ICON_BUTTON`, `LINK`, `TYPE`, `FIELD_ERROR`, `FORM_ALERT`) | exists | used throughout; no new token |
| House rules and the UI ratchet (`test/houseRules.ts` `RAW`, `test/uiRatchet.test.ts`, `components/settings.houseRules.test.ts`) | exists | each task ends equal to `BASELINE` |

## Global Constraints

- **Branch** `feat/health-rubric`, cut from main `a747c2ac`; its first commit (`23d0fd07`) holds the spec. Always `git add <explicit paths>`, never `git add -A` or `git add .`. Never merge, never open a PR, never touch the servers on ports 8000 or 5173 (the owner uses them).
- **Never run prettier. Never use `git stash`** (the stash stack is shared across worktrees).
- **Commands** (foreground): `npx vitest run <path> --maxWorkers=2`, `npx vitest run --maxWorkers=2`, `npx tsc -b`, `npm run lint`, `npm run build`. CI is blocked by GitHub billing: these local checks are the gate. Every task ends with `npx tsc -b` clean as well as its tests.
- **Every commit message is a conventional commit and ends with exactly this line:** `Co-Authored-By: Claude Opus 5 <noreply@anthropic.com>`
- **Contract shapes are binding.** Stubs answer exactly the contract's shapes and sentences; server refusals are shown verbatim. Every new key is optional in the types (`rubric?`, `rubric_version?`, `share?`, `has_unpublished_changes?`): an older backend leaves the screens as today.
- **Load `revenact-design` first** (the repo skill): Kinso look, tokens only (`src/test/houseRules.ts` `RAW`), monochrome primary, four type sizes through `TYPE.*`, `FIELD_ERROR`, `FORM_ALERT`; weights 400 and 600 only; no `font-bold`, no `shadow-sm`/`shadow-md`, no `disabled:opacity-*`. **The UI ratchet** (`src/test/uiRatchet.test.ts`) ends each task with totals **equal** to `BASELINE`: new code adds zero offences (never raise a baseline).
- **Kinso look:** no card inside a card (a component row is a row in the editor, not a card), ` · ` between meta items, one primary per surface (Publish is the editor's only primary; Preview changes is `BUTTON`, Save on the band editor is `QUIET`). Lucide icons only, each `aria-hidden="true"`; no emoji.
- **44px targets** on phones for every control, the switches and weight inputs included.
- **No em dash (`—`) anywhere** in the files this plan creates or changes (comments and tests included), and in no new copy.
- **Copy:** sentence case, plain words, word for word as this plan gives them; server sentences shown verbatim.
- **States:** a field's refusal sits under it (`FIELD_ERROR`, `role="alert"`); a whole refusal sits above the buttons (`FORM_ALERT`, `role="alert"`). While publishing, Publish reads "Publishing…" (`aria-disabled`). The rubric list and editor each have a loading and an empty state; the preview drawer has its own loading state because it is computed on demand.
- **Motion:** none added.
- **Privacy:** the screens show only what the server sends. The movers table shows names and scores the caller may already open; nothing is aggregated client-side across records the server did not return. No email anywhere new.
- **Testing:** unit + integration + e2e (jsdom, `src/e2e/`), only `fetch` stubbed with contract-shaped stubs and fake data. Never mock the store. Nothing real is sent.

## Decisions (frontend, where the spec and the contract leave a choice)

- **FD-1 Share is the number on show; weight is the input.** HR-4 makes raw weights meaningless on their own (4.0 of what?). Each row reads its share to one decimal (`40.0%`), recomputed live from the enabled rows, with the weight input beside it. The share is computed in `rubricText.ts`, never trusted from a stale server response while editing.
- **FD-2 Publish is disabled until a preview has run in the current edit session.** The UI half of HR-17. "Edit session" means: since the last successful publish or load, with no change to the working set after the preview. Change anything after previewing and Publish goes back to disabled with the hint "Preview the change before publishing." Enforced in `rubricText.ts` as a pure function so it is testable without a DOM.
- **FD-3 An unavailable catalogue entry is rendered disabled with its reason, never hidden.** `ces` arrives `available: false` with `unavailable_reason`; the row shows the label, the reason as help text, and a switch that cannot be turned on. Hiding it would quietly lose a decision somebody still owes (spec §13.1).
- **FD-4 Binding a segment says so in words.** Above the segment picker: "A segment rubric is applied to every matching record in the workspace, not only to the ones you own." That is the product consequence of HRA-3 and it belongs on the screen, not only in the spec. (HRA-3 was amended on 2026-10-28 and this sentence survives it intact: the backend evaluates the segment as the workspace itself, so the wording is now literally true of the segment's owner too, not only of the admin reading it.)
- **FD-5 The band editor is two number fields, not a slider.** A slider reads as precision nobody has; the constraint `good_min > average_min` is enforced inline (`FIELD_ERROR`: "Good must be above average.") and again by the server.
- **FD-6 The preview reuses `HealthDistribution.tsx`** for before and after rather than forking a second distribution chart. Two instances, labelled "Now" and "After this change".
- **FD-7 The preview states its exclusions in a sentence**, not a footnote: "7 records with a manual override are not counted, because publishing does not change them." Plain words, from `overridden_excluded`.
- **FD-8 The breakdown's rubric line is a link to the rubric** for a caller with `manage_health_rubric`, and plain text for everyone else. "Why is this 6.2" should be one click for the person who can answer it.
- **FD-9 A null `rubric` renders nothing**, not "Unknown". A score computed before this feature, or set from an override, simply has no rubric line.
- **FD-10 The trend chart's version marker is a reference line with the version number**, not a tooltip-only annotation: the point of HR-7 is that a step in the line is explained at a glance.

## Tasks

### Task 1 — Types, slice and stubs

- [ ] `features/health/rubricTypes.ts`: every shape in the contract's Routes section, new keys optional.
- [ ] `features/health/rubricText.ts` (pure): `shareOf(components)`, `canPublish(state)` (FD-2), the band constraint (FD-5), every sentence this plan quotes, the catalogue's settings-field labels.
- [ ] Extend `features/health/healthSlice.ts`: `fetchCatalogue`, `fetchRubrics`, `fetchRubric`, `saveRubric`, `saveComponents`, `previewRubric`, `publishRubric`, `fetchVersions`. No new slice.
- [ ] **Tests**: `rubricText.test.ts` covers shares summing to 100.0 with awkward weights, a single enabled component, zero enabled components, `canPublish` across every transition in FD-2, and the band constraint at equality. Slice tests use contract-shaped stubs and assert refusals land as state, not throws.

### Task 2 — Route, capability and tabs

- [ ] Add `manage_health_rubric` to the `Capability` union (`features/auth/authSlice.ts`).
- [ ] Register `settings/health` in `pages/settings/routes.tsx` through `SettingsTabsRoute`, with the single child `organizations` and an index redirect to it, matching `settings/work`. D2 adds `accounts` beside it. The page itself is **not** capability-gated (reads are open, HRA-2); the writes inside it are.
- [ ] With one child the tab strip renders as the page heading rather than as a single tab: a lone tab is a control that does nothing.
- [ ] Add the nav item, label "Health scoring".
- [ ] **Tests**: the route test that passes `stub` asserts `settings/health` and `settings/health/organizations` both land and that the index redirects; a member without the capability reaches the page and sees it read-only; `settings.houseRules.test.ts` still passes.

### Task 3 — The rubric list

- [ ] `pages/settings/HealthScoringPage.tsx`: default first, then segment rubrics by priority descending, each row showing name, segment, priority, status, latest version and date, and "Unpublished changes" when `has_unpublished_changes`.
- [ ] One line above the list: "Rubrics are read in this order. The first one that matches a record wins."
- [ ] "New rubric" opens a small form (name, segment, priority), shown only with the capability.
- [ ] Archived hidden behind a toggle; the default has no archive control (HRA-7).
- [ ] **Tests**: ordering matches resolution order; the unpublished badge; without the capability there is no New rubric and no archive; empty and loading states.

### Task 4 — The editor

- [ ] `pages/settings/health/RubricEditor.tsx`: a row per catalogue entry with switch, weight, live share (FD-1), the settings fields the catalogue declares, and the missing-data select with options "Leave it out", "Count it as zero", "Count it as neutral".
- [ ] Help text under the missing-data select, from the catalogue: leaving it out rescales the rest, which is the behaviour every existing score already has.
- [ ] An unavailable entry renders disabled with its reason (FD-3).
- [ ] The band editor (FD-5) and the segment note (FD-4).
- [ ] Footer: Preview changes (`BUTTON`), Publish (primary, gated by FD-2 with its hint).
- [ ] Saving the working set is `PUT .../components/` wholesale (HRA-4); server refusals are shown verbatim.
- [ ] **Tests**: shares update as weights change; turning everything off refuses with the server's sentence; an unavailable row cannot be enabled; Publish is disabled until a preview, and disabled again after a later edit; the band constraint; read-only for a member without the capability.

### Task 5 — The preview drawer

- [ ] `pages/settings/health/PreviewDrawer.tsx`: two `HealthDistribution` instances labelled "Now" and "After this change" (FD-6), the movement counts, the exclusions sentence (FD-7), and the movers table (name, before, after, change, band change).
- [ ] Its own loading state; a failed preview shows the server's refusal and leaves Publish disabled.
- [ ] `unscorable` is surfaced in words when above zero: "3 records cannot be scored by this rubric, because none of its components have data for them."
- [ ] **Tests**: both distributions render from the stub; the exclusions sentence matches `overridden_excluded`; movers are in descending absolute change; a failed preview does not enable Publish.

### Task 6 — Version history

- [ ] `pages/settings/health/VersionHistory.tsx`: newest first, number, date, who published, note, and a component-level diff against the previous version (added, removed, re-weighted, threshold changed). The diff is computed here; the API stores none.
- [ ] **Tests**: the diff for each kind of change; version 1 shows no diff; an empty note renders nothing rather than "No note".

### Task 7 — The breakdown says which rubric

- [ ] `components/organizations/detail/HealthBreakdown.tsx`: one line, "Scored by Enterprise, version 3", linked for a caller with the capability (FD-8), nothing at all when `rubric` is null (FD-9).
- [ ] Component labels come from the response, not from a local constant, so a renamed catalogue label never rewrites a stored breakdown.
- [ ] **Tests**: present, absent, linked and unlinked; an overridden score shows no rubric line.

### Task 8 — The trend marks the change

- [ ] `pages/dashboard/tabs/health-overview/charts/HealthChangeOverTimeStacked.tsx`: a reference line where `rubric_version` changes between points, labelled with the new version number (FD-10).
- [ ] Snapshots carrying a null version draw no marker.
- [ ] **Tests**: a marker at the change and nowhere else; no marker across null versions; the chart renders unchanged when no snapshot carries a version, which is what an older backend sends.

### Task 9 — End to end, and the by-eye run

- [ ] `src/e2e/healthRubric.test.tsx`: an admin opens Settings › Health scoring, creates a segment rubric, changes weights, fails to publish without previewing, previews, publishes, and sees the new version in the history; a CSM opens the same page and finds no control that writes.
- [ ] By-eye run on ports 8020 and 5190 (never 8000 or 5173): the list, the editor at phone width, the preview drawer, the breakdown line and the chart marker.
- [ ] Final gate: `npx vitest run --maxWorkers=2`, `npx tsc -b`, `npm run lint`, `npm run build`, and the UI ratchet equal to `BASELINE`.

## Carried from the spec

**CES polarity (spec §13.1) is unresolved and does not block this plan.** The entry arrives `available: false` with its reason and FD-3 renders it disabled. When the backend enables it, no frontend change is needed: the row becomes operable because the catalogue says so.
