# Portfolio review deck (2026-10-18)

## 1. Goal

Jesh, Alfred's CSM (the fixed cast), has "Monthly Customer Portfolio Review" with
Tushar, who leads. Before it,
Alfred offers to create the deck; on Yes it builds "Portfolio Health & Renewals
Brief" from his book and he downloads it as a .pptx.

## 2. Trigger: real time, not the next tick

Before this, a meeting-prep bundle was made only by the per-minute `deliver` tick,
after a calendar sync that runs every five minutes, and only for meetings tomorrow;
the Work page's Scheduled card read meetings once and its rows did nothing. So a
meeting could sit on the calendar with no step in Mine.

- `services/agents/meeting_prep.py` holds the check for every meeting-triggered
  prep (`Prep`: phrase, step kind, agent, question). The sales review and the
  portfolio review are two preps.
- A `post_save` receiver on `calendar.Meeting` runs the check for that meeting
  after commit, so a sync or the seed proposes the step the moment the row lands.
  The tick stays as the safety net.
- The window is "not started, later today or tomorrow" in the workspace timezone.
- `GET /calendar/meetings/` rows carry `prep` (the organiser's step), and the
  Scheduled card re-reads meetings on every task change and links the meeting to
  its step.

Google push notifications (`events.watch`) would cut the five-minute sync too,
but need a public HTTPS webhook; out of scope here.

## 3. The step

`report.portfolio`, CS agent, ask at most, workspace-level, per reader, made only
by the check. Personal to the organiser (source `meeting`), as the sales review.

## 4. The brief

`services/agents/portfolio_review.compute(reader, organisation)`, read as the
organiser with the app's own rules; no figure is typed in:

- Health changes (30 days): today's score against the earliest HealthSnapshot in
  the window; moves of 0.5+.
- Renewals (next 90 days): `renewal_date`, ARR in the workspace currency.
- Outcomes (30 days): Closed Won/Lost opportunities from the Pipelines book,
  renewal vs expansion by title.
- Accounts that need attention: the Overview's Needs attention rules.
- Reasons: each tied to its record (ticket number, Pipelines deal, activity, seat
  use, AI pulse).

No model call: the summary is written from the figures.

## 5. The deck

`services/agents/portfolio_deck_file.render` (python-pptx): cover, At a glance,
four table sections continued over slides, Sources and method.
`GET /agents/bundles/<id>/steps/<step_id>/deck/`, the organiser only.

## 6. Demo

`seed_demo_portfolio_review` (Alfred only, dry run unless `--apply`, idempotent,
`--date` / `--time` / `--timezone`). The meeting is a local row; no Google OAuth,
no external write, no paid AI call.
