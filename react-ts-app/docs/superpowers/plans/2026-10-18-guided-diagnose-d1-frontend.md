# Guided diagnose demo, delivery 1 (frontend): the diagnosis in the conversation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the guided conversation, a ticket-led diagnosis asks "Should I diagnose?" with the health drop as a quiet context line under it, and, once it ran, shows under the summary and findings four groups of related items with links (Related Jira issues, Related conversations, Related emails, Related notes; the named ticket and the unanswered email marked) and "What I found": whether a Jira issue is needed or which one covers it, who handles Engineering, the email still waiting for a reply, and the health and renewal risk. Today's guided bundles (#163) and the sales review (#165, #185/#186) look exactly as they do now.

**Architecture:** One pure module, `features/agents/diagnoseText.ts` (words, group order, the fact lines, "2 days ago"), and two components, `components/work/DiagnoseRelated.tsx` (the groups) and `components/work/DiagnoseFacts.tsx` (What I found), drawn by `GuidedConversation`'s `Result` for `record.diagnose` only when `preview.diagnose.related` / `.facts` are present. The question bubble shows `preview.diagnose.context` under the question. Types gain optional keys only. No slice, no route, no new API call.

**Tech Stack:** React 19, TypeScript (strict, `noUnusedLocals`, `noUnusedParameters`, `verbatimModuleSyntax`), Tailwind v4 tokens, Vitest + Testing Library (jsdom) + user-event, lucide-react.

**Spec:** backend `docs/superpowers/specs/2026-10-18-guided-diagnose-demo-design.md` (GD-1 to GD-17). **API contract (binding, read-only):** `/Users/tusharaggarwal/Desktop/Projects/Revenact/revenact-backend-twdemo/docs/superpowers/plans/2026-10-18-guided-diagnose-d1-api.md` (backend branch `feat/guided-diagnose-demo`). §1.2 and §1.3 are the stubs' and types' source of truth; read its "Changes during the build" again before Task 5.

## Global Constraints

- **Worktree and branch.** `/Users/tusharaggarwal/Desktop/Projects/Revenact/react-ts-app-twdemo`, branch `feat/guided-diagnose-demo` (cut from main `517bc7af`; its first commit holds this plan). Link `node_modules` once: `ln -s ../react-ts-app-main/node_modules node_modules` (never commit it). `git add <explicit paths>` only; never `git add -A`, never `git stash`, never prettier. Never merge, never open a PR, never touch `react-ts-app/` or `react-ts-app-main/`, never ports 8000 or 5173 (the by-eye run uses 8021 and 5191).
- **Commands** (foreground): `npx vitest run <path> --maxWorkers=2`, `npx tsc -b`, `npm run lint`, `npm run build`. The disk is nearly full: run the named test files per task; the whole suite once, in Task 5.
- **Every commit message is a conventional commit and ends with exactly** `Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>`.
- **Load `revenact-design` first.** Kinso look, tokens only (`src/test/houseRules.ts` `RAW`), four type sizes through `TYPE.*`, weights 400 and 600, no `font-bold`, no shadows, lucide icons with `aria-hidden="true"`, no emoji. The UI ratchet (`src/test/uiRatchet.test.ts`) ends each task with totals equal to `BASELINE`. No card inside a card: the groups and facts are sections inside the agent bubble, not cards. ` · ` between meta items. 44px targets on phones (`INLINE_TARGET` for links, as `Finding` does).
- **Contract shapes are binding**; every new key is optional in the types (`context?`, `related?`, `facts?`), so an older backend shows today's conversation.
- **Copy:** sentence case, word for word as this plan gives it; no em dash in any file this plan creates or changes.
- **Privacy:** show only what the server sends (it already twice-filtered); never build a link the server did not send; open `https://` links in a new tab with "(opens in a new tab)" for screen readers; app paths in the app; anything else is plain text.
- **Motion:** none added (the bubble's existing fade-up covers the new sections).
- **Testing:** unit + integration (jsdom) + an e2e journey in `src/e2e/`; only `fetch` is stubbed, in contract shapes, with fake people. Never mock the store.

## Decisions (frontend)

1. **Where the context line goes.** Under the diagnose question, as `TYPE.meta` (`data-part="context"`), only when `preview.diagnose.context` is a string. Cost: trivial.
2. **Group words.** "Related Jira issues", "Related conversations", "Related emails", "Related notes" (the owner's words; spec Q4). An empty group is not drawn; with all four empty nothing is drawn. Cost: trivial.
3. **Item line.** Icon by kind (Ticket, Hash for Slack, Phone, Mail, StickyNote for note, Users for contribution), the label as a link (`findingHref` rules), then ` · ` and the date ("16 Oct"). Badges: "Named in the message" (neutral) on the named ticket, "No reply yet" (warning) on the unanswered email. Cost: low.
4. **What I found.** A labelled list (`TYPE.label` "What I found"), one line each, only when present:
   - Jira needed: "A Jira issue is needed." then the reason as a muted line when not empty; covered: "Already in Jira: KAN-12" (the key a link when `url` is https).
   - Engineering: "Jesh Sanghvi handles Engineering for Twilio." (`via: "team"`), "Jesh Sanghvi handles Engineering (Engineering head)." (`"head"`); null: "Nobody handles Engineering for Twilio yet."
   - Email: "Dana Smith's email from 2 days ago has no reply yet." ("from today", "from yesterday").
   - Health: the server's `line`; when `renews_soon`, "Renews on 1 Dec 2026." after it.
   Cost: low.
5. **Finding icons.** `FindingSourceKind` gains `note` and `contribution` (the backend may now cite them); `FINDING_ICON` maps them to StickyNote and Users. Cost: trivial.

6. **Two "What I found" headings (owner, 2026-10-18, during the build).** Today's findings are already headed "What I found" (`GUIDED.FINDINGS`). On a ticket-led diagnosis (one with `facts`) the findings are headed "Findings" (`DIAGNOSE.FINDINGS`) and "What I found" is the checked facts; today's diagnoses are unchanged.

## File Structure

| File | Responsibility |
|---|---|
| Modify `src/features/agents/agentTypes.ts` | `DiagnosePreview` optional `context`, `related`, `facts`; `FindingSourceKind` + `note`, `contribution` |
| Create `src/features/agents/diagnoseText.ts` (+ `.test.ts`) | words, `GROUP_ORDER`, `relatedGroups`, `daysAgoText`, `factLines` |
| Create `src/components/work/DiagnoseRelated.tsx` | the four groups |
| Create `src/components/work/DiagnoseFacts.tsx` | What I found |
| Modify `src/components/work/GuidedParts.tsx` | `FINDING_ICON` for note and contribution; export `SourceLink` |
| Modify `src/components/work/GuidedConversation.tsx` | the context line; the two sections in the diagnose result |
| Modify `src/features/agents/testGuided.ts` | `B_TICKET_LED` and its diagnose previews |
| Modify `src/components/work/GuidedConversation.test.tsx` | integration tests |
| Create `src/e2e/guidedDiagnose.test.tsx` | the journey |
| Modify `docs/03-ui-ux-design.md`, `docs/04-app-flow.md`, `.agents/workflows/repo-architecture.md` | docs |

---

### Task 1: Types and words

**Files:**
- Modify: `src/features/agents/agentTypes.ts:340-357`
- Create: `src/features/agents/diagnoseText.ts`, `src/features/agents/diagnoseText.test.ts`

**Interfaces:**
- Produces: types `RelatedKind`, `RelatedItem`, `DiagnoseRelated`, `DiagnoseFacts`; `DIAGNOSE` (words), `GROUP_ORDER`, `relatedGroups(related) -> {key, title, items}[]`, `daysAgoText(iso, now?) -> string`, `shortDate(iso) -> string`, `factLines(facts, record) -> FactLine[]` (`{key: 'jira' | 'engineering' | 'email' | 'health', text: string, muted?: string, link?: {label, url}}`).

- [ ] **Step 1: Write the failing tests**

Create `src/features/agents/diagnoseText.test.ts`:

```ts
import { describe, expect, it } from 'vitest';
import { DIAGNOSE, daysAgoText, factLines, relatedGroups, shortDate } from './diagnoseText';
import type { DiagnoseFacts, DiagnoseRelated } from './agentTypes';

const RELATED: DiagnoseRelated = {
  tickets: [{ kind: 'ticket', id: 4101, label: 'TW-4101: EU verification texts arriving late', url: '/organizations/12', at: '2026-10-16', named: true, unanswered: false }],
  conversations: [],
  emails: [{ kind: 'email', id: 512, label: 'Email: EU verification texts are still late', url: '/organizations/12', at: '2026-10-16', named: false, unanswered: true }],
  notes: [],
};

const FACTS: DiagnoseFacts = {
  jira: { needed: true, covered_by: null, reason: 'No open Jira issue covers this yet.' },
  engineering: { id: 9, name: 'Jesh Sanghvi', via: 'team' },
  unanswered_email: { id: 512, from_name: 'Dana Smith', address: 'dana@example.org', subject: 'EU verification texts are still late', sent_at: '2026-10-16T08:12:00Z' },
  health: { line: "Twilio's health dropped from 7.8 to 6.1.", renewal_date: '2026-12-01', renews_soon: true },
};
const NOW = new Date('2026-10-18T10:00:00Z');

describe('diagnose words (guided diagnose demo D1)', () => {
  it('orders the groups and leaves out the empty ones', () => {
    expect(relatedGroups(RELATED).map((g) => g.title)).toEqual([DIAGNOSE.TICKETS, DIAGNOSE.EMAILS]);
    expect(relatedGroups({ tickets: [], conversations: [], emails: [], notes: [] })).toEqual([]);
  });

  it('says how long ago in words', () => {
    expect(daysAgoText('2026-10-16T08:12:00Z', NOW)).toBe('2 days ago');
    expect(daysAgoText('2026-10-17T20:00:00Z', NOW)).toBe('yesterday');
    expect(daysAgoText('2026-10-18T08:00:00Z', NOW)).toBe('today');
    expect(shortDate('2026-10-16')).toBe('16 Oct');
  });

  it('writes what was found, one line each', () => {
    expect(factLines(FACTS, 'Twilio', NOW).map((l) => [l.key, l.text, l.muted ?? null])).toEqual([
      ['jira', 'A Jira issue is needed.', 'No open Jira issue covers this yet.'],
      ['engineering', 'Jesh Sanghvi handles Engineering for Twilio.', null],
      ['email', "Dana Smith's email from 2 days ago has no reply yet.", null],
      ['health', "Twilio's health dropped from 7.8 to 6.1. Renews on 1 Dec 2026.", null],
    ]);
  });

  it('names the covering issue, the head, nobody, and leaves out what is missing', () => {
    const facts: DiagnoseFacts = {
      jira: { needed: false, covered_by: { key: 'KAN-12', url: 'https://alfred.atlassian.net/browse/KAN-12' }, reason: '' },
      engineering: { id: 9, name: 'Hal Head', via: 'head' },
      unanswered_email: null,
      health: { line: null, renewal_date: null, renews_soon: false },
    };
    expect(factLines(facts, 'Twilio', NOW).map((l) => l.text)).toEqual(['Already in Jira:', 'Hal Head handles Engineering (Engineering head).']);
    expect(factLines(facts, 'Twilio', NOW)[0].link).toEqual({ label: 'KAN-12', url: 'https://alfred.atlassian.net/browse/KAN-12' });
    expect(factLines({ ...facts, engineering: null }, 'Twilio', NOW)[1].text).toBe('Nobody handles Engineering for Twilio yet.');
  });
});
```

- [ ] **Step 2: Run them to see them fail**

Run: `npx vitest run src/features/agents/diagnoseText.test.ts --maxWorkers=2`
Expected: FAIL: cannot find module `./diagnoseText`.

- [ ] **Step 3: Types and the module**

In `src/features/agents/agentTypes.ts`, change `FindingSourceKind` and extend `DiagnosePreview`:

```ts
export type FindingSourceKind = 'ticket' | 'call' | 'email' | 'slack' | 'health' | 'contact' | 'note' | 'contribution';
```

```ts
/** Guided diagnose demo D1 (backend contract 2026-10-18-guided-diagnose-d1-api §1.3): a related item. */
export type RelatedKind = 'ticket' | 'slack' | 'call' | 'email' | 'note' | 'contribution';
export interface RelatedItem {
  kind: RelatedKind;
  id: number;
  label: string;
  url: string | null;
  at: string | null;
  named: boolean;
  unanswered: boolean;
}
export interface DiagnoseRelated {
  tickets: RelatedItem[];
  conversations: RelatedItem[];
  emails: RelatedItem[];
  notes: RelatedItem[];
}
export interface DiagnoseFacts {
  jira: { needed: boolean; covered_by: { key: string; url: string | null } | null; reason: string };
  engineering: { id: number; name: string; via: 'team' | 'head' } | null;
  unanswered_email: { id: number; from_name: string; address: string; subject: string; sent_at: string } | null;
  health: { line: string | null; renewal_date: string | null; renews_soon: boolean };
}
export interface DiagnosePreview {
  record: string;
  reads: string[];
  counts: Record<string, number>;
  summary: string | null;
  summary_hidden: boolean;
  findings: DiagnoseFinding[];
  /** Ticket-led only: the health sentence shown under "Should I diagnose?". */
  context?: string | null;
  /** Ticket-led only, after it ran. */
  related?: DiagnoseRelated | null;
  facts?: DiagnoseFacts | null;
}
```

Create `src/features/agents/diagnoseText.ts`:

```ts
// Guided diagnose demo D1 (backend contract 2026-10-18-guided-diagnose-d1-api):
// the words of a ticket-led diagnosis in the conversation. No em dash.
import type { DiagnoseFacts, DiagnoseRelated, RelatedItem } from './agentTypes';

export const DIAGNOSE = {
  TICKETS: 'Related Jira issues',
  CONVERSATIONS: 'Related conversations',
  EMAILS: 'Related emails',
  NOTES: 'Related notes',
  FOUND: 'What I found',
  NAMED: 'Named in the message',
  NO_REPLY: 'No reply yet',
  JIRA_NEEDED: 'A Jira issue is needed.',
  JIRA_COVERED: 'Already in Jira:',
} as const;

export const GROUP_ORDER = [
  ['tickets', DIAGNOSE.TICKETS],
  ['conversations', DIAGNOSE.CONVERSATIONS],
  ['emails', DIAGNOSE.EMAILS],
  ['notes', DIAGNOSE.NOTES],
] as const;

export function relatedGroups(related: DiagnoseRelated): { key: string; title: string; items: RelatedItem[] }[] {
  return GROUP_ORDER.map(([key, title]) => ({ key, title, items: related[key] ?? [] })).filter((group) => group.items.length > 0);
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "16 Oct" from an ISO date or datetime (the date part, never shifted by time zone). */
export function shortDate(iso: string): string {
  const [, month, day] = iso.slice(0, 10).split('-').map(Number);
  return `${day} ${MONTHS[month - 1]}`;
}

function longDate(iso: string): string {
  return `${shortDate(iso)} ${iso.slice(0, 4)}`;
}

/** "today", "yesterday" or "N days ago", by calendar day in UTC. */
export function daysAgoText(iso: string, now: Date = new Date()): string {
  const day = (d: Date) => Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate());
  const days = Math.round((day(now) - day(new Date(iso))) / 86_400_000);
  if (days <= 0) return 'today';
  if (days === 1) return 'yesterday';
  return `${days} days ago`;
}

export interface FactLine {
  key: 'jira' | 'engineering' | 'email' | 'health';
  text: string;
  muted?: string;
  link?: { label: string; url: string | null };
}

export function factLines(facts: DiagnoseFacts, record: string, now: Date = new Date()): FactLine[] {
  const out: FactLine[] = [];
  if (facts.jira.needed) out.push({ key: 'jira', text: DIAGNOSE.JIRA_NEEDED, ...(facts.jira.reason ? { muted: facts.jira.reason } : {}) });
  else if (facts.jira.covered_by) out.push({ key: 'jira', text: DIAGNOSE.JIRA_COVERED, link: { label: facts.jira.covered_by.key, url: facts.jira.covered_by.url } });
  const engineer = facts.engineering;
  out.push({
    key: 'engineering',
    text: engineer === null ? `Nobody handles Engineering for ${record} yet.` : engineer.via === 'head' ? `${engineer.name} handles Engineering (Engineering head).` : `${engineer.name} handles Engineering for ${record}.`,
  });
  const email = facts.unanswered_email;
  if (email) {
    const when = daysAgoText(email.sent_at, now);
    out.push({ key: 'email', text: `${email.from_name}'s email from ${when} has no reply yet.` });
  }
  const health = facts.health;
  const renews = health.renews_soon && health.renewal_date ? `Renews on ${longDate(health.renewal_date)}.` : '';
  const said = [health.line ?? '', renews].filter(Boolean).join(' ');
  if (said) out.push({ key: 'health', text: said });
  return out;
}
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `npx vitest run src/features/agents/diagnoseText.test.ts --maxWorkers=2 && npx tsc -b`
Expected: PASS, tsc clean.

- [ ] **Step 5: Commit**

```bash
git add src/features/agents/agentTypes.ts src/features/agents/diagnoseText.ts src/features/agents/diagnoseText.test.ts
git commit -m "feat(work): the words of a ticket-led diagnosis: related groups and what was found

Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: The fixtures and the context line under the question

**Files:**
- Modify: `src/features/agents/testGuided.ts`, `src/components/work/GuidedConversation.tsx` (`Line`, the `ask` branch)
- Test: `src/components/work/GuidedConversation.test.tsx`

**Interfaces:**
- Produces (test fixtures): `TWILIO`, `TICKET_LED_BEFORE`, `TICKET_LED_AFTER` (`DiagnosePreview`), `B_TICKET_LED` (bundle id 820, step 821), registered in `stubGuided`'s `RESULTS` so a run answers `TICKET_LED_AFTER`.

- [ ] **Step 1: Fixtures**

Append to `src/features/agents/testGuided.ts` (fake data; contract §1.3 shapes):

```ts
export const TWILIO = { type: 'customer' as const, id: 12, name: 'Twilio' };

export const TICKET_LED_BEFORE: DiagnosePreview = {
  record: 'Twilio',
  reads: ['health', 'tickets', 'calls', 'emails', 'slack', 'contacts', 'notes', 'knowledge'],
  counts: {},
  summary: null,
  summary_hidden: false,
  findings: [],
  context: "Twilio's health dropped from 7.8 to 6.1.",
  related: null,
  facts: null,
};

export const TICKET_LED_AFTER: DiagnosePreview = {
  ...TICKET_LED_BEFORE,
  counts: { pool: 41, evidence: 18, searches: 2, knowledge: 1 },
  summary: "Twilio's EU verification texts are late and sign-ups time out; renewal is at risk.",
  findings: [{ text: 'TW-4101 is critical and 2 days old.', source: { kind: 'ticket', label: 'TW-4101: EU verification texts arriving late', url: '/organizations/12' } }],
  related: {
    tickets: [
      { kind: 'ticket', id: 4101, label: 'TW-4101: EU verification texts arriving late', url: '/organizations/12', at: '2026-10-16', named: true, unanswered: false },
      { kind: 'ticket', id: 4099, label: 'TW-4099: Verification sign-ups timing out in Germany and France', url: 'https://twilio-help.example.com/tickets/4099', at: '2026-10-14', named: false, unanswered: false },
    ],
    conversations: [
      { kind: 'slack', id: 31, label: 'Slack: EU delivery delays', url: 'https://alfred.slack.com/archives/C0TW/p1760000000000100', at: '2026-10-09', named: false, unanswered: false },
      { kind: 'call', id: 7, label: 'Call: Twilio - Quarterly delivery review', url: '/organizations/12', at: '2026-10-12', named: false, unanswered: false },
    ],
    emails: [{ kind: 'email', id: 512, label: 'Email: EU verification texts are still late', url: '/organizations/12', at: '2026-10-16', named: false, unanswered: true }],
    notes: [],
  },
  facts: {
    jira: { needed: true, covered_by: null, reason: 'No open Jira issue covers this yet.' },
    engineering: { id: 9, name: 'Jesh Sanghvi', via: 'team' },
    unanswered_email: { id: 512, from_name: 'Dana Smith', address: 'dana@example.org', subject: 'EU verification texts are still late', sent_at: '2026-10-16T08:12:00Z' },
    health: { line: "Twilio's health dropped from 7.8 to 6.1.", renewal_date: null, renews_soon: false },
  },
};

const TICKET_LED_STEP = step({ id: 821, position: 1, kind: 'record.diagnose', label: KIND_LABEL['record.diagnose'], title: 'Diagnose what is going on with Twilio', question: 'Should I diagnose?', preview: { diagnose: TICKET_LED_BEFORE } });

/** A ticket-led diagnosis waiting on its question. */
export const B_TICKET_LED: Bundle = bundle({
  id: 820,
  title: 'Twilio: EU verification texts arriving late (TW-4101)',
  record: TWILIO,
  source: { ...SLACK_MESSAGE_SOURCE, excerpt: "@Faiz Twilio is unhappy with us. Their EU verification texts are arriving 40+ seconds late and sign-ups are timing out (TW-4101). Can you please diagnose? It's urgent." },
  routed_to: 'person',
  guided: true,
  priority: 'high',
  next_step: 821,
  can_stop: true,
  steps: [TICKET_LED_STEP],
});
```

In the same file's `RESULTS`, make the diagnose answer depend on the step: replace the `'record.diagnose'` entry with

```ts
  'record.diagnose': (s) => ({ preview: { diagnose: s.id === 821 ? TICKET_LED_AFTER : DIAGNOSE_AFTER } }),
```

and let `stubGuided` serve it: `stubBundles({ bundles: [B_GUIDED, B_TICKET_LED], ...stub })` (if `stub.bundles` is given it still wins, as today).

- [ ] **Step 2: Write the failing test**

Add to `src/components/work/GuidedConversation.test.tsx` (inside `describe('Guided conversation ...')`; add `B_TICKET_LED` to the `testGuided` import):

```tsx
  it('asks the bare question with the health drop under it (ticket-led)', async () => {
    stubGuided();
    renderWork(`/work?queue=mine&bundle=${B_TICKET_LED.id}`);
    const panel = await screen.findByRole('dialog', { name: B_TICKET_LED.title });
    const question = within(thread(panel)).getByText('Should I diagnose?').closest('[data-part="question"]') as HTMLElement;
    expect(within(question).getByText("Twilio's health dropped from 7.8 to 6.1.")).toHaveAttribute('data-part', 'context');
  });

  it('keeps today\'s question and no context line', async () => {
    stubGuided();
    const panel = await open();
    expect(within(thread(panel)).queryByText((_, el) => el?.getAttribute('data-part') === 'context')).toBeNull();
  });
```

- [ ] **Step 3: Run it to see it fail**

Run: `npx vitest run src/components/work/GuidedConversation.test.tsx --maxWorkers=2`
Expected: FAIL: no element with `data-part="context"`.

- [ ] **Step 4: Implement**

In `GuidedConversation.tsx` `Line`, in the `ask` branch, after the question paragraph:

```tsx
        {step.kind === 'record.diagnose' && typeof step.preview.diagnose?.context === 'string' ? (
          <p data-part="context" className={TYPE.meta}>
            {step.preview.diagnose.context}
          </p>
        ) : null}
```

- [ ] **Step 5: Run the tests to see them pass**

Run: `npx vitest run src/components/work/GuidedConversation.test.tsx src/components/work/SalesReport.test.tsx --maxWorkers=2 && npx tsc -b`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/features/agents/testGuided.ts src/components/work/GuidedConversation.tsx src/components/work/GuidedConversation.test.tsx
git commit -m "feat(work): a ticket-led diagnosis asks Should I diagnose? with the health drop under it

Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: The related groups

**Files:**
- Create: `src/components/work/DiagnoseRelated.tsx`
- Modify: `src/components/work/GuidedParts.tsx` (icons; export `SourceLink`), `src/components/work/GuidedConversation.tsx` (`Result`, diagnose branch)
- Test: `src/components/work/GuidedConversation.test.tsx`

**Interfaces:**
- Consumes: `relatedGroups`, `shortDate`, `DIAGNOSE` (Task 1); `findingHref` (`guidedText.ts`).
- Produces: `<DiagnoseRelated related={DiagnoseRelated} />`; `SourceLink({ url, label })` exported from `GuidedParts`.

- [ ] **Step 1: Write the failing test**

```tsx
  it('shows the related items in four groups with their links, the named ticket and the waiting email marked', async () => {
    stubGuided();
    renderWork(`/work?queue=mine&bundle=${B_TICKET_LED.id}`);
    const panel = await screen.findByRole('dialog', { name: B_TICKET_LED.title });
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.YES }));
    const tickets = await within(panel).findByRole('list', { name: 'Related Jira issues' });
    const rows = within(tickets).getAllByRole('listitem');
    expect(rows[0]).toHaveTextContent('TW-4101: EU verification texts arriving late');
    expect(within(rows[0]).getByText('Named in the message')).toBeInTheDocument();
    expect(within(rows[0]).getByRole('link', { name: /TW-4101/ })).toHaveAttribute('href', '/organizations/12');
    const external = within(rows[1]).getByRole('link', { name: /TW-4099/ });
    expect(external).toHaveAttribute('target', '_blank');
    expect(external).toHaveAttribute('rel', 'noopener noreferrer');
    const conversations = within(panel).getByRole('list', { name: 'Related conversations' });
    expect(within(conversations).getAllByRole('listitem').map((li) => li.textContent)).toEqual([expect.stringContaining('Slack: EU delivery delays'), expect.stringContaining('Call: Twilio - Quarterly delivery review')]);
    const emails = within(panel).getByRole('list', { name: 'Related emails' });
    expect(within(emails).getByText('No reply yet')).toBeInTheDocument();
    expect(within(panel).queryByRole('list', { name: 'Related notes' })).toBeNull();
  });

  it('draws no groups for today\'s diagnosis', async () => {
    stubGuided();
    const panel = await open();
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.YES }));
    await within(panel).findByText(GUIDED.FINDINGS);
    expect(within(panel).queryByRole('list', { name: 'Related Jira issues' })).toBeNull();
  });
```

- [ ] **Step 2: Run it to see it fail**

Run: `npx vitest run src/components/work/GuidedConversation.test.tsx --maxWorkers=2`
Expected: FAIL: no list named "Related Jira issues".

- [ ] **Step 3: Implement**

In `GuidedParts.tsx`: import `StickyNote` and `Users` from lucide-react, add `note: StickyNote, contribution: Users` to `FINDING_ICON`, export `FINDING_ICON`, and pull the link out of `Finding` into an exported component used by both:

```tsx
/** Where a source opens: a tool's https page in a new tab, an app path in the app, else its label. */
export function SourceLink({ url, label }: { url: string | null; label: string }) {
  const target = findingHref({ text: '', source: { kind: 'ticket', label, url } });
  if (target === null) return <span>{label}</span>;
  if (target.external)
    return (
      <a href={target.href} target="_blank" rel="noopener noreferrer" className={SOURCE_LINK}>
        {label}
        <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
        <span className="sr-only">{OUTSIDE.OPENS_NEW_TAB}</span>
      </a>
    );
  return (
    <Link to={target.href} className={SOURCE_LINK}>
      {label}
    </Link>
  );
}
```

and in `Finding` replace the `target === null ? ... : ...` block with `<SourceLink url={finding.source.url} label={finding.source.label} />`.

Create `src/components/work/DiagnoseRelated.tsx`:

```tsx
import { useId } from 'react';
import { Hash, Mail, Phone, StickyNote, Ticket, Users, type LucideIcon } from 'lucide-react';
import type { DiagnoseRelated as Related, RelatedKind } from '../../features/agents/agentTypes';
import { DIAGNOSE, relatedGroups, shortDate } from '../../features/agents/diagnoseText';
import { Badge, TYPE } from '../ui';
import { SourceLink } from './GuidedParts';

const ICON: Record<RelatedKind, LucideIcon> = { ticket: Ticket, slack: Hash, call: Phone, email: Mail, note: StickyNote, contribution: Users };

/** The diagnosis's related items (guided diagnose demo D1, decision 2 and 3):
 *  four groups, each a labelled list, inside the agent's bubble. */
export function DiagnoseRelated({ related }: { related: Related }) {
  const base = useId();
  const groups = relatedGroups(related);
  if (groups.length === 0) return null;
  return (
    <div data-part="related" className="flex flex-col gap-3">
      {groups.map((group) => {
        const id = `${base}-${group.key}`;
        return (
          <section key={group.key} className="flex flex-col gap-1">
            <p id={id} className={TYPE.label}>
              {group.title}
            </p>
            <ul aria-labelledby={id} className="flex flex-col gap-1">
              {group.items.map((item) => {
                const Icon = ICON[item.kind];
                return (
                  <li key={`${item.kind}-${item.id}`} className="flex min-w-0 items-start gap-2">
                    <Icon className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" aria-hidden="true" />
                    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                      <span className={`${TYPE.meta} min-w-0 break-words`}>
                        <SourceLink url={item.url} label={item.label} />
                        {item.at ? ` · ${shortDate(item.at)}` : ''}
                      </span>
                      {item.named ? <Badge>{DIAGNOSE.NAMED}</Badge> : null}
                      {item.unanswered ? <Badge tone="warning">{DIAGNOSE.NO_REPLY}</Badge> : null}
                    </div>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
```

In `GuidedConversation.tsx` `Result`'s diagnose branch, after the findings block:

```tsx
        {d.related ? <DiagnoseRelated related={d.related} /> : null}
```

(import `DiagnoseRelated` from `./DiagnoseRelated`).

- [ ] **Step 4: Run the tests to see them pass**

Run: `npx vitest run src/components/work/GuidedConversation.test.tsx src/components/work/StepLinks.test.tsx --maxWorkers=2 && npx tsc -b && npx vitest run src/test/uiRatchet.test.ts --maxWorkers=2`
Expected: PASS; ratchet equal to `BASELINE`.

- [ ] **Step 5: Commit**

```bash
git add src/components/work/DiagnoseRelated.tsx src/components/work/GuidedParts.tsx src/components/work/GuidedConversation.tsx src/components/work/GuidedConversation.test.tsx
git commit -m "feat(work): the diagnosis shows related Jira issues, conversations, emails and notes with links

Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 4: What I found

**Files:**
- Create: `src/components/work/DiagnoseFacts.tsx`
- Modify: `src/components/work/GuidedConversation.tsx` (`Result`)
- Test: `src/components/work/GuidedConversation.test.tsx`

**Interfaces:**
- Consumes: `factLines`, `DIAGNOSE` (Task 1), `SourceLink` (Task 3).
- Produces: `<DiagnoseFacts facts={DiagnoseFacts} record={string} />`.

- [ ] **Step 1: Write the failing test**

```tsx
  it('says what it found: Jira, Engineering, the waiting email, health', async () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-10-18T10:00:00Z'));
    stubGuided();
    renderWork(`/work?queue=mine&bundle=${B_TICKET_LED.id}`);
    const panel = await screen.findByRole('dialog', { name: B_TICKET_LED.title });
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.YES }));
    const found = await within(panel).findByRole('list', { name: 'What I found' });
    expect(within(found).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
      'A Jira issue is needed.No open Jira issue covers this yet.',
      'Jesh Sanghvi handles Engineering for Twilio.',
      "Dana Smith's email from 2 days ago has no reply yet.",
      "Twilio's health dropped from 7.8 to 6.1.",
    ]);
    vi.useRealTimers();
  });
```

- [ ] **Step 2: Run it to see it fail**

Run: `npx vitest run src/components/work/GuidedConversation.test.tsx --maxWorkers=2`
Expected: FAIL: no list named "What I found".

- [ ] **Step 3: Implement**

Create `src/components/work/DiagnoseFacts.tsx`:

```tsx
import { useId } from 'react';
import type { DiagnoseFacts as Facts } from '../../features/agents/agentTypes';
import { DIAGNOSE, factLines } from '../../features/agents/diagnoseText';
import { TYPE } from '../ui';
import { SourceLink } from './GuidedParts';

/** What the diagnosis found (guided diagnose demo D1, decision 4): the
 *  server's checked facts, one line each, in its words. */
export function DiagnoseFacts({ facts, record }: { facts: Facts; record: string }) {
  const id = useId();
  const lines = factLines(facts, record);
  if (lines.length === 0) return null;
  return (
    <section data-part="facts" className="flex flex-col gap-1">
      <p id={id} className={TYPE.label}>
        {DIAGNOSE.FOUND}
      </p>
      <ul aria-labelledby={id} className="flex list-disc flex-col gap-1 pl-5">
        {lines.map((line) => (
          <li key={line.key} data-fact={line.key} className="break-words">
            {line.text}
            {line.link ? (
              <>
                {' '}
                <SourceLink url={line.link.url} label={line.link.label} />
              </>
            ) : null}
            {line.muted ? <span className={`block ${TYPE.meta}`}>{line.muted}</span> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
```

In `Result`'s diagnose branch, after `DiagnoseRelated`:

```tsx
        {d.facts ? <DiagnoseFacts facts={d.facts} record={bundle.record?.name ?? d.record} /> : null}
```

- [ ] **Step 4: Run the tests to see them pass**

Run: `npx vitest run src/components/work/GuidedConversation.test.tsx --maxWorkers=2 && npx tsc -b && npx vitest run src/test/uiRatchet.test.ts --maxWorkers=2`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/components/work/DiagnoseFacts.tsx src/components/work/GuidedConversation.tsx src/components/work/GuidedConversation.test.tsx
git commit -m "feat(work): the diagnosis says what it found: Jira, Engineering, the waiting email, health

Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
```

---

### Task 5: The journey, docs, the full check, and by eye on a database copy

**Files:**
- Create: `src/e2e/guidedDiagnose.test.tsx`
- Modify: `docs/03-ui-ux-design.md`, `docs/04-app-flow.md`, `.agents/workflows/repo-architecture.md`

- [ ] **Step 1: The journey**

Create `src/e2e/guidedDiagnose.test.tsx`:

```tsx
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GUIDED } from '../features/agents/guidedText';
import { B_TICKET_LED, stubGuided } from '../features/agents/testGuided';
import { renderWork } from '../pages/work/testPages';
import { resetViewport, setViewport } from '../test/viewport';

// End-to-end tier (jsdom): the real router, pages and store; only fetch is
// stubbed, in the guided diagnose D1 contract's shapes. Fake people; nothing
// is sent. No em dash.

afterEach(() => {
  vi.unstubAllGlobals();
  resetViewport();
  document.body.style.overflow = '';
});

describe('Guided diagnose demo D1, end to end', () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('on a phone: the ticket-led request is asked, diagnosed and explained', { timeout: 60000 }, async () => {
    setViewport(390);
    stubGuided();
    renderWork(`/work?queue=mine&bundle=${B_TICKET_LED.id}`);
    const panel = await screen.findByRole('dialog', { name: 'Twilio: EU verification texts arriving late (TW-4101)' });
    expect(within(panel).getByText('Should I diagnose?')).toBeInTheDocument();
    expect(within(panel).getByText("Twilio's health dropped from 7.8 to 6.1.")).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole('button', { name: GUIDED.YES }));
    expect(await within(panel).findByText(GUIDED.FINDINGS)).toBeInTheDocument();
    for (const name of ['Related Jira issues', 'Related conversations', 'Related emails', 'What I found']) {
      expect(within(panel).getByRole('list', { name })).toBeInTheDocument();
    }
    expect(within(panel).getByText('Named in the message')).toBeInTheDocument();
    expect(within(panel).getByText('No reply yet')).toBeInTheDocument();
  });
});
```

(If `src/test/viewport.ts` names its setter differently, use the one `GuidedConversation.test.tsx` uses for phone width.)

Run: `npx vitest run src/e2e/guidedDiagnose.test.tsx --maxWorkers=2`
Expected: PASS.

- [ ] **Step 2: The docs**

- `docs/03-ui-ux-design.md`: the ticket-led diagnosis in the guided conversation (decisions 1 to 5).
- `docs/04-app-flow.md`: a Slack request naming a ticket becomes a to-do and a guided item titled from the ticket; the diagnosis searches what the person may read and explains what it found.
- `.agents/workflows/repo-architecture.md`: `features/agents/diagnoseText.ts`, `components/work/DiagnoseRelated.tsx`, `components/work/DiagnoseFacts.tsx`.

- [ ] **Step 3: The full check**

```bash
npx vitest run --maxWorkers=2
npx tsc -b
npm run lint
npm run build
npx vitest run src/test/uiRatchet.test.ts --maxWorkers=2
grep -rn "—" src/features/agents/diagnoseText.ts src/components/work/DiagnoseRelated.tsx src/components/work/DiagnoseFacts.tsx src/e2e/guidedDiagnose.test.tsx || echo "no em dash"
```

Expected: every test passes (write the count into the hand-off), tsc and lint clean, build OK, ratchet equal to `BASELINE`, "no em dash".

- [ ] **Step 4: By eye, on a database copy (`revenact_twdemo`, ports 8021 and 5191)**

Nothing real is sent; the model is patched in the shell, never called.

1. **Copy the dev database, read only:** `createdb revenact_twdemo && pg_dump --no-owner alfred | psql -q revenact_twdemo` (`pg_dump` only reads `revenact`). Check free disk first (`df -h /`); stop if under 3 GB. Migrate the copy only, from the backend worktree `revenact-backend-twdemo` at its D1 head: `DATABASE_URL=postgres:///revenact_twdemo venv/bin/python manage.py migrate`.
2. **Make it safe**, in `manage.py shell` against the copy: blank every `MailboxConnection` credential, replace every `Connector` credential with a fake, delete every `JiraLink` and `SlackLink`; run the backend with `HTTPS_PROXY=http://127.0.0.1:9` and no usable AI provider.
3. **Seed in the copy** (the Alfee test workspace, org 4, unless the copy holds an "Alfred" org): pick a customer (Twilio if present, else Globex (QA)) owned by `faiz@alfee.io`; create its TW-4101 ticket ("EU verification texts arriving late"), two related tickets, one unrelated; an earlier `SlackConversation`; an email from its champion in Faiz's mailbox, 2 days old, with no reply. Make Faiz's `SlackSuggestion` with the demo message and call `services.agents.slack_bundles.propose(row, faiz)` with `slack_bundles.get_completion` patched to `{"title": "x", "reason": "x", "urgent": true, "rescue": {"use": true}}`. Then run the diagnose step from the shell with `services.agents.diagnose_search.get_completion` patched to `"done"`, `services.agents.diagnose_search.rank_by_similarity` patched to the test fixture's `by_words`, and `services.agents.diagnosis.get_completion` patched to a fixed answer citing the seeded rows (`related` naming the two related tickets, the Slack thread and the email): `services.agents.bundle_run.run_guided_step(faiz, bundle.pk, step.pk, {})`. Make a second bundle the same way and leave it unrun (the question).
4. **Servers:** backend on :8021 (`revenact-backend-twdemo`, `DATABASE_URL=postgres:///revenact_twdemo`, `HTTPS_PROXY` as above), Vite on :5191 (`VITE_API_URL=http://localhost:8021`).
5. **Check with Playwright** (`playwright-cli` skill), as Faiz, 390x844 and 1440x900, light and dark:
   - the unrun bundle: title "<record>: EU verification texts arriving late (TW-4101)", "Priority", the question exactly "Should I diagnose?", the context line under it, Yes and Not now;
   - the run bundle: the summary and findings, "Related Jira issues" (TW-4101 first with "Named in the message"), "Related conversations", "Related emails" ("No reply yet"), "What I found" (four lines); each https link opens a new tab, each app path stays in the app;
   - a #163 bundle (any old guided bundle in the copy, or one made with the trio): unchanged, no groups;
   - phone width: groups and badges wrap, links are 44px tall, no horizontal scroll.
6. Write findings to the scratchpad (`twdemo-d1-byeye/findings.md`) with screenshots; fix should-fix items test first; stop both servers; leave `revenact_twdemo` for the owner to drop.

- [ ] **Step 5: Commit and push**

```bash
git add src/e2e/guidedDiagnose.test.tsx docs/03-ui-ux-design.md docs/04-app-flow.md .agents/workflows/repo-architecture.md
git commit -m "test(e2e): the ticket-led diagnosis journey; docs

Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>"
git push origin feat/guided-diagnose-demo
```

Hand-off (to the controller, not a PR): the head, the vitest count, the by-eye findings, and anything the backend's "Changes during the build" changed.

## Self-review notes

- Contract coverage: §1.2 (Task 2), §1.3 `context` (Task 2), `related` (Task 3), `facts` (Task 4); new finding kinds (Task 3); #163 unchanged (Tasks 2, 3 tests); #165: `SalesReport.test.tsx` runs in Task 2 and the full suite in Task 5.
- Names: `DIAGNOSE`, `relatedGroups`, `shortDate`, `daysAgoText`, `factLines`, `FactLine`, `DiagnoseRelated`, `DiagnoseFacts`, `SourceLink`, `B_TICKET_LED`, `TICKET_LED_BEFORE`, `TICKET_LED_AFTER`.
