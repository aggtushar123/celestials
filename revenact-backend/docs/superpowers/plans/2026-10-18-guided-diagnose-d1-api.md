# Guided diagnose demo, delivery 1 ("The diagnosis"): API contract

Backend plan: `docs/superpowers/plans/2026-10-18-guided-diagnose-d1-backend.md`. Frontend plan: react-ts-app
`docs/superpowers/plans/2026-10-18-guided-diagnose-d1-frontend.md` (branch `feat/guided-diagnose-demo` in both
repos). Spec: `docs/superpowers/specs/2026-10-18-guided-diagnose-demo-design.md` (this repo) §1, §2 GD-1 to
GD-17, §3, §4. The guided agent contract (`docs/API_CONTRACTS.md` "Guided agent: diagnose, write, send") and
the agent bundles contracts still hold except where this file changes them. Every path is under `/api/v1/`,
every route is `IsAuthenticated`, every body is JSON. **No new route, no migration.**

D1 is buildable now, in parallel with `feat/jira-project-choice`: it never edits `bundle_payloads.py`,
`actions/jira_issues.py`, `outside/tools.py`, `outside_views.py` or `connectors/providers/jira.py`.

Merge order: backend PR, then frontend PR. Between the two merges an old frontend shows the ticket-led
diagnose step's bare question "Should I diagnose?" without its context line, and ignores the new
`context`, `related` and `facts` keys. Nothing breaks.

## What the merged code does today (backend main bca94e2; frontend main 517bc7af)

| # | Piece D1 needs | State | Evidence |
|---|---|---|---|
| 1 | A tagged channel message hands a to-do and a `SlackSuggestion` copy to each tagged colleague; the copy's bundle is proposed on the tick | exists | `connectors/slack_tag_checks.check` -> `slack_handover.deliver` -> `hand_to`; `agents/slack_bundles.propose_pending` |
| 2 | The to-do's and the bundle's titles | partial | `slack_handover.title_of` (the model's to-do); `slack_bundles.place` (the model's title) |
| 3 | Rescue places the trio; the partial-trio rule deletes anything but the whole trio | exists | `slack_bundles._items` (`RESCUE`), `guided.drop_partial` |
| 4 | The diagnose question | partial | `guided.question`: "Twilio's health dropped from 7.8 to 6.1. Should I diagnose?" |
| 5 | Diagnose reads fixed slices (10 newest open tickets, calls 90 days, emails 30 days, its own Slack message) | partial: replaced on the ticket-led path | `diagnosis.gather` |
| 6 | Semantic ranking with stored vectors | exists | `copilot/embeddings.rank_by_similarity` (#134) |
| 7 | A tool loop with a round cap | exists | `copilot/anthropic_client.get_completion(tools=...)`, `agentic.MAX_TOOL_ROUNDS = 3` (#135); Gemini answers either tools or a schema, not both |
| 8 | OKF knowledge browsing, built for one reader | exists | `copilot/agentic.KnowledgeBrowser`, `knowledge/okf.Bundle(organisation, user, values=False)` (#137) |
| 9 | Record-scoped candidates per reader | partial | `copilot/retrieval._gather_candidates` covers email, note, ticket, activity, contribution but no Slack conversation or call, 10 per kind, open tickets only |
| 10 | `handler_for(record, function)` | exists | `knowledge/ownership.py` |
| 11 | Findings re-checked per reader | exists | `diagnosis.may_open` (ticket, email, slack, contact, call, health), `actions/diagnose._shown` |
| 12 | The conversation draws the diagnose result | exists | react-ts-app `GuidedConversation.tsx` `Result`, `GuidedParts.Finding` |

## Decisions narrowing the spec (D1)

- **GD-1** as the spec. Key pattern `\b([A-Z][A-Z0-9]{1,9}-\d{1,7})\b`; matching on the bundle's record only
  (`ticket_number` or `external_id`, case ignored), open or not. "Asks for a diagnosis": the answer's
  `rescue.use` is true, or the text matches `\bdiagnos` (case ignored).
- **GD-2** as the spec: the title follows the named ticket alone (GD-1 (a)); the path needs (b) too.
  `ticket_title(record, ticket)` returns `f"{record.name}: {short} ({ticket.ticket_number})"`, `short` the
  ticket's title with whitespace folded, cut at the last space to fit 120 characters ("…" marks a cut).
  Used by `slack_bundles.place` (as the bundle's person) and `slack_handover.hand_to` (per colleague, only
  when they may open the record and read the ticket).
- **GD-3, GD-4** as the spec.
- **GD-10** pool windows and caps: tickets open or resolved within 90 days, 30; Slack conversations 90 days,
  15; calls 90 days, 10; emails 30 days, 20; notes 15; contributions 10 (customers only). Line cap 300.
- **GD-11** the first 12 by rank; **GD-12** search tool `search_customer`, 6 results per call, 3 rounds,
  evidence cap 40 items and 12,000 characters, a knowledge page cut to 2,000 characters.
- **GD-14** groups at most 5 items each, in the model's `related` order, the named ticket first.

## 1. Shapes

### 1.1 `record.diagnose` step payload (stored, never sent)

```json
{"key": "<16 hex characters, new_key()>", "named_ticket_id": 4101}
```

### 1.2 Step JSON, `question`

Ticket-led diagnose step: `"question": "Should I diagnose?"`. Every other step: unchanged.

### 1.3 `preview.diagnose`, three new keys

Before it runs (ticket-led): today's keys plus

```json
{"context": "Twilio's health dropped from 7.8 to 6.1.", "related": null, "facts": null}
```

After it ran (ticket-led):

```json
{
  "diagnose": {
    "record": "Twilio",
    "reads": ["health", "tickets", "calls", "emails", "slack", "contacts", "notes", "knowledge"],
    "counts": {"pool": 41, "evidence": 18, "searches": 2, "knowledge": 1},
    "summary": "Twilio's EU verification texts are late and sign-ups time out; renewal is at risk.",
    "summary_hidden": false,
    "findings": [{"text": "TW-4101 is critical and 2 days old.", "source": {"kind": "ticket", "label": "TW-4101: EU verification texts arriving late", "url": "/organizations/12"}}],
    "note": {"id": 88, "title": "Diagnosis: Twilio"},
    "context": "Twilio's health dropped from 7.8 to 6.1.",
    "related": {
      "tickets": [
        {"kind": "ticket", "id": 4101, "label": "TW-4101: EU verification texts arriving late", "url": "/organizations/12", "at": "2026-10-16", "named": true, "unanswered": false},
        {"kind": "ticket", "id": 4099, "label": "TW-4099: Verification sign-ups timing out in Germany and France", "url": "/organizations/12", "at": "2026-10-14", "named": false, "unanswered": false}
      ],
      "conversations": [
        {"kind": "slack", "id": 31, "label": "Slack: EU delivery delays", "url": "https://tryalfred.slack.com/archives/C0TW/p1760000000000100", "at": "2026-10-09", "named": false, "unanswered": false},
        {"kind": "call", "id": 7, "label": "Call: Twilio - Quarterly delivery review", "url": "/organizations/12", "at": "2026-10-12", "named": false, "unanswered": false}
      ],
      "emails": [
        {"kind": "email", "id": 512, "label": "Email: EU verification texts are still late", "url": "/organizations/12", "at": "2026-10-16", "named": false, "unanswered": true}
      ],
      "notes": [
        {"kind": "contribution", "id": 3, "label": "Engineering · Jesh Sanghvi", "url": "/organizations/12", "at": "2026-10-10", "named": false, "unanswered": false}
      ]
    },
    "facts": {
      "jira": {"needed": true, "covered_by": null, "reason": "No open Jira issue covers this yet."},
      "engineering": {"id": 9, "name": "Jesh Sanghvi", "via": "team"},
      "unanswered_email": {"id": 512, "from_name": "Dana Smith", "address": "dana@owner-controlled.example.org", "subject": "EU verification texts are still late", "sent_at": "2026-10-16T08:12:00Z"},
      "health": {"line": "Twilio's health dropped from 7.8 to 6.1.", "renewal_date": "2026-12-01", "renews_soon": true}
    }
  }
}
```

- `context`: string or null (null on today's path; the question keeps the sentence there).
- `related`, `facts`: null before the run and on today's path (#163 unchanged).
- Each related item: `kind` one of `ticket`, `slack`, `call`, `email`, `note`, `contribution`; `url` a tool's
  `https://` page, else the record's app path, else null; `at` an ISO date; `named` true only for the named
  ticket (always first in `tickets`); `unanswered` true only for the unanswered email. Groups: `tickets`
  (ticket), `conversations` (slack, call), `emails` (email), `notes` (note, contribution); at most 5 each,
  best match first.
- `facts.jira.covered_by`: `{"key": "KAN-12", "url": "https://..." | null}` or null. `reason` at most 200
  characters (`""` for a reader other than the runner when the diagnosis is `private`).
- `facts.engineering`: `{id, name, via}` (`via` `"team"` or `"head"`) or null.
- `facts.unanswered_email`: null when none; shown to another reader only if they may read that email.
- `facts.health`: `line` (string or null), `renewal_date` (ISO date or null), `renews_soon` (renewal within
  90 days).
- **Twice-filter (GD-6):** for a reader other than the runner, every related item, `covered_by` and the
  unanswered email pass `diagnosis.may_open(reader, record, kind, id)` or are left out.

### 1.4 Model calls

1. `agent_diagnose_search` (ticket-led only): system prompt names the issue; tools `search_customer`
   (`query`, optional `kind` one of `tickets`, `conversations`, `emails`, `notes`) and `browse_knowledge`
   (`path`). Its text is ignored. Each `search_customer` answers `{"results": ["[ticket 4099] ...", ...]}`.
2. `agent_diagnose` (as today, schema enforced) over the evidence lines, with, ticket-led only, two optional
   keys: `{"related": [{"kind": "ticket", "ref": 4099}, ...], "jira": {"needed": bool, "covered_by": <ticket
   tag number or null>, "reason": str}}`. `related` entries that are not gathered tags are dropped (at most
   12 kept); with none left, the findings' sources stand in.

## 2. Titles

| Where | A message naming a visible ticket | Otherwise |
|---|---|---|
| `AgentBundle.title` (feed, panel, "Priority: <title>") | `Twilio: EU verification texts arriving late (TW-4101)` | the model's title |
| A handed to-do (`Task.title`), per colleague | the same, when that colleague may open the record and read the ticket | `title_of(...)` |

## 3. Audit

`agent_diagnose.ran` metadata gains `"named_ticket"` (id or null), `"pool"`, `"evidence"`, `"searches"`,
`"knowledge"` (counts), `"related"` (`{"tickets": n, "conversations": n, "emails": n, "notes": n}` or null),
`"jira_needed"` (bool or null), `"engineer"` (user id or null), `"unanswered"` (email id or null). Ids and
counts only.

## 4. Budgets and query ceilings (GD-17)

| Pin | Expected | Where |
|---|---|---|
| `POOL_QUERIES` (the evidence pool for one record and reader, ranking patched) | measured, about 10: record visibility (`can_open`, 1 to 3), tickets 1, Slack conversations 1, the message 1, calls 1, emails 1, notes 1, contributions 1 | `services/agents/tests/test_diagnose_search.py` |
| Search rounds | at most `agentic.MAX_TOOL_ROUNDS` (3) per tool | `get_completion`'s own round cap, and each tool answers "No more searches: answer now." from its 4th call (tested) |
| Results per search | 6 | `SEARCH_RESULTS` |
| Evidence | 40 items, 12,000 characters, 300 per item, knowledge 2,000 per page | `test_diagnose_search.py` |
| Model calls per diagnosis | 2 | `test_ticket_led_diagnosis.py` |

No existing pin changes (the bundle detail and the feed read the stored result; a Slack message bundle has
one reader). No `DISTINCT`, no join made unique.

## 5. Not in this delivery

The planner and its steps (D2), their conversation (D3), the seed and run sheet (D4).

## Changes during the build

The build records here every change to this contract (with the measured `POOL_QUERIES`) and relays each to
the frontend controller.

- **CC-1 (Task 5), `POOL_QUERIES` = 10, as estimated.** Measured for one customer and its CSM with a Slack
  message bundle (captured SQL): record visibility (`can_open`: the reader's membership, their reports, the
  record) 3, tickets (joined to their connector) 1, Slack conversations 1, calls 1, emails 1, notes 1, the
  colleagues in the reader's function (`visible_contributions`) 1, contributions (joined to their author and
  record) 1. The bundle's Slack message came already loaded with the bundle (no query here). No repeats (no
  N+1). No shape changes for the frontend.
- **No other change to this contract (Task 9).** Shapes, titles, audit keys and budgets are as written above.
  Frontend impact: none beyond CC-1 (which has none).
