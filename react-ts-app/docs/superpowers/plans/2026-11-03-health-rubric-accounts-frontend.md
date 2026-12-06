# Configurable health rubric, delivery 2 ("Accounts"): Frontend Plan

**Backend:** `revenact-backend docs/superpowers/plans/2026-11-03-health-rubric-accounts.md` (merged
in revenact-backend #192). Read its Decisions first: the Account default ships as a **draft**, and
nothing computes an Account's score until it is published.

## Decisions

**FD2-1 One page, one tab per record type.** Settings › Health scoring was shaped as a tab parent
for this (spec §11). `HealthScoringPage` takes `appliesTo`; the Accounts tab is the same list, the
same New scorecard form and the same editor. The editor already reads the record type off the
scorecard, so it needed no branch of its own. Each tab fetches `?applies_to=` and also filters
client-side, so the previous tab's rows never flash under the wrong heading.

**FD2-2 Say why nothing scores an Account.** While the Account default is a draft, the Accounts tab
carries `ACCOUNT_DRAFT_NOTE`: scores are stored, not computed, until a scorecard is published, and
the preview shows what each would become. Without it, a draft scorecard beside stored scores reads
like a bug.

**FD2-3 The account page shows the scorecard once one scores it.** The Health tile opens the same
component breakdown an Organization's does (`HealthComponents`, shared), with "Scored by" linking to
`/settings/health/accounts/<id>` for someone holding `manage_health_rubric`. Until then it opens the
account pulse as before, whose note now says the score is stored rather than claiming accounts have
no rubric.

## Tasks

- [x] `rubricText`: `RECORD_NOUN`, `RUBRIC_BASE`, `ACCOUNT_DRAFT_NOTE`.
- [x] `fetchRubrics({ appliesTo })`.
- [x] `HealthScoringPage({ appliesTo })`, `NewRubricForm({ appliesTo })` (segments of the matching
      kind), the editor's intro and the preview's movers column named by record type.
- [x] Routes `/settings/health/accounts` and `/settings/health/accounts/:id`; the nav's second tab.
- [x] `Account` gains `health_score_is_overridden`, `health_breakdown`, `health_rubric`;
      `HealthBreakdown` exports `HealthComponents` and `ScoredRecord`; `AccountTiles` chooses the
      panel; the account page passes `canEditRubric`.

## Testing

- `HealthScoringPage.test.tsx`: the Accounts tab's query, names and links, the draft note and when
  it goes, and never listing the other type.
- `AccountTiles.test.tsx`: the scorecard breakdown replaces the pulse once scored; "Scored by" is a
  link only for someone who can edit scorecards.
- `src/e2e/healthRubric.test.tsx`: the Accounts tab through the real route tree, from draft to a
  published version, with CES absent from an Account editor.
