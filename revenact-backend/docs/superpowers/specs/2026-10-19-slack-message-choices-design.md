# Slack message choices: what should I do? (2026-10-19)

Owner request (2026-10-19): a Slack message that reaches someone (tagged in a channel, or sent with Send to
Alfred) should open with a choice of what to do, not one fixed path: **do what was asked**, **diagnose
first**, **chat about this**, or **not now**. Chat happens in the Ask pane. Every message gets the choice.

Builds on #175 (every offered step is required in the proposer's answer; asking to diagnose always gets
the diagnosis) and the guided diagnose deliveries (D1 to D4).

## 1. What the person sees

Tushar posts "@Jesh can you create a Jira ticket for the Twilio SMS delays?". Jesh opens the item:

> (the Slack message, as the item's source)
> **What should I do?**
> [ **Create the Jira issue** ] [ Diagnose first ] [ Chat about this ] [ Not now ]

- **Do what was asked** (labelled from its first step: "Create the Jira issue", "Reply in Slack", "Add the
  to-do", ...): the model's steps run one at a time, each on its own Yes, with their cards (D3).
- **Diagnose first**: the diagnosis (ticket-led when the message names a visible ticket, then the planner's
  steps; else the trio: diagnose, write the email, send it).
- **Chat about this**: the Ask pane opens with the customer as its context and the message ready to ask
  about. Nothing is decided; the choice stays open.
- **Not now**: stops the item, as today.

The first option is the likeliest: a task ("create", "reply", "assign", ...) puts doing it first; a problem
(the model's `rescue`, or the message asks to diagnose, look into or health-check) puts diagnosing first; a
question with no step to do puts chat first.

## 2. Decisions (CH-n)

- **CH-1, the choice is a step.** A new lead step kind `message.choose` (CS, Sales; Ask at most; made
  only by the Slack proposer) sits at position 1 of every Slack message bundle. A lead makes the bundle
  guided, so the existing conversation, answer bar, one-at-a-time rule, Not now and History all apply.
  Payload: `{"options": [{"key": "task" | "diagnose", "label": str}], "primary": "task" | "diagnose" |
  "chat"}`.
- **CH-2, both tracks are placed up front.** The proposer places the model's steps (the **task** track:
  jira.create, slack.reply, task.create, plan.start, segment.pin, scenario.run, survey.record, in ORDER)
  and the **diagnose** track (the ticket-led diagnosis alone, or the trio), each step's payload marked
  `"track": "task" | "diagnose"`, after the choice step. Each is checked exactly as today (validate,
  placeholders, twins, the trio whole or not at all). The diagnose track is placed whenever the workspace
  offers it (RESCUE allowed) on a matched record, whatever the model said, so the option is always there.
- **CH-3, choosing.** Running the choice step with `fields: {"choice": "task" | "diagnose"}` applies it
  (`result: {"chose": ...}`) and skips every step of the other track, each with the note "Not chosen.".
  The next step asked is the chosen track's first. Chat is not a choice the server records: the step stays
  waiting, and the person can still choose. Not now is the existing stop.
- **CH-4, one track or none.** With only one track placed, the choice still asks (its option, chat, not
  now). On a matched record the diagnose track is nearly always there, so a plain question gets the
  choice with chat first and diagnosing as its option. With neither track (the workspace has the
  diagnosis on Never and the model gave no step), there is no bundle: the Slack card's Chat about this
  (CH-5) covers it.
- **CH-5, messages with no matched customer** get no bundle (a step needs a record to read and act on, and
  its reading rules rely on it). Their Slack card in Work (which every message already gets) shows **Chat
  about this**, opening the Ask pane with the message ready (no customer context).
- **CH-6, the question.** "What should I do?" (the message itself shows above it, in the item's source block).
- **CH-7, nothing runs on its own.** The choice runs nothing outside Alfred; each chosen step still waits
  for its own Yes. The ticket-led D2 planner still adds its steps only after a ticket-led diagnosis.
- **CH-8, audit.** `agent_bundle.chosen` (the bundle, the choice step, the choice, how many steps were
  skipped), ids and counts only.

## 3. API contract

No new route. Every path under `/api/v1/`, `IsAuthenticated`.

- **Step JSON** of `message.choose`: `kind: "message.choose"`, `question` (CH-6), `preview.choose:
  {"options": [{"key", "label"}], "primary": "task" | "diagnose" | "chat", "chosen": null | "task" |
  "diagnose"}`; `editable: ["choice"]`.
- **Choosing:** `POST /agents/bundles/<id>/steps/<choice step id>/run/` with `{"fields": {"choice":
  "task"}}` (the existing guided step run). 400 `{"steps": {"<id>": {"choice": ["Choose one of the
  options."]}}}` for anything not offered. 200 `{"bundle": Bundle}`: the choice step applied, the other
  track's steps `skipped` with note "Not chosen.", `next_step` the chosen track's first.
- **Every other step** carries `payload.track` (not sent); nothing else changes.

- **CH-6, the diagnose track plans its own steps (owner, 2026-12-05).** The owner asked that no pipeline be
  fixed: whatever the source, Alfred diagnoses on a Yes, then proposes the steps the findings call for
  (sometimes a Jira issue and a Slack reply, sometimes only an email), each on its own Yes or No; a person
  may still say "no, just reply in Slack" (the task track). So the diagnose track is the diagnosis alone for
  every Slack message; one that names no ticket is led by the message's own text (`message_led`), and the
  planner of the guided diagnose demo (GD-18) runs after it, now also able to propose a new email (written,
  then sent, each on its own Yes) when there is none to answer. The planned Slack reply is placed last by
  the server.
- **CH-7, threads get the same two tracks (owner, 2026-12-05).** A bundle made from an email, a helpdesk
  ticket, a webhook or a Slack thread that is not an escalation opens with the choice, holds the agent's own
  steps as the task track and ends with a message-led diagnosis, planned as in CH-6. *Assumptions:* a thread
  with nothing to do and no call for a diagnosis still makes no bundle (else every filed email would raise
  one); the diagnosis is led by the bundle's title and reason, since every reader of the bundle may read
  those but not always the thread; a plan on a thread never holds a Slack reply (there is no message to
  answer), so telling people in Slack about an email's issue is not offered yet; escalation bundles keep
  their own fixed steps. *Cost if wrong:* a workspace turns it off by putting the diagnosis on Never.

- **CH-8, a plan on a thread may post in Slack (owner, 2026-12-05).** The owner asked that an email's or a
  ticket's issue can be told in Slack. The planner picks one of the internal channels the runner may use; the
  server checks it, asks it last, and a person may change the channel or the words before Yes.
  *Assumptions:* never a channel shared outside the company; no @-mention of a person (the step's rule is
  that only people already in a conversation are named, and a new post has none). *Cost if wrong:* the
  mention is a follow-up on the same step.
- **CH-9, the post may name one member (owner, 2026-12-05).** The owner asked for the @-mention. The planner
  may pick one member, of those who may open the record and linked their own Slack account (the only way
  Alfred knows who a member is in Slack); the server checks it when the plan is placed and again as the post
  goes out, and the person sees the name in the question before Yes. *Assumptions:* one member, never a
  channel-wide ping; a member who has not linked Slack cannot be named. *Cost if wrong:* looking members up
  in Slack by email is a follow-up.
- **CH-10, a member is matched to Slack by email (owner, 2026-12-05).** The owner asked that a member who
  has not linked Slack can still be named. The chosen member's email is looked up in the channel's Slack
  workspace through the connection's bot, as the plan is placed and again as the post goes out; a linked
  account is preferred. *Assumptions:* the member's Alfred email is their Slack email; the email is sent
  only to the company's own Slack and never stored on the step. *Cost if wrong:* nobody is named and the
  post stands.
- **CH-11, a Slack message's plan always answers in Slack (owner, 2026-12-06).** The owner ran a plan that
  made the Jira issue and never replied to the colleague who asked. The planner is told the reply is
  expected, and when it leaves it out the server adds the card's own draft, last. *Assumption:* a colleague
  who asked in Slack always wants an answer there; the person can skip the step. *Cost if wrong:* one
  step to skip.

## 4. Not in this change

Google push notifications; a chat thread inside the item (the owner chose the Ask pane); choosing after a
track has started.
