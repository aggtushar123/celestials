# Guided diagnose demo: a tagged Slack request, diagnosed and acted on (2026-10-18)

Owner request (approved 2026-10-18), for a live demo in the **Alfred** workspace on production (Cloud Run;
the code keeps the name Alfred). It builds on the guided agent
(`docs/superpowers/specs/2026-10-18-guided-agent-design.md`, PRs #163/#164/#165) and the Slack tag handover
(#166 to #168). Delivered in four parts, like Slack escalations D1 to D4 (owner, 2026-10-18):

| Delivery | Branch | What | Depends on |
|---|---|---|---|
| **D1** Diagnosis | `feat/guided-diagnose-demo` | the deterministic title and the bare question; `record.diagnose` becomes a bounded search over everything the decider may read on the record (ticket by key, embeddings, a tool loop, OKF knowledge) with the issue as the query; a structured result: summary, related items grouped by kind, and the facts (unanswered email, Jira coverage, Engineering handler, health and renewal risk); the conversation shows them | nothing: buildable now |
| **D2** Planned steps | `feat/guided-diagnose-d2` | a planner model call proposes the next steps from the diagnosis (allowed kinds: Jira issue for a member, reply to the unanswered email, Slack reply to the manager, to-dos, a note, a Jira comment), each validated on the server and asked one at a time | D1; `feat/jira-project-choice` merged (backend) |
| **D3** Their conversation | `feat/guided-diagnose-d3` | the frontend for D2's steps: Jira card with the assignee and Change, the editable reply card, the Slack summary card | D2 contract |
| **D4** Demo | `feat/guided-diagnose-d4` | `seed_demo_twilio --owner faiz` with the demo data, the run sheet, the live check | D1 to D3 merged and deployed |

## 1. The demo, start to finish

Cast (Alfred, emails `@tryalfred.onworkspace.com`):

- **Tushar** (admin, the manager) posts in an Alfred Slack channel that is synced and mapped to Twilio:
  "@Faiz Twilio is unhappy with us. Their EU verification texts are arriving 40+ seconds late and sign-ups are
  timing out (TW-4101). Can you please diagnose? It's urgent."
- **Faiz** acts. He is Twilio's owner (CSM) when the seed runs with `--owner faiz` (D4).
- **Jesh** is Twilio's engineer: Engineering function and Twilio's Engineering `FunctionOwner` (D4).

What happens:

1. The channel tag check (#168) hands the message to Faiz: a to-do from Tushar and Faiz's own copy of the
   message (`SlackSuggestion`, `handed_from` Tushar), whose bundle is proposed on the next tick. The to-do and
   the bundle are both titled exactly **"Twilio: EU verification texts arriving late (TW-4101)"**. The bundle
   is high priority (the message says urgent; Twilio's health fell), so Faiz is told at once.
2. Faiz opens it (phone width). The agent asks exactly **"Should I diagnose?"**; under it the context line
   reads "Twilio's health dropped from 7.8 to 6.1."
3. **Yes.** The diagnosis searches, as Faiz, everything he may read about Twilio with the message as the
   query (tickets, Slack threads, calls and transcripts, his emails, notes, knowledge), then shows: the
   summary and findings, **Related Jira issues** (TW-4101 first, then the similar open ones), **Related
   conversations** (the earlier Slack thread about EU delays, the last call), **Related emails** (Dana
   Smith's unanswered email marked as such), **Related notes**, and **What I found**: a Jira issue is needed
   (none covers it), Jesh Sanghvi handles Engineering for Twilio, Dana Smith's email of 2 days ago has no
   reply, and Twilio's health fell from 7.8 to 6.1.
4. (D2) A planner proposes the next steps from the diagnosis; from the seeded data it proposes these, asked
   one at a time:
   - "Which Jira project should this ticket go in?" only when no project is set (the project-choice work),
     then **"Create a KAN issue and assign it to Jesh Sanghvi?"**. The assignee can be changed (Change).
   - **"Reply to Dana Smith's email from 2 days ago?"** with the draft shown and editable; sent from Faiz's
     Gmail.
   - **"Tell Tushar in Slack what's done?"**: a reply in Tushar's thread, posted as Faiz when he linked
     Slack, saying how many related items were found, the Jira key and link, and that Twilio was replied to.
5. Done: everything is in History and on Twilio's timeline.

## 2. Decisions (GD-n)

Each decision says what the build does and what it costs if it is wrong. The delivery contracts cite these
ids; a contract may narrow a decision, never widen it.

### Shared by every delivery

- **GD-1, the ticket-led path.** A Slack message bundle (`source = slack_message`) takes the new path when
  (a) its text names a ticket key (`[A-Z][A-Z0-9]{1,9}-\d{1,7}`, first match wins) that is a `Ticket` on the
  bundle's record its person may read (`visible_tickets`; matched on `ticket_number` or `external_id`, case
  ignored), **and** (b) the message asks for a diagnosis: the proposer's model answers `rescue` or the text
  contains a word starting "diagnos". Otherwise everything is exactly as today: the #163 trio
  (diagnose, write, send) and the sales review (#165) are untouched. *Cost if wrong:* a request that names a
  key but no diagnosis gets today's bundle; a request that diagnoses without a key gets the old trio. Both
  are today's behaviour, so nothing regresses.
- **GD-2, the title.** Whenever a Slack message names a ticket key that matches a ticket on the record the
  reader may read (GD-1 (a), whether or not it asks for a diagnosis), the bundle's title, and each handed
  to-do's title, is
  `"<record name>: <short issue> (<KEY>)"`, written by the server. The short issue is **the matched ticket's
  own title**, trimmed at a word boundary so the whole title fits 120 characters. Not a model short title:
  it is deterministic, costs no model call, cannot invent words, and the reader can check it against the
  ticket. The demo's wording comes out because the seed (D4) gives TW-4101 the title "EU verification texts
  arriving late". A handed to-do's title is worked out per colleague: a colleague who may not read the
  ticket (or open the record) keeps today's title. *Cost if wrong:* a long or terse real ticket title makes a
  clumsy task title; the trim keeps it bounded and a model title can replace it later without an API change.
- **GD-3, the question.** On the ticket-led path the diagnose step's question is exactly "Should I
  diagnose?". The health sentence ("Twilio's health dropped from 7.8 to 6.1." or "Twilio's health is 3.2,
  which is poor.") moves to `preview.diagnose.context`, shown under the question. On today's path both stay
  as they are (`context` is null). *Cost if wrong:* none to data; copy only.
- **GD-4, what is proposed.** A ticket-led bundle holds `record.diagnose` alone when proposed; the model's
  other items for that message (a Jira issue, a reply, a task) are dropped, because the planner proposes
  the next steps from the diagnosis (D2). The partial-trio rule (`guided.drop_partial`) keeps a lone ticket-led
  diagnosis. Until D2 ships, a ticket-led bundle ends after the diagnosis. *Cost if wrong:* between D1 and D2,
  a ticket-led message gets no Jira or reply step; acceptable because D1 and D2 ship before the demo.
- **GD-5, everything is read as the decider.** The diagnosis runs as the step's runner (the bundle is its
  person's alone). Tickets through `visible_tickets`, Slack threads through `visible_conversations`, calls
  through `visible_children_q`, mail through `visible_emails_q` (never another person's private mail), notes
  through `visible_notes`, colleagues' knowledge through `visible_contributions`, the OKF bundle built for
  the runner (`okf.Bundle(organisation, runner, values=False)`).
- **GD-6, twice-filter.** Every related item and decision that names a source is stored with its kind and
  id; any reader other than the runner sees it only when `diagnosis.may_open` passes for them. A runner's
  private mail (the unanswered email, if it is private) is shown to the runner alone.
- **GD-7, nothing is sent without its step being run.** The diagnosis reads and files its note; it never
  creates an issue, sends mail or posts in Slack. D2's steps act only when their own Yes is pressed.
- **GD-8, audit with counts and ids only.** `agent_diagnose.ran` gains counts and ids (never a title, a
  subject, an address or text).

### D1: the diagnosis is a search over the record's own data (owner, 2026-10-18)

The diagnosis no longer reads fixed "newest 10" slices. It searches everything the decider may read about the
record, with the issue (the triggering message) as the query, reusing the retrieval stack: pgvector
embeddings (`services/copilot/embeddings.rank_by_similarity`, #134), the agentic tool loop
(`get_completion(tools=...)`, `agentic.MAX_TOOL_ROUNDS`, #135) and OKF knowledge browsing
(`agentic.KnowledgeBrowser`, #137).

- **GD-9, the named ticket.** The proposer stores the matched ticket's id on the diagnose step
  (`payload.named_ticket_id`), checked by `record.diagnose.validate` to be a ticket on the step's record. At
  run it is read again as the runner and always included first ("named in the message"); one they can no
  longer read is dropped silently and the diagnosis runs without it.
- **GD-10, the evidence pool.** One bounded read per kind of everything on the record the runner may read,
  newest first: tickets (open, and resolved in the last 90 days; 30), Slack conversations (90 days; 15;
  never the message's own thread), calls with their CallSense summary or transcript (90 days; 10), emails
  (`visible_emails_q`, 30 days; 20), notes (`visible_notes`; 15), colleagues' knowledge on the customer
  (`visible_contributions`; 10). Each candidate is one line of at most 300 characters (free text quoted as
  data) with its kind, id, label and link. The pool's query count is pinned. *Cost if wrong:* an item older
  than its kind's window or deeper than its cap is not found; the caps keep the read and the embedding
  cost bounded.
- **GD-11, retrieval.** The pool is ranked against the issue text with `rank_by_similarity` (the stored
  vectors; a text is embedded once). The best 12 start the evidence (the named ticket, health, renewal and
  contacts are always in it).
- **GD-12, the bounded search loop.** One model call with tools (purpose `agent_diagnose_search`):
  `search_customer(query, kind?)` re-ranks the same pool for another angle and adds at most 6 items per
  call; `browse_knowledge(path)` reads the runner's own OKF bundle (the existing tool, its page cut to 2,000
  characters). At most `agentic.MAX_TOOL_ROUNDS` (3) rounds, then the loop stops; the evidence is capped at
  40 items and 12,000 characters. Its text answer is ignored: only what the tools returned counts. Gemini
  cannot combine tools with a response schema, so the structured answer is a second call (GD-13).
  *Cost if wrong:* two model calls (two AI credits) per diagnosis and a few seconds more; the search call
  can be skipped (owner question Q1) when the first 12 suffice.
- **GD-13, the structured diagnosis.** The existing `agent_diagnose` call (schema enforced) over the
  evidence answers `summary`, `findings` (each citing a gathered `[kind id]`, checked as today) and, on the
  ticket-led path, `related` (GD-14) and `jira: {needed, covered_by, reason}`.
- **GD-14, related items, grouped.** The structured call also names which evidence items bear on the issue
  (`related: [{kind, ref}]`, at most 12), checked like findings: only gathered tags survive. The named ticket
  is always first. They are grouped by kind for the conversation: **tickets**, **conversations** (Slack
  threads and calls), **emails**, **notes** (notes and colleagues' knowledge), at most 5 per group, in the
  model's order, each with its link (a tool's https page, else the record's app path). No similarity floor
  is needed: ranking decides what the model sees, the model decides what is related. With no `related`
  answer the findings' sources stand in. *Cost if wrong:* the model leaves out a related item it saw; the
  findings still cite what matters.
- **GD-15, the facts found (server-checked, never the model's say-so).**
  - *Unanswered email:* the newest received email in the pool with a sender address, in the runner's own
    mailbox or logged with no mailbox, with no later sent email the runner may read in its thread (or, with
    no thread id, to its sender).
  - *Existing Jira coverage:* "covered" only when the model cites a gathered open ticket that came through a
    Jira connector, or the Slack message already has a Jira issue; else "needed".
  - *Who handles Engineering:* `handler_for(record, "engineering")` (account team, then head).
  - *Health and renewal risk:* the health line (GD-3) and the renewal date when it is within 90 days.
- **GD-16, where it lives.** The step's `result.related` and `result.facts` (read by D2's planner), shown in
  `preview.diagnose.related` and `.facts` (null on today's path, so #163's conversation is unchanged).
  Findings and related refs are twice-filtered (GD-6); `diagnosis.may_open` learns `note` and
  `contribution`. A diagnosis that browsed knowledge or read the runner's private mail or message is
  `private` (its summary and model text hidden from other readers, as today).
- **GD-17, budgets (pinned in tests).** Pool reads: a pinned query count; search loop: at most 3 rounds and 6
  results per call; evidence: at most 40 items, 12,000 characters, 300 per item, knowledge page 2,000;
  model calls: 2 (search, diagnosis). Wall time is not pinned in tests (fakes); the run sheet records the
  measured live time.

### D2: a planner proposes the next steps (owner, 2026-10-18)

- **GD-18, the planner.** After a ticket-led diagnosis succeeds, one model call (purpose `agent_plan`,
  schema enforced) reads the diagnosis (summary, findings, facts, the related items' tags) and proposes
  the next steps, in order, from the allowed kinds: `jira.create` (assigned to a member), `mail.send_reply`
  (to the unanswered email), `slack.reply` (to the manager's message), `task.create` (a follow-up to-do for a
  member, e.g. "Schedule a call with Dana Smith" or a to-do for Jesh), `note.create`, `jira.comment` (on the
  covering issue). Nothing is hardcoded: the demo's plan (Jira for Jesh, then the email reply, then Slack
  to Tushar) must come out of the seeded data. A regression test pins it with a stubbed model.
- **GD-19, validated on the server.** Each proposed step is checked by its kind's own `validate` with the
  Slack message's context (`slack_bundles.context_for`), the placeholder check and the twin check, plus the
  planner rules: an allowed kind; on the bundle's record; a `jira.create` only when the facts say a Jira
  issue is needed; a `mail.send_reply` only for the unanswered email the facts name; a `jira.comment` only on
  the covering issue; a member only one who may open the record; every cited `[kind id]` one of the
  diagnosis's related items. At most 5 steps, at most one per kind except `task.create` (2). A step that
  fails is left out and the others stand. Appended once after the diagnosis, in the diagnosis's
  transaction (a retry adds nothing more).
- **GD-20, `jira.create` on top of the project choice.** D2 is cut after `feat/jira-project-choice`
  merges and edits no project logic. The project is the connection's default (KAN) or, with none set, the
  project-choice question comes first ("Which Jira project should this ticket go in?"). With a project, the
  question is "Create a KAN issue and assign it to Jesh Sanghvi?" (no assignee: "Create a KAN issue?"). The
  assignee is editable through the existing picker (Change). The Jira assignee is set only when a Jira user
  has the member's login email; otherwise the issue is created unassigned with the note "Jesh has no account
  in Jira, so the issue is unassigned." instead of failing.
- **GD-21, the reply.** `mail.send_reply` on the unanswered email; the planner writes the body (the
  existing reply rules: no placeholder, no promise of a date, a refund or a discount); editable before it
  runs; sent from the runner's connected Gmail. **Threading:** in the thread when the runner's mailbox holds
  the email's Gmail thread or a Message-ID to answer (`sync.answering_headers`); otherwise a new message to
  the sender with "Re: <subject>" and the original quoted under the body ("On 16 Oct 2026, Dana Smith
  wrote:" then up to 1,500 characters, each line prefixed "> "), added by the server at send. Question:
  "Reply to Dana Smith's email from 2 days ago?" ("from today", "from yesterday", "from N days ago").
- **GD-22, the Slack summary.** `slack.reply` in the manager's thread; the planner writes the text, and the
  server adds the Jira key and link placeholders (`{{step N.ticket_key}}`, `{{step N.ticket_url}}`) when a
  Jira step precedes it. Posts as the runner when they linked Slack (existing). Question: "Tell Tushar in
  Slack what's done?" (the handing colleague's first name, else the sender's).
- **GD-23, other steps' questions.** Server-written from the step: `task.create` "Add a to-do for Jesh
  Sanghvi: <title>?", `note.create` "File a note on Twilio: <title>?", `jira.comment` "Comment on KAN-12?".
- **GD-24, the old trio on this path.** The ticket-led path never proposes `mail.compose` or
  `mail.send_draft` (GD-4); the reply answers the customer's own email instead. Today's path keeps the trio.

### D3 and D4

- **GD-25, the conversation (D3).** The Jira step's result card shows the key (link), project and
  assignee; while asked, the assignee shows with Change (Jira's own list, existing options route). The reply
  shows as an editable email card (To, Subject, Message; "Sent in the thread" or "Sent as a new email with
  the original quoted"). The Slack summary shows its text with the key and link chips, and after it runs
  the posted message's link.
- **GD-26, demo data (D4).** `seed_demo_twilio` gains `--owner tushar|faiz` (default `tushar`: #164's
  behaviour unchanged) and `--contact-email` (or `DEMO_TWILIO_CONTACT_EMAIL`). With `--owner faiz`: Faiz owns
  Twilio; Jesh is made Engineering and Twilio's Engineering `FunctionOwner`; TW-4101 is titled "EU
  verification texts arriving late"; two related tickets and one unrelated ticket are added; an earlier
  Slack thread about EU delays is filed on Twilio; and an unanswered inbound email, 2 days old, from the
  champion about EU verification delays, is filed in **Faiz's** mailbox (requires his connected Gmail and
  `--contact-email`; the address must be one the owner controls: `.example`, `.test`, `.invalid` and
  `twilio.com` are refused). Tickets get no `external_url` (no real issues exist). Idempotent, Alfred only.
- **GD-27, the run sheet** is `docs/demo/twilio-tw4101-runsheet.md` (backend repo), D4. Prod job overrides
  pass `--args` as **one** string (the jobs run `sh -c`); split arguments silently do nothing.

## 3. Privacy and safety

GD-5 to GD-8 restated as rules every delivery tests: read as the decider; another person's private mail
never enters a prompt (`visible_emails_q`); related items and decisions re-checked per reader (twice-filter);
nothing sent without its own Yes; audit holds counts and ids only; every gate carries `# SOC2:AUTH-02`,
every audited write `# SOC2:LOG-01`. Model input quotes every free text as data (`evidence._q`).

## 4. What stays as it is

- #163's guided trio, its question ("Twilio's health dropped from 7.8 to 6.1. Should I diagnose?") and its
  conversation; #164's diagnosis note; #165's sales review (`report.sales`) and its conversation
  (frontend #185/#186); the project-choice work (`needs_project`, its question and route).
- The thread intake (`intake.py`, `whole_trio`): unchanged; GD-1 is Slack message bundles only.

## 5. Owner questions

- **Q1.** Skip the search-loop call when the first 12 ranked items already hold the named ticket and an
  unanswered email (one model call instead of two)? Recommendation: no for the demo (the loop is what makes
  it a real search); revisit if live latency is over 15 seconds.
- **Q5.** Should the unanswered email also be searched beyond 30 days? Recommendation: no; an email older
  than a month is a different conversation, and the reply step would read as stale.
- **Q2.** Jesh becomes an Engineering person in Alfred with `--owner faiz` (seed_alfee made him a CSM). Other
  demos that use Jesh as a CSM change. Recommendation: accept; `--owner tushar` puts nothing back, so the run
  sheet says so.
- **Q3.** Should a handed to-do link to its bundle ("Open the agent's plan")? Recommendation: not now; the
  priority notice and Work's Ready to run already open the bundle.
- **Q4.** "Related Jira issues" names a group that also holds support tickets (TW-n). Recommendation: keep
  the owner's words for the demo; rename to "Related tickets" if non-Jira tickets confuse.
