# Configurable health rubric, delivery 2 ("Accounts"): Implementation Plan

**Goal:** Account scorecards. Delivery 1 shipped scorecards for Organizations only (HR-2, HRA-13)
because an Account had no computed score to reconfigure, only one to introduce. This delivery
introduces it, and answers the question the spec left open (§14): *what happens to every stored
5.0?*

**Spec:** `react-ts-app/docs/superpowers/specs/2026-10-27-health-rubric-design.md`. Every HR-n
below is from there.

---

## Decisions

**HRD2-1 The Account default is a draft.** Every tenant gets a "Alfred default" Account scorecard
(migration `health/0004` for existing tenants, `ensure_default_rubric(..., applies_to=ACCOUNT)` at
signup), **unpublished**. A draft never resolves, so no Account score moves on deploy (HR-11). An
admin publishes it from Settings after the mandatory preview (HR-17), which is exactly the screen
that shows every stored 5.0 and what it would become.

*Rejected:* publishing it on deploy (moves every Account score with nobody having looked), and
copying today's stored scores into `health_score_override` (publishing would then move nothing,
which makes the feature inert).

**HRD2-2 No shipped-default fallback for Accounts.** An Organization with no published rubric is
scored on the catalogue defaults, because that is what scored it before scorecards existed. An
Account was never scored, so with no published Account scorecard **nothing scores it**: its stored
number stands on write, nightly and on read. `scoring.scored_rows` does not yield such an Account at
all, rather than a `None` that would read as "nothing was measurable".

**HRD2-3 The Account default's components.** The spec's list (§14): Customer Touch 4.0, AI Pulse
2.0, Support Tickets 0.5, CSM Pulse 2.0, NPS 2.0, CSAT 2.0, Contract Runway 1.0, each at its
catalogue weight and default thresholds, `when_missing = exclude`. Kept as
`catalogue.ACCOUNT_DEFAULT_KEYS`, separate from `default_enabled`, which is the Organization rubric
and must not move. CES stays unavailable for both types (§13.1, still open).

**HRD2-4 `Account.health_score_override`.** HR-9 says a human's number wins "at any level". The
Account API's `health_score` now writes the override (the same `HealthScoreField` an Organization
uses); `null` clears it. The Add/Edit Account UI never sends a score, so no existing flow starts
pinning by accident.

**HRD2-5 One module answers "which records".** An Account has no `organisation` column (it reaches
its tenant through `Account.customers`), no archive or churn state, and its own annotation for the
two inputs that cost a query. `services/health/records.py` holds those answers once; resolution,
publish, preview and the nightly job ask it rather than branching four times.

**HRD2-6 Breakdown on the detail endpoint only.** `AccountDetailSerializer` adds
`health_breakdown` and `health_rubric`; lists keep `health_score`, `health_category` and
`health_score_is_overridden`. The nested Accounts list is unpaginated, and resolving a scorecard per
row would make it pay for a popover nobody opened.

**HRD2-7 No Account history yet.** The nightly job still captures Organization snapshots only.
Account scorecards compute today's score; starting an Account `HealthSnapshot` series is its own
decision (chart, retention, backfill rule) and is out of scope.

---

## Tasks (backend)

- [x] `catalogue.ACCOUNT_DEFAULT_KEYS`; `seed_components(ACCOUNT)` reads it.
- [x] `Account.health_score_override` (`customers/0067`), `health_inputs`, `resolved_rubric_version`,
      `health_breakdown`, `recalculate_health`; `with_account_health_inputs`.
- [x] `services/health/records.py`; `scoring` (`attach_versions`, `by_tenant`, `versions_for`,
      `scored_rows`) take a `record_type`; `publish._rescore` and `preview` go through `records`.
- [x] `ensure_default_rubric` leaves the Account default a draft; signup provisions it;
      `health/0004` seeds existing tenants with a frozen table.
- [x] `RubricCreateSerializer` accepts `applies_to=account`.
- [x] `AccountSerializer.health_score` writes the override and every write recalculates;
      `AccountListCreateView.perform_create` recalculates once the account is linked;
      `AccountDetailView` uses `AccountDetailSerializer`.
- [x] `recalculate_health` re-scores Accounts as well, reporting each type on its own line.
- [x] Docs: `API_CONTRACTS.md` (health › Accounts, preview book, the account endpoints),
      `data-classification.md`, `.soc2/CONTROL_MAP.md` AUTH-02.

## Testing

- Unit: `test_account_seed.py` (frozen table = catalogue, the Organization default unchanged, the
  migration writes a draft per tenant, is idempotent, reverses but keeps a published one; signup
  provisioning).
- Integration: `test_accounts.py`: nothing moves while only a draft exists (write, nightly, read);
  publish scores the tenant's Accounts and not its Organizations or another tenant's; an override
  survives; a segment scorecard outranks the default; the preview counts every stored score moving,
  excludes overrides and names only openable movers; dry run writes nothing; the API pins, clears,
  and names the scorecard; a new account is scored once linked; the list carries no breakdown; an
  Organization-only component is refused; a page of Accounts resolves in the same number of
  queries whatever its size.
- End to end: `e2e/test_health_rubric_flow.py:test_account_scorecards_from_draft_to_published`.

## Frontend (react-ts-app)

Settings › Health scoring gains an Accounts tab beside Organizations (the route was shaped as a tab
parent for this, spec §11). The account page shows which scorecard produced the score, or that the
score is stored rather than computed while the Account default is unpublished. See
`react-ts-app/docs/superpowers/plans/2026-11-03-health-rubric-accounts-frontend.md`.
