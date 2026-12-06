# Guided diagnose demo, delivery 3 (frontend): the planned steps in the conversation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the guided conversation, D2's planned steps are asked with a card each: the Jira issue (summary, project, assignee with **Change**), the reply as an email card (To, From, Subject, Message, editable with **Edit**, and whether it goes in the thread or as a new email with the original quoted), and the Slack summary (its text with the Jira key and link as chips). Once run, each says what happened ("Created KAN-12, assigned to Jesh Sanghvi.", "Sent in the thread.", "Posted in Slack.") with its links and the server's note.

**Architecture:** One words module, `features/agents/plannedText.ts`, and one component file, `components/work/PlannedSteps.tsx` (`PlannedAsk`, `PlannedResult`). The email card and editor move out of `GuidedConversation.tsx` into `components/work/GuidedEmail.tsx` so both files use them. `useGuided` gains `picked` (fields a card chose, sent with Yes) and its email draft reads a list `to` (the reply's) as well as a string (the draft's). No slice, no route, no new API call; every key read already exists (contract D2: no new preview key).

**Tech Stack:** React 19, TypeScript strict, Tailwind v4 tokens, Vitest + Testing Library + user-event, lucide-react.

**Spec:** backend `docs/superpowers/specs/2026-10-18-guided-diagnose-demo-design.md` GD-20 to GD-25. **API contract (binding):** backend `docs/superpowers/plans/2026-10-18-guided-diagnose-d2-api.md` (branch `feat/guided-diagnose-d2`).

## Global Constraints

- Worktree `/Users/tusharaggarwal/Desktop/Projects/Revenact/react-ts-app-gd3`, branch `feat/guided-diagnose-d3` (cut from `feat/guided-diagnose-demo` 226ca126; its first commit holds this plan). `node_modules` is linked (never commit it). `git add <explicit paths>` only; never `git add -A`, never `git stash`, never prettier.
- Commands: `npx vitest run <path> --maxWorkers=2`, `npx tsc -b`, `npm run lint`, `npm run build`. The whole suite once, in Task 3.
- Every commit is a conventional commit ending with exactly `Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>`.
- `revenact-design` rules: tokens only, `TYPE.*` sizes, weights 400/600, no shadows, lucide icons `aria-hidden`, no card inside a card (the cards are `li`s in the thread, beside the bubble, as the draft's is), ` · ` between meta items, 44px targets on phones. The UI ratchet stays at `BASELINE`.
- The server writes every question; the frontend draws only what the server sends and never builds a link it did not send.
- Copy word for word as this plan gives it; sentence case; no em dash.
- Tests: unit + integration (jsdom) + the e2e journey; only `fetch` is stubbed, in contract shapes, fake people.

## Decisions (frontend)

1. **Which steps get a card.** In a guided bundle, `jira.create`, `mail.send_reply` and `slack.reply` (the trio never holds them, so in a guided bundle they are always planned steps). The card is drawn under the question while the step is the one asked now, never while `needsProject(step)` (the project choice comes first).
2. **Jira card.** The summary (semibold), then `Project` and `Assignee` rows (`dl`, `TYPE.meta`); `Assignee` shows the picked name, else the preview's, else "Nobody yet", with a quiet **Change** button (aria-expanded) that opens the `jira_assignees` picker; **Done** closes it, keeping the pick. The pick is sent with Yes as `fields.assignee` (`{id, name}`).
3. **Reply card.** The email card (as the draft's): To (the step's `fields.to`, comma-joined), From (`preview.mail.from`), Subject and Message (`fields`). Under it, `TYPE.meta`: "Goes in the thread." when `preview.mail.threaded`, else "Goes as a new email with the original quoted.". **Edit** in the answer bar turns it into To, Subject and Message fields; To is sent back as a list.
4. **Slack card.** Label "Your reply in Slack", the text with each placeholder as a chip (`PlaceholderText`), then `channel · as` in `TYPE.meta`.
5. **After it ran.** One agent bubble: Jira "Created KAN-12, assigned to Jesh Sanghvi." ("Created KAN-12." when unassigned: the step has a note); reply "Sent in the thread." / "Sent as a new email with the original quoted."; Slack "Posted in Slack."; then the note (muted) and `StepLinks`.

## File Structure

| File | Responsibility |
|---|---|
| Create `src/features/agents/plannedText.ts` (+ `.test.ts`) | `PLANNED` words, `isPlannedCard`, `createdText`, `addressesOf`, `addressList` |
| Modify `src/features/agents/guidedText.ts` | `emailDraftOf` reads a list `to`; `changedEmail` returns `StepFields`, a list `to` back as a list |
| Modify `src/components/work/useGuided.ts` | `picked`, `setPicked`; Yes sends them |
| Create `src/components/work/GuidedEmail.tsx` | `EmailCard`, `EmailEditor` (moved, unchanged) |
| Create `src/components/work/PlannedSteps.tsx` | `PlannedAsk`, `PlannedResult` |
| Modify `src/components/work/GuidedConversation.tsx` | uses the moved email parts, `PlannedAsk` under the question, `PlannedResult`, Edit for the reply |
| Modify `src/features/agents/testGuided.ts` | `B_PLANNED` and its results |
| Create `src/components/work/PlannedSteps.test.tsx`, `src/e2e/guidedPlan.test.tsx` | tests |
| Modify `docs/03-ui-ux-design.md`, `docs/04-app-flow.md`, `.agents/workflows/repo-architecture.md` | docs |

---

### Task 1: Words, the fixture, and Yes sends what a card picked

**Files:** Create `src/features/agents/plannedText.ts`, `src/features/agents/plannedText.test.ts`; modify `guidedText.ts`, `useGuided.ts`, `testGuided.ts`.

**Interfaces:** Produces `PLANNED`, `isPlannedCard(step)`, `createdText(key, assignee)`, `addressesOf(value)`, `addressList(text)`; `B_PLANNED` (bundle 840: 841 diagnose applied, 842 `jira.create`, 843 `mail.send_reply`, 844 `slack.reply`, all proposed, `next_step` 842); `guided.picked`, `guided.setPicked`.

- [ ] **Step 1: Write the failing tests** (`src/features/agents/plannedText.test.ts`)

```ts
import { describe, expect, it } from 'vitest';
import { PLANNED, addressList, addressesOf, createdText, isPlannedCard } from './plannedText';
import { changedEmail, emailDraftOf } from './guidedText';
import { B_PLANNED } from './testGuided';

const [, jira, reply, slack] = B_PLANNED.steps;

describe('planned steps (guided diagnose demo D3)', () => {
  it('cards only the planned kinds', () => {
    expect([jira, reply, slack].map(isPlannedCard)).toEqual([true, true, true]);
    expect(isPlannedCard(B_PLANNED.steps[0])).toBe(false);
  });

  it('says what was made', () => {
    expect(createdText('KAN-12', 'Jesh Sanghvi')).toBe('Created KAN-12, assigned to Jesh Sanghvi.');
    expect(createdText('KAN-12', null)).toBe('Created KAN-12.');
    expect(PLANNED.NEW_EMAIL).toBe('Sent as a new email with the original quoted.');
  });

  it('reads and writes a list of addresses', () => {
    expect(addressesOf(['dana@example.org', 'ops@example.org'])).toBe('dana@example.org, ops@example.org');
    expect(addressList(' dana@example.org, ,ops@example.org ')).toEqual(['dana@example.org', 'ops@example.org']);
  });

  it("edits the reply's email with To as a list", () => {
    const draft = emailDraftOf(reply);
    expect(draft.to).toBe('dana@example.org');
    expect(changedEmail(reply, { ...draft, to: 'dana@example.org, ops@example.org' })).toEqual({ to: ['dana@example.org', 'ops@example.org'] });
    expect(changedEmail(reply, { ...draft, body: 'Hi Dana, new words.' })).toEqual({ body: 'Hi Dana, new words.' });
  });
});
```

- [ ] **Step 2: Run them to see them fail.** `npx vitest run src/features/agents/plannedText.test.ts --maxWorkers=2`. Expected: cannot find `./plannedText`.

- [ ] **Step 3: The words** (`src/features/agents/plannedText.ts`)

```ts
// Guided diagnose demo D3 (backend contract 2026-10-18-guided-diagnose-d2-api):
// the words of the planned steps' cards. The questions are the server's. No em dash.
import type { BundleStep } from './bundleTypes';

export const PLANNED = {
  PROJECT: 'Project',
  ASSIGNEE: 'Assignee',
  NOBODY: 'Nobody yet',
  CHANGE: 'Change',
  DONE: 'Done',
  WILL_THREAD: 'Goes in the thread.',
  WILL_QUOTE: 'Goes as a new email with the original quoted.',
  IN_THREAD: 'Sent in the thread.',
  NEW_EMAIL: 'Sent as a new email with the original quoted.',
  SLACK_REPLY: 'Your reply in Slack',
  POSTED: 'Posted in Slack.',
} as const;

const KINDS = ['jira.create', 'mail.send_reply', 'slack.reply'];

/** A planned step drawn with its own card (frontend Decision 1). */
export function isPlannedCard(step: BundleStep): boolean {
  return KINDS.includes(step.kind);
}

export function createdText(key: string, assignee: string | null): string {
  return assignee ? `Created ${key}, assigned to ${assignee}.` : `Created ${key}.`;
}

/** A step's `to` (a list for a reply, a string for a draft) as one line. */
export function addressesOf(value: unknown): string {
  if (Array.isArray(value)) return value.filter((v): v is string => typeof v === 'string').join(', ');
  return typeof value === 'string' ? value : '';
}

export function addressList(text: string): string[] {
  return text
    .split(',')
    .map((part) => part.trim())
    .filter(Boolean);
}
```

- [ ] **Step 4: The draft reads a list.** In `guidedText.ts` import `addressList, addressesOf` from `./plannedText` and `StepFields` (type) from `./bundleTypes`; make `emailDraftOf` return `{ to: addressesOf(step.fields.to), subject: text('subject'), body: text('body') }`, and `changedEmail`:

```ts
/** Only the fields the reader changed, among those the server lets them edit;
 *  a list `to` (a reply's) goes back as a list. */
export function changedEmail(step: BundleStep, draft: EmailDraft): StepFields {
  const was = emailDraftOf(step);
  const out: StepFields = {};
  for (const key of ['to', 'subject', 'body'] as const) {
    if (!step.editable.includes(key) || draft[key] === was[key]) continue;
    out[key] = key === 'to' && Array.isArray(step.fields.to) ? addressList(draft.to) : draft[key];
  }
  return out;
}
```

- [ ] **Step 5: Yes sends a card's picks.** In `useGuided.ts`: `const [picked, setPicked] = useState<StepFields>({});`; in `take` add `setPicked({});`; in `yes` send `{ ...(editing ? changedEmail(next, email) : {}), ...picked }`; return `picked, setPicked`.

- [ ] **Step 6: The fixture.** Append to `testGuided.ts` (fake people) and add `B_PLANNED` to `stubGuided`'s default bundles:

```ts
const KAN_URL = 'https://alfred.atlassian.net/browse/KAN-12';

/** D2: a ticket-led diagnosis that ran, and the planner's three steps waiting. */
export const B_PLANNED: Bundle = bundle({
  id: 840,
  title: 'Twilio: EU verification texts arriving late (TW-4101)',
  record: TWILIO_RECORD,
  source: { ...SLACK_MESSAGE_SOURCE, excerpt: '@Faiz Twilio is unhappy with us (TW-4101). Can you please diagnose?' },
  routed_to: 'person',
  guided: true,
  priority: 'high',
  next_step: 842,
  can_stop: true,
  run_by: { id: 1, name: 'Alice' },
  steps: [
    step({ id: 841, position: 1, status: 'applied', kind: 'record.diagnose', label: KIND_LABEL['record.diagnose'], title: 'Diagnose what is going on with Twilio', question: 'Should I diagnose?', preview: { diagnose: TICKET_LED_AFTER } }),
    step({
      id: 842,
      position: 2,
      kind: 'jira.create',
      label: KIND_LABEL['jira.create'],
      title: 'Create a Jira issue: Twilio: EU verification texts arriving late',
      question: 'Create a KAN issue and assign it to Jesh Sanghvi?',
      outside: true,
      irreversible: true,
      fields: { project: 'KAN', issue_type: { id: '', name: 'Task' }, summary: 'Twilio: EU verification texts arriving late', description: 'EU verification texts arrive 40+ seconds late.', priority: { id: '', name: 'High' }, assignee: null },
      editable: ['project', 'issue_type', 'summary', 'description', 'priority', 'assignee'],
      preview: { jira: { site: 'alfred.atlassian.net', project: 'KAN', issue_type: 'Task', summary: 'Twilio: EU verification texts arriving late', excerpt: 'EU verification texts arrive 40+ seconds late.', priority: 'High', assignee: { name: 'Jesh Sanghvi', matched_later: true }, as: 'Alice', as_you: true, needs_project: false, project_choices: [], can_create_project: false, suggested_project: null } },
    }),
    step({
      id: 843,
      position: 3,
      kind: 'mail.send_reply',
      label: KIND_LABEL['mail.send_reply'],
      title: 'Reply to Dana Smith',
      question: "Reply to Dana Smith's email from 2 days ago?",
      outside: true,
      irreversible: true,
      fields: { to: ['dana@example.org'], cc: [], subject: 'Re: EU verification texts are still late', body: 'Hi Dana,\n\nWe found the cause and are fixing it.' },
      editable: ['to', 'cc', 'subject', 'body'],
      preview: { mail: { from: 'alice@acme.io', to: ['dana@example.org'], cc: [], subject: 'Re: EU verification texts are still late', excerpt: 'Hi Dana, We found the cause and are fixing it.', threaded: false } },
    }),
    step({
      id: 844,
      position: 4,
      kind: 'slack.reply',
      label: KIND_LABEL['slack.reply'],
      title: 'Reply to Tushar in Slack',
      question: "Tell Tushar in Slack what's done?",
      outside: true,
      fields: { text: 'Diagnosed Twilio: logged as {{step 2.ticket_key}} ({{step 2.ticket_url}}) and replied to Dana.' },
      editable: ['text'],
      placeholders: [
        { field: 'text', step: 2, key: 'ticket_key', label: 'Jira key' },
        { field: 'text', step: 2, key: 'ticket_url', label: 'Jira link' },
      ],
      preview: { slack: { channel: '#twilio', in_thread: true, as: 'Alice', excerpt: 'Diagnosed Twilio: logged as ...', as_you: true } },
    }),
  ],
});
```

and to `RESULTS`:

```ts
  'jira.create': (s, fields) => {
    const picked = fields.assignee && typeof fields.assignee === 'object' ? (fields.assignee as { name: string }).name : null;
    const jira = s.preview.jira;
    return {
      outputs: { ticket_key: 'KAN-12', ticket_url: KAN_URL },
      links: [{ label: 'Open KAN-12 in Jira', url: KAN_URL, external: true }],
      preview: jira ? { jira: { ...jira, assignee: picked ? { name: picked, matched_later: false } : jira.assignee } } : s.preview,
    };
  },
  'mail.send_reply': () => ({ links: [{ label: 'Open the sent email', url: '/communications?source=mailbox:google&message=12', external: false }] }),
  'slack.reply': () => ({ links: [{ label: 'Open in Slack', url: 'https://alfred.slack.com/archives/C0TW/p1760000000000200', external: true }] }),
```

(If `step()` does not accept a field named here, read `testBundleFixtures.ts` `step` and pass it the way the other fixtures do. If the stub's step run ignores `fields` for these kinds, pass them through to `RESULTS` as `mail.send_draft`'s are.)

- [ ] **Step 7: Run.** `npx vitest run src/features/agents/plannedText.test.ts src/components/work/GuidedConversation.test.tsx --maxWorkers=2 && npx tsc -b`. Expected: PASS.

- [ ] **Step 8: Commit** `feat(work): the planned steps' words, and Yes sends what a card picked`.

---

### Task 2: The cards under the question, and what happened after

**Files:** Create `src/components/work/GuidedEmail.tsx`, `src/components/work/PlannedSteps.tsx`, `src/components/work/PlannedSteps.test.tsx`; modify `GuidedConversation.tsx`.

**Interfaces:** Consumes Task 1. Produces `<PlannedAsk step bundle guided fresh />`, `<PlannedResult step fresh />`; `EmailCard`, `EmailEditor` exported from `GuidedEmail.tsx`.

- [ ] **Step 1: Write the failing tests** (`src/components/work/PlannedSteps.test.tsx`)

```tsx
import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { OUTSIDE } from '../../features/agents/bundleText';
import { GUIDED } from '../../features/agents/guidedText';
import { PLANNED } from '../../features/agents/plannedText';
import { B_PLANNED, stepRuns, stubGuided } from '../../features/agents/testGuided';
import { renderWork } from '../../pages/work/testPages';
import { resetViewport } from '../../test/viewport';

const open = async () => {
  renderWork(`/work?queue=mine&bundle=${B_PLANNED.id}`);
  return screen.findByRole('dialog', { name: B_PLANNED.title });
};
const bar = (panel: HTMLElement) => within(panel).getByRole('group', { name: GUIDED.ANSWER });
const thread = (panel: HTMLElement) => within(panel).getByRole('list', { name: GUIDED.THREAD });

describe('planned steps in the conversation (guided diagnose demo D3)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetViewport();
    document.body.style.overflow = '';
  });

  it('asks for the Jira issue with its card: summary, project, assignee', async () => {
    stubGuided();
    const panel = await open();
    expect(within(thread(panel)).getByText('Create a KAN issue and assign it to Jesh Sanghvi?')).toBeInTheDocument();
    const card = within(panel).getByRole('article', { name: 'Twilio: EU verification texts arriving late' });
    expect(within(card).getByText('KAN')).toBeInTheDocument();
    expect(within(card).getByText('Jesh Sanghvi')).toBeInTheDocument();
  });

  it('Change picks another assignee, and Yes sends them', async () => {
    const stub = stubGuided();
    const panel = await open();
    const card = within(panel).getByRole('article', { name: 'Twilio: EU verification texts arriving late' });
    await userEvent.click(within(card).getByRole('button', { name: PLANNED.CHANGE }));
    await userEvent.selectOptions(await within(card).findByLabelText(OUTSIDE.ASSIGNEE), 'acc-erin');
    await userEvent.click(within(card).getByRole('button', { name: PLANNED.DONE }));
    expect(within(card).getByText('Erin Eng')).toBeInTheDocument();
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.YES }));
    await waitFor(() => expect(stepRuns(stub.spy)).toEqual([{ step: 842, body: { fields: { assignee: { id: 'acc-erin', name: 'Erin Eng' } } } }]));
    expect(await within(thread(panel)).findByText('Created KAN-12, assigned to Erin Eng.')).toBeInTheDocument();
  });

  it('the reply is an email card that says it goes as a new email, and Edit changes it', async () => {
    const stub = stubGuided({ bundles: [{ ...B_PLANNED, next_step: 843, steps: B_PLANNED.steps.map((s) => (s.id === 842 ? { ...s, status: 'applied' as const } : s)) }] });
    const panel = await open();
    const card = within(panel).getByRole('article', { name: 'Re: EU verification texts are still late' });
    expect(within(card).getByText('dana@example.org')).toBeInTheDocument();
    expect(within(panel).getByText(PLANNED.WILL_QUOTE)).toBeInTheDocument();
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.EDIT }));
    const message = within(panel).getByLabelText(GUIDED.BODY);
    await userEvent.clear(message);
    await userEvent.type(message, 'Hi Dana, fixed today.');
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.YES }));
    await waitFor(() => expect(stepRuns(stub.spy)).toEqual([{ step: 843, body: { fields: { body: 'Hi Dana, fixed today.' } } }]));
    expect(await within(thread(panel)).findByText(PLANNED.NEW_EMAIL)).toBeInTheDocument();
  });

  it('the Slack summary shows the Jira key and link as chips', async () => {
    stubGuided({ bundles: [{ ...B_PLANNED, next_step: 844, steps: B_PLANNED.steps.map((s) => (s.id === 842 || s.id === 843 ? { ...s, status: 'applied' as const } : s)) }] });
    const panel = await open();
    const card = within(panel).getByRole('article', { name: PLANNED.SLACK_REPLY });
    expect([...card.querySelectorAll('[data-part="placeholder"]')].map((chip) => chip.textContent)).toHaveLength(2);
    expect(within(card).getByText('#twilio · Alice')).toBeInTheDocument();
  });

  it('a Jira step waiting on its project shows the project choice, not the card', async () => {
    const waiting = B_PLANNED.steps[1];
    stubGuided({ bundles: [{ ...B_PLANNED, steps: B_PLANNED.steps.map((s) => (s.id === 842 ? { ...waiting, preview: { jira: { ...waiting.preview.jira!, needs_project: true, project_choices: [{ key: 'KAN', name: 'Kanban' }] } } } : s)) }] });
    const panel = await open();
    expect(within(panel).queryByRole('article', { name: 'Twilio: EU verification texts arriving late' })).toBeNull();
  });
});
```

(Read `stepRuns` in `testGuided.ts` and use its real shape if it differs.)

- [ ] **Step 2: Run them to see them fail.** `npx vitest run src/components/work/PlannedSteps.test.tsx --maxWorkers=2`.

- [ ] **Step 3: Move the email parts.** Cut `EmailCard` and `EmailEditor` out of `GuidedConversation.tsx` into `src/components/work/GuidedEmail.tsx` unchanged, each `export function`, with the imports they use; import them back into `GuidedConversation.tsx`.

- [ ] **Step 4: The cards** (`src/components/work/PlannedSteps.tsx`)

```tsx
import { useId, useState, type ReactNode } from 'react';
import { OUTSIDE } from '../../features/agents/bundleText';
import type { Bundle, BundleStep, PickValue } from '../../features/agents/bundleTypes';
import { PLANNED, addressesOf, createdText } from '../../features/agents/plannedText';
import { Card, QUIET, TYPE } from '../ui';
import { EmailCard, EmailEditor } from './GuidedEmail';
import { AgentBubble } from './GuidedParts';
import { PickSelect } from './PickSelect';
import { PlaceholderText } from './PlaceholderText';
import { StepLinks } from './StepLinks';
import { usePickList } from './usePickList';
import type { Guided } from './useGuided';

const text = (step: BundleStep, key: string) => (typeof step.fields[key] === 'string' ? String(step.fields[key]) : '');

/** Guided diagnose demo D3: a planned step's card, under the question asked now. */
export function PlannedAsk({ step, bundle, guided, fresh }: { step: BundleStep; bundle: Bundle; guided: Guided; fresh: boolean }) {
  let card: ReactNode;
  if (step.kind === 'jira.create') card = <JiraCard step={step} bundle={bundle} guided={guided} />;
  else if (step.kind === 'mail.send_reply') card = guided.editing ? <EmailEditor guided={guided} /> : <ReplyCard step={step} />;
  else card = <SlackCard step={step} />;
  return (
    <li data-part="planned-card" className={`ml-8 flex max-w-[calc(100%-2rem)] flex-col gap-1 sm:max-w-[80%] ${fresh ? 'animate-fade-up' : ''}`.trim()}>
      {card}
    </li>
  );
}

function JiraCard({ step, bundle, guided }: { step: BundleStep; bundle: Bundle; guided: Guided }) {
  const id = useId();
  const jira = step.preview.jira;
  const [changing, setChanging] = useState(false);
  const project = jira?.project || text(step, 'project');
  const mayChange = step.can_run && step.editable.includes('assignee');
  const people = usePickList({ bundleId: bundle.id, stepId: step.id, list: 'jira_assignees', project, enabled: changing && mayChange });
  const picked = guided.picked.assignee as PickValue | undefined;
  const shown = picked?.name ?? jira?.assignee?.name ?? null;
  const summary = jira?.summary || text(step, 'summary');
  return (
    <Card as="article" aria-label={summary || step.title}>
      <div className="flex flex-col gap-2">
        <p className={`${TYPE.body} break-words font-semibold`}>{summary}</p>
        <dl className={`flex flex-col gap-1 ${TYPE.meta}`}>
          {project ? (
            <div className="flex min-w-0 gap-2">
              <dt className="w-20 shrink-0">{PLANNED.PROJECT}</dt>
              <dd className="min-w-0 text-ink">{project}</dd>
            </div>
          ) : null}
          <div className="flex min-w-0 flex-wrap items-center gap-x-2">
            <dt className="w-20 shrink-0">{PLANNED.ASSIGNEE}</dt>
            <dd className="min-w-0 text-ink">{shown ?? PLANNED.NOBODY}</dd>
            {mayChange ? (
              <button type="button" aria-expanded={changing} onClick={() => setChanging(!changing)} className={QUIET}>
                {changing ? PLANNED.DONE : PLANNED.CHANGE}
              </button>
            ) : null}
          </div>
        </dl>
        {changing ? (
          <PickSelect id={`${id}-assignee`} label={OUTSIDE.ASSIGNEE} list="jira_assignees" state={people.state} retry={people.retry} value={picked ?? null} onChange={(value) => value && guided.setPicked((prev) => ({ ...prev, assignee: value }))} error={guided.fieldErrors.assignee} />
        ) : null}
      </div>
    </Card>
  );
}

function ReplyCard({ step }: { step: BundleStep }) {
  const mail = step.preview.mail;
  return (
    <>
      <EmailCard to={addressesOf(step.fields.to) || (mail?.to ?? []).join(', ')} from={mail?.from ?? ''} subject={text(step, 'subject') || mail?.subject || ''} body={text(step, 'body') || mail?.excerpt || ''} />
      <p data-part="threading" className={TYPE.meta}>
        {mail?.threaded ? PLANNED.WILL_THREAD : PLANNED.WILL_QUOTE}
      </p>
    </>
  );
}

function SlackCard({ step }: { step: BundleStep }) {
  const slack = step.preview.slack;
  const body = text(step, 'text') || slack?.excerpt || '';
  return (
    <Card as="article" aria-label={PLANNED.SLACK_REPLY}>
      <div className="flex flex-col gap-2">
        <p className={TYPE.label}>{PLANNED.SLACK_REPLY}</p>
        <p className={`${TYPE.body} max-w-[68ch] whitespace-pre-line break-words`}>
          <PlaceholderText text={body} placeholders={step.placeholders.filter((p) => p.field === 'text')} />
        </p>
        {slack?.channel ? <p className={TYPE.meta}>{[slack.channel, slack.as].filter(Boolean).join(' · ')}</p> : null}
      </div>
    </Card>
  );
}

/** What a planned step did (frontend Decision 5). */
export function PlannedResult({ step, fresh }: { step: BundleStep; fresh: boolean }) {
  const p = step.preview;
  let line = step.title;
  if (step.kind === 'jira.create') {
    const key = String(step.outputs.ticket_key ?? '');
    // A note means it went unassigned (GD-20).
    if (key) line = createdText(key, step.note ? null : p.jira?.assignee?.name ?? null);
  } else if (step.kind === 'mail.send_reply') line = p.mail?.threaded ? PLANNED.IN_THREAD : PLANNED.NEW_EMAIL;
  else if (step.kind === 'slack.reply') line = PLANNED.POSTED;
  return (
    <AgentBubble fresh={fresh} part="planned-result">
      <p>{line}</p>
      {step.note ? <p className="text-ink-muted">{step.note}</p> : null}
      <StepLinks links={step.links ?? []} />
    </AgentBubble>
  );
}
```

- [ ] **Step 5: Wire them in.** In `GuidedConversation.tsx`: import `isPlannedCard` and `PlannedAsk`, `PlannedResult`. In `Line`'s `ask` branch, after the `ProjectAnswer` line, add

```tsx
        {step.status === 'proposed' && step.id === guided.next?.id && isPlannedCard(step) && !needsProject(step) ? <PlannedAsk step={step} bundle={bundle} guided={guided} fresh={fresh} /> : null}
```

In `Result`, before the last `return`: `if (isPlannedCard(step)) return <PlannedResult step={step} fresh={fresh} />;`. In `GuidedAnswerBar`, `mayEdit` becomes `(step?.kind === 'mail.send_draft' || step?.kind === 'mail.send_reply') && step.can_run && step.editable.length > 0`.

- [ ] **Step 6: Run.** `npx vitest run src/components/work/PlannedSteps.test.tsx src/components/work/GuidedConversation.test.tsx src/test/uiRatchet.test.ts --maxWorkers=2 && npx tsc -b && npx eslint src/components/work src/features/agents`. Expected: PASS, ratchet at baseline.

- [ ] **Step 7: Commit** `feat(work): the planned steps' cards: the Jira issue with Change, the reply, the Slack summary`.

---

### Task 3: The journey, docs and the full check

**Files:** Create `src/e2e/guidedPlan.test.tsx`; modify the three docs.

- [ ] **Step 1: The journey** (`src/e2e/guidedPlan.test.tsx`): at 390px, open `B_PLANNED`, answer Yes three times (Jira, reply, Slack), each card and question in turn, ending with "Created KAN-12, assigned to Jesh Sanghvi.", "Sent as a new email with the original quoted.", "Posted in Slack." and the Done bubble.

```tsx
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GUIDED } from '../features/agents/guidedText';
import { PLANNED } from '../features/agents/plannedText';
import { B_PLANNED, stubGuided } from '../features/agents/testGuided';
import { renderWork } from '../pages/work/testPages';
import { resetViewport, setViewport } from '../test/viewport';

// End-to-end tier (jsdom): the real router, pages and store; only fetch is
// stubbed, in the guided diagnose D2 contract's shapes. Fake people. No em dash.

afterEach(() => {
  vi.unstubAllGlobals();
  resetViewport();
  document.body.style.overflow = '';
});

describe('Guided diagnose demo D3, end to end', () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('on a phone: the Jira issue, the reply and the Slack summary, each on its own Yes', { timeout: 60000 }, async () => {
    setViewport(390);
    stubGuided();
    renderWork(`/work?queue=mine&bundle=${B_PLANNED.id}`);
    const panel = await screen.findByRole('dialog', { name: B_PLANNED.title });
    const yes = () => userEvent.click(within(panel).getByRole('button', { name: GUIDED.YES }));
    expect(within(panel).getByText('Create a KAN issue and assign it to Jesh Sanghvi?')).toBeInTheDocument();
    await yes();
    expect(await within(panel).findByText('Created KAN-12, assigned to Jesh Sanghvi.')).toBeInTheDocument();
    expect(within(panel).getByText("Reply to Dana Smith's email from 2 days ago?")).toBeInTheDocument();
    await yes();
    expect(await within(panel).findByText(PLANNED.NEW_EMAIL)).toBeInTheDocument();
    expect(within(panel).getByText("Tell Tushar in Slack what's done?")).toBeInTheDocument();
    await yes();
    expect(await within(panel).findByText(PLANNED.POSTED)).toBeInTheDocument();
    expect(within(panel).getByRole('link', { name: GUIDED.OPEN_HISTORY })).toBeInTheDocument();
  });
});
```

Run `npx vitest run src/e2e/guidedPlan.test.tsx --maxWorkers=2`. Expected: PASS.

- [ ] **Step 2: Docs.** `docs/03-ui-ux-design.md` (after the ticket-led diagnosis paragraph): the planned steps' cards (Decisions 1 to 5). `docs/04-app-flow.md` (after the D1 paragraph): after the diagnosis, the planned steps asked one at a time with their cards; nothing is sent until each Yes. `.agents/workflows/repo-architecture.md`: `features/agents/plannedText.ts`, `components/work/PlannedSteps.tsx`, `components/work/GuidedEmail.tsx`.

- [ ] **Step 3: The full check.** `npx vitest run --maxWorkers=2`, `npx tsc -b`, `npm run lint`, `npm run build`, the ratchet, and `grep -rn "—"` over the new files. Expected: all pass (a timeout in an untouched file is rerun alone before it counts).

- [ ] **Step 4: Commit** `test(e2e): the planned steps' journey; docs`.

## Self-review notes

- GD-25 coverage: the Jira card with key (result), project and assignee with Change (Task 2); the reply as an editable email card with the threading line (Tasks 1, 2); the Slack summary with key and link chips and, after it runs, its link (Task 2, `StepLinks`). The questions are the server's (GD-20 to GD-23); the project choice still comes first (Decision 1).
- Names across tasks: `PLANNED`, `isPlannedCard`, `createdText`, `addressesOf`, `addressList`, `B_PLANNED`, `picked`, `setPicked`, `PlannedAsk`, `PlannedResult`, `EmailCard`, `EmailEditor`.
