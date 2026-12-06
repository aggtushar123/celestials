# Guided diagnose demo, delivery 2 ("Planned steps"): API contract

Backend plan: `docs/superpowers/plans/2026-10-18-guided-diagnose-d2-backend.md` (branch
`feat/guided-diagnose-d2`, cut from `feat/guided-diagnose-demo`, D1). Spec:
`docs/superpowers/specs/2026-10-18-guided-diagnose-demo-design.md` §1 step 4, §2 GD-18 to GD-24, §3. D1's
contract (`2026-10-18-guided-diagnose-d1-api.md`) and the agent bundles contracts still hold except where
this file changes them. Every path is under `/api/v1/`, every route is `IsAuthenticated`, every body is JSON.
**No new route, no migration, no new preview key.** D3 (frontend) draws these steps from the previews that
already exist (`jira`, `send`/reply, `slack`, `task`, `note`, `jira_comment`) plus the server's `question`.

Merge order: D1 backend (#170), then this. Jira project choice (#169) is merged; D2 edits none of its logic.

## What the merged code does today (backend main 51e6b8a; D1 head 60dd948)

| # | Piece D2 needs | State | Evidence |
|---|---|---|---|
| 1 | A ticket-led diagnosis stores `result.summary`, `findings`, `related`, `facts` | exists (D1) | `actions/diagnose.py:apply` |
| 2 | Each kind checks its own payload | exists | `REGISTRY[kind].validate(payload, row, ctx, evidence)` |
| 3 | A Slack message bundle's context: the record, its members (who may open it), the Jira connection, the message | exists | `slack_bundles.context_for` |
| 4 | Placeholder and twin checks, the "names something internal" guard | exists | `placeholders.check`, `slack_bundles._open_twin`, `evidence.internal_mentions` |
| 5 | A Slack reply's issue placeholders from the Jira step's position | exists | `slack_bundles._reply_text(row, raw, issue_step)` |
| 6 | A reply answers the customer's email from the runner's own mailbox, threaded when it can be | exists | `mail_replies.apply`, `mail/sync.answering_headers` |
| 7 | A Jira issue's assignee matched by the member's email | partial | `jira_issues.account` raises `NoJiraAccount`, so the create **fails**; GD-20 wants it unassigned with a note |
| 8 | A guided step's question | partial | `guided.question`: anything after the trio reads "Next: <title>. Should I go ahead?" |
| 9 | A guided bundle stays `waiting` while a step is proposed | exists | `bundle_run.finish` |

## Decisions narrowing the spec (D2)

- **GD-18** as the spec. The planner runs inside the diagnose step's `apply`, after the diagnosis is stored,
  only on the ticket-led path, only for a Slack message bundle. Offered kinds, in this order:
  `jira.create`, `mail.send_reply`, `slack.reply`, `task.create`, `note.create`, `jira.comment`, each only
  when the workspace's policy is not Never for it and it can act:
  - `jira.create`: `facts.jira.needed` and a usable Jira connection (a project is **not** required: with
    none the project-choice question comes first, as today).
  - `mail.send_reply`: `facts.unanswered_email` names an email in the runner's own mailbox (or logged with
    no mailbox), and the runner's mailbox can send (`agent_send.blocked` is None).
  - `slack.reply`: the message's Slack connection is usable.
  - `jira.comment`: `facts.jira.covered_by` is a ticket on the record, read again as the runner, that came
    through a usable Jira connection.
  - `task.create`, `note.create`: always.
- **GD-19** as the spec, plus: a `cites` list on a step is optional; when given, every tag must be one of
  the diagnosis's related items or the step is dropped. A `jira.create` or `task.create` assignee given
  but not among the members who may open the record drops the step. At most 5 steps, at most one per kind
  except `task.create` (2), in the model's order. Positions follow the diagnosis (2, 3, ...). Appended only
  when the bundle has no step after the diagnosis yet. A planner failure (no credits, no provider, a bad
  answer) adds nothing and never fails the diagnosis.
- **GD-20**: `jira.create`'s payload gains `"unassigned_if_missing": true`. When no Jira user has the
  member's email, the issue is created without an assignee and the step's note is
  `"<First name> has no account in Jira, so the issue is unassigned."`. Without the flag (every other
  bundle), the create still fails as today.
- **GD-21**: `mail.send_reply`'s payload gains `"quote_if_new": true`, `"to_name"`, `"sent_at"` (the
  email's, ISO). When the reply cannot thread (`answering_headers` gives no In-Reply-To and no threadId),
  the server appends to the body: a blank line, `"On 16 Oct 2026, Dana Smith wrote:"`, then up to 1,500
  characters of the original, each line prefixed `"> "`. The subject is already `"Re: <subject>"`.
- **GD-22**: the model writes `text` and `text_with_issue` (with the literal `{issue}`); the server fills
  `{issue}` with `{{step N.ticket_key}} ({{step N.ticket_url}})` when a `jira.create` precedes it
  (`_reply_text`, as Slack bundles do).
- Every planned step's payload carries `"planned": true` (the questions read it).

## 1. Shapes

### 1.1 Model call `agent_plan`

System prompt: the planner's rules and the offered kinds. User message: the colleague's message, the
diagnosis's summary, findings, facts and related items as `[kind id] label` lines, and the members. Every
free text quoted (`evidence._q`). Schema enforced:

```json
{"steps": [
  {"kind": "jira.create", "summary": "Twilio: EU verification texts arriving late", "description": "...",
   "priority": "high", "assignee_id": 9, "cites": [{"kind": "ticket", "ref": 4101}]},
  {"kind": "mail.send_reply", "body": "Hi Dana, ..."},
  {"kind": "slack.reply", "text": "...", "text_with_issue": "... {issue} ..."}
]}
```

Keys per kind: `jira.create` `summary`, `description`, `priority`, `assignee_id`; `mail.send_reply`
`body`; `slack.reply` `text`, `text_with_issue`; `task.create` `title`, `assignee_id`, `due_in_days`,
`priority`; `note.create` `title`, `body`; `jira.comment` `body`. Any step may carry `cites`.

### 1.2 Step `question` (planned steps)

| Kind | Question |
|---|---|
| `jira.create` | `"Create a KAN issue and assign it to Jesh Sanghvi?"`; no assignee: `"Create a KAN issue?"`; no project on the payload: `"Create a Jira issue ..."` ("an" before a key starting with a vowel). When `preview.jira.needs_project`, the project-choice question wins (unchanged). |
| `mail.send_reply` | `"Reply to Dana Smith's email from 2 days ago?"` (`from today`, `from yesterday`, `from N days ago`, by the workspace's today) |
| `slack.reply` | `"Tell Tushar in Slack what's done?"`: the first name of the colleague who handed it over, else the message's sender |
| `task.create` | `"Add a to-do for Jesh Sanghvi: <title>?"`; no assignee: `"Add a to-do: <title>?"` |
| `note.create` | `"File a note on Twilio: <title>?"` |
| `jira.comment` | `"Comment on KAN-12?"` |

### 1.3 Step titles

`jira.create` `"Create a Jira issue: <summary>"`, `slack.reply` `"Reply to <first name> in Slack"`,
`task.create` `<title>` (as Slack bundles); `mail.send_reply` `"Reply to <to_name>"`, `note.create`
`"File a note: <title>"`, `jira.comment` `"Comment on <key>"`.

## 2. Audit

New `agent_plan.made` (actor: the runner; target: the diagnose step): `bundle`, `agent_step` (ids),
`offered` (kinds), `proposed`, `added`, `dropped` (counts), `kinds` (the added kinds, in order). Written
when the planner answered, also when it added nothing; not written when it was not called or failed (the
diagnose step's log line says why). Ids, kinds and counts only.

## 3. Budgets

| Pin | Expected | Where |
|---|---|---|
| Model calls per ticket-led diagnosis | 3 (search, diagnose, plan) | `test_diagnose_plan.py` |
| Steps added | at most 5 | `MOST` |

## 4. Not in this delivery

The conversation for these steps (D3), the seed and run sheet (D4).

## Changes during the build

The build records here every change to this contract and its frontend impact.

- **CC-1 (Task 2), the planner is imported inside the diagnose step's `apply`.** `diagnose_plan` imports
  `slack_bundles`, which imports the registry, which imports `actions/diagnose.py`: a module-level import is
  circular. Frontend impact: none.
- **CC-2 (Tasks 2, 6), a member the planner names must be able to open the record.** As the spec says; in
  the tests (and the demo, D4) the engineer is the customer's Engineering `FunctionOwner`, which is what lets
  them open it. A Jira step for an engineer who cannot open the record is dropped, not proposed unassigned.
  Frontend impact: none.
- **No other change to this contract.** Frontend impact: none.
