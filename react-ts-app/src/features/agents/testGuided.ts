// Test-only: a guided bundle (guided agent, 2026-10-18; backend
// docs/API_CONTRACTS.md "Guided agent: diagnose, write, send") and the step
// run and stop routes in front of stubBundles. Fake people and records
// only; nothing is sent anywhere. No em dash.
import { vi } from 'vitest';
import { KIND_LABEL } from './agentsText';
import type { ComposePreview, DiagnosePreview, OnePager, OnePagerPreview, PortfolioBrief, PortfolioDeckPreview, SalesReport, SalesReportDeal, SalesReportPreview, SendPreview } from './agentTypes';
import type { Bundle, BundleStep, MeetingSource, StepFields } from './bundleTypes';
import { SLACK_MESSAGE_SOURCE, bundle, step } from './testBundleFixtures';
import { stubBundles, type BundlesStub } from './testBundles';

export const NIMBUS = { type: 'customer' as const, id: 81, name: 'Nimbus' };

export const DIAGNOSE_BEFORE: DiagnosePreview = {
  record: 'Nimbus',
  reads: ['health', 'tickets', 'calls', 'emails', 'slack', 'contacts'],
  counts: { tickets: 3, calls: 1, emails: 4 },
  summary: null,
  summary_hidden: false,
  findings: [],
};

export const DIAGNOSE_AFTER: DiagnosePreview = {
  ...DIAGNOSE_BEFORE,
  counts: { tickets: 3, calls: 1, emails: 4, slack: 1 },
  summary: "Nimbus's EU latency has been open for nine days and their champion has gone quiet.",
  findings: [
    { text: 'Three latency tickets are open, the oldest 9 days.', source: { kind: 'ticket', label: 'NB-4088: API latency regression', url: 'https://nimbus-help.example.com/tickets/4088' } },
    { text: 'Health fell from 7.8 to 6.1 in two weeks.', source: { kind: 'health', label: 'Nimbus health', url: '/organizations/81' } },
    { text: 'The last call raised renewal concerns.', source: { kind: 'call', label: 'Call on 12 Oct', url: 'javascript:alert(1)' } },
    { text: 'Dana has not replied for 14 days.', source: { kind: 'contact', label: 'Dana Smith', url: null } },
  ],
};

export const COMPOSE_BEFORE: ComposePreview = { record: 'Nimbus', to: { name: 'Dana Smith', address: 'dana@nimbus.example' }, from: 'alice@acme.example', subject: null, body: null, draft_id: null, private: false, owner: null };
export const COMPOSE_AFTER: ComposePreview = {
  ...COMPOSE_BEFORE,
  subject: 'Our plan for your latency issues',
  body: 'Hi Dana,\n\nWe know the EU latency has hurt.\n\nAlice',
  draft_id: 41,
  owner: 'Alice',
};
export const COMPOSE_OTHERS: ComposePreview = { ...COMPOSE_AFTER, to: { name: 'Dana Smith', address: null }, from: null, subject: null, body: null, draft_id: null, private: true };

export const SEND_BEFORE: SendPreview = { to: null, from: null, subject: null, excerpt: null, draft_id: null, sent: false, shared: false, private: false };
export const SEND_READY: SendPreview = { to: { name: 'Dana Smith', address: 'dana@nimbus.example' }, from: 'alice@acme.example', subject: COMPOSE_AFTER.subject, excerpt: 'Hi Dana,', draft_id: 41, sent: false, shared: false, private: false };
export const SEND_AFTER: SendPreview = { ...SEND_READY, sent: true, shared: true };

const DIAGNOSE = step({ id: 801, position: 1, kind: 'record.diagnose', label: KIND_LABEL['record.diagnose'], title: 'Diagnose Nimbus', question: "Nimbus's health dropped from 7.8 to 6.1. Should I diagnose?", preview: { diagnose: DIAGNOSE_BEFORE } });
const COMPOSE = step({ id: 802, position: 2, kind: 'mail.compose', label: KIND_LABEL['mail.compose'], title: 'Write an email to Dana Smith', question: 'Should I write an email to save Nimbus?', preview: { compose: COMPOSE_BEFORE } });
const SEND = step({ id: 803, position: 3, kind: 'mail.send_draft', label: KIND_LABEL['mail.send_draft'], title: 'Send the email', question: 'Should I send it to Dana Smith?', irreversible: true, outside: true, preview: { send: SEND_BEFORE } });

/** Waiting on its first question. */
export const B_GUIDED: Bundle = bundle({
  id: 800,
  title: 'Nimbus is unhappy',
  record: NIMBUS,
  source: { ...SLACK_MESSAGE_SOURCE, excerpt: 'Can you look at Nimbus? They sound unhappy.' },
  routed_to: 'person',
  guided: true,
  priority: 'high',
  next_step: 801,
  can_stop: true,
  steps: [DIAGNOSE, COMPOSE, SEND],
});

const applied = (s: BundleStep, over: Partial<BundleStep>): BundleStep => ({ ...s, status: 'applied', ...over });

/** Slack message choices (2026-10-19): "What should I do?" before the task
 *  track (a to-do) and the diagnose track (the trio); diagnosing leads. */
export const B_CHOICE: Bundle = bundle({
  id: 850,
  title: 'Nimbus wants a call',
  record: NIMBUS,
  source: { ...SLACK_MESSAGE_SOURCE, sender: 'Tushar', excerpt: 'Can you look into Nimbus?', text: 'Can you look into Nimbus? They want a call.' },
  routed_to: 'person',
  guided: true,
  next_step: 851,
  can_stop: true,
  steps: [
    step({
      id: 851,
      position: 1,
      kind: 'message.choose',
      label: KIND_LABEL['message.choose'],
      title: 'What should I do?',
      question: 'What should I do?',
      editable: ['choice'],
      preview: { choose: { options: [{ key: 'task', label: 'Add the to-do' }, { key: 'diagnose', label: 'Diagnose first' }], primary: 'diagnose', chosen: null } },
    }),
    step({ id: 852, position: 2, kind: 'task.create', label: KIND_LABEL['task.create'], title: 'Call Nimbus', question: 'Next: Call Nimbus. Should I go ahead?', preview: { task: { title: 'Call Nimbus' } } }),
    { ...DIAGNOSE, id: 853, position: 3, question: 'Should I diagnose?' },
    { ...COMPOSE, id: 854, position: 4 },
    { ...SEND, id: 855, position: 5 },
  ],
});
const DIAGNOSE_TRACK: readonly string[] = ['record.diagnose', 'mail.compose', 'mail.send_draft'];

/** Diagnosed and written: asking whether to send. */
export const B_GUIDED_SEND: Bundle = {
  ...B_GUIDED,
  next_step: 803,
  run_by: { id: 1, name: 'Alice' },
  steps: [
    applied(DIAGNOSE, { preview: { diagnose: DIAGNOSE_AFTER } }),
    applied(COMPOSE, { preview: { compose: COMPOSE_AFTER }, outputs: { draft_id: 41 } }),
    { ...SEND, preview: { send: SEND_READY }, editable: ['to', 'subject', 'body'], fields: { to: 'dana@nimbus.example', subject: COMPOSE_AFTER.subject as string, body: COMPOSE_AFTER.body as string } },
  ],
};

/** The same bundle as someone other than the draft's owner reads it. */
export const B_GUIDED_OTHERS: Bundle = {
  ...B_GUIDED_SEND,
  can_stop: false,
  steps: [
    applied(DIAGNOSE, { preview: { diagnose: { ...DIAGNOSE_AFTER, summary: '', summary_hidden: true, findings: DIAGNOSE_AFTER.findings.slice(0, 1) } } }),
    applied(COMPOSE, { preview: { compose: COMPOSE_OTHERS } }),
    { ...SEND, can_run: false, disabled_reason: 'Only Alice can send this email: it is in their mailbox.', preview: { send: { ...SEND_READY, to: { name: 'Dana Smith', address: null }, from: null, subject: null, excerpt: null, draft_id: null, private: true } } },
  ],
};

// Sales review report (2026-10-18): a "Sales review" on Tue 20 Oct 2026,
// 10:00 to 10:30 in the reader's own time zone, for its organiser Alice.
export const MEETING: MeetingSource = {
  kind: 'meeting',
  label: 'Meeting',
  title: 'Sales review',
  starts_at: new Date(2026, 9, 20, 10, 0).toISOString(),
  ends_at: new Date(2026, 9, 20, 10, 30).toISOString(),
  meeting_id: 77,
  private: true,
};

const deal = (id: number, name: string, record: SalesReportDeal['record'], amount: string, over: Partial<SalesReportDeal> = {}): SalesReportDeal => ({ id, name, record, amount, ...over });
const TWILIO = { type: 'customer' as const, id: 4, name: 'Twilio' };
const STRIPE_EMEA = { type: 'account' as const, id: 2, name: 'Stripe EMEA' };

export const SALES_BEFORE: SalesReportPreview = {
  meeting: { title: 'Sales review', starts_at: MEETING.starts_at },
  period: { from: '2026-09-18', to: '2026-10-18' },
  counts: { won: 7, lost: 0, closing: 1, open: 6 },
  report: null,
  download_url: null,
};

export const SALES_REPORT: SalesReport = {
  period: { from: '2026-09-18', to: '2026-10-18' },
  currency: 'USD',
  generated_at: '2026-10-18T14:31:02+00:00',
  won: [
    deal(9, 'Platform renewal, two years', TWILIO, '4200.00', { closed_on: '2026-10-15' }),
    deal(10, 'Seat expansion', TWILIO, '1800.00', { closed_on: '2026-10-11' }),
    deal(11, 'Support add-on', STRIPE_EMEA, '1200.00', { closed_on: '2026-10-02' }),
    deal(12, 'Analytics pack', TWILIO, '900.00', { closed_on: '2026-09-30' }),
    deal(14, 'Training', STRIPE_EMEA, '600.00', { closed_on: '2026-09-25' }),
    deal(16, 'Sandbox', TWILIO, '450.00', { closed_on: '2026-09-21' }),
  ],
  lost: [],
  closing: [deal(15, 'Enterprise upgrade', STRIPE_EMEA, '5200.00', { stage: 'negotiation', stage_label: 'Negotiation', closes_on: '2026-10-23' })],
  stages: [
    { stage: 'qualification', label: 'Qualification', count: 2, amount: '3000.00', moved_in: 0, moved_out: null },
    { stage: 'negotiation', label: 'Negotiation', count: 1, amount: '5200.00', moved_in: 1, moved_out: null },
  ],
  totals: { won_count: 7, won_amount: '9550.00', lost_count: 0, lost_amount: '0.00', closing_count: 1, closing_amount: '5200.00', open_count: 6, open_amount: '20500.00', win_rate: 100 },
  stage_history: false,
  summary: 'Seven deals were won this month and none were lost.',
};

export const SALES_DOWNLOAD = '/api/v1/agents/bundles/900/steps/901/report/';
export const SALES_HTML = '<!doctype html><title>Sales report</title><p>Report</p>';
const DECK_BYTES = 'PK\u0003\u0004 fake deck';
const PPTX_TYPE = 'application/vnd.openxmlformats-officedocument.presentationml.presentation';

const REPORT = step({
  id: 901,
  position: 1,
  kind: 'report.sales',
  label: KIND_LABEL['report.sales'],
  title: 'Prepare the sales report',
  question: 'You have Sales review tomorrow at 10:00. Should I prepare the sales report?',
  preview: { sales_report: SALES_BEFORE },
});

/** The organiser's priority bundle, the day before the meeting. */
export const B_SALES: Bundle = bundle({
  id: 900,
  agent: 'sales',
  agent_label: 'Sales agent',
  title: 'Prepare the sales report for Sales review',
  record: null,
  source: MEETING,
  routed_to: 'person',
  guided: true,
  priority: 'high',
  next_step: 901,
  can_stop: true,
  steps: [REPORT],
});

/** Ran: the organiser's report, and its download. */
export const B_SALES_DONE: Bundle = {
  ...B_SALES,
  status: 'done',
  next_step: null,
  can_stop: false,
  run_by: { id: 1, name: 'Alice' },
  steps: [{ ...REPORT, status: 'applied', preview: { sales_report: { ...SALES_BEFORE, report: SALES_REPORT, download_url: SALES_DOWNLOAD } } }],
};

/** Ran, as anyone but its runner reads it: no report. */
export const B_SALES_OTHERS: Bundle = { ...B_SALES_DONE, steps: [{ ...B_SALES_DONE.steps[0], preview: { sales_report: SALES_BEFORE } }] };

// Portfolio review deck (2026-10-18): Faiz's "Monthly Customer Portfolio
// Review" on Tue 20 Oct 2026, 10:00 to 11:00 local, with CS leadership.
export const PORTFOLIO_MEETING: MeetingSource = {
  ...MEETING,
  title: 'Monthly Customer Portfolio Review',
  ends_at: new Date(2026, 9, 20, 11, 0).toISOString(),
  meeting_id: 78,
};

const UBER = { type: 'customer' as const, id: 11, name: 'Uber' };
const SALESFORCE = { type: 'customer' as const, id: 5, name: 'Salesforce' };
const TICKET = (label: string) => ({ type: 'ticket', id: 412, label });

export const PORTFOLIO_BEFORE: PortfolioDeckPreview = {
  meeting: { title: PORTFOLIO_MEETING.title, starts_at: PORTFOLIO_MEETING.starts_at },
  back: { from: '2026-09-18', to: '2026-10-18' },
  ahead: { from: '2026-10-18', to: '2027-01-16' },
  counts: { accounts: 10, renewals: 5, outcomes: 7 },
  report: null,
  download_url: null,
};

export const PORTFOLIO_BRIEF: PortfolioBrief = {
  title: 'Portfolio Health & Renewals Brief',
  currency: 'USD',
  generated_at: '2026-10-18T17:13:00+00:00',
  prepared_for: 'Faiz',
  back: PORTFOLIO_BEFORE.back,
  ahead: PORTFOLIO_BEFORE.ahead,
  totals: { accounts: 10, book_arr: '865600.00', declined: 4, improved: 1, renewals_count: 5, renewals_arr: '417400.00', renewals_at_risk: 3, won_count: 5, won_amount: '12400.00', lost_count: 2, lost_amount: '3600.00', attention_count: 6 },
  summary: 'Over the last 30 days 4 accounts fell in health and 1 account improved; the largest fall was Uber (6.1 to 3.5).',
  health: [
    { record: UBER, from: '6.1', to: '3.5', change: '-2.6', direction: 'down', category_from: 'average', category_to: 'poor', since: '2026-09-24', reasons: [{ text: 'Critical ticket open since 9 Oct: SSO login failures after the Okta migration', source: TICKET('TKT-4821') }] },
  ],
  renewals: [
    { record: SALESFORCE, renews_on: '2026-11-06', days: 19, arr: '89400.00', health: '7.2', category: 'good', owner: 'Faiz', reasons: [] },
    { record: UBER, renews_on: '2026-11-21', days: 34, arr: '95000.00', health: '3.5', category: 'poor', owner: 'Faiz', reasons: [{ text: 'No contact in 60 days (last 19 Aug)', source: { type: 'contact', label: 'Activity' } }] },
  ],
  won: [{ id: 20, name: 'Hyatt renewal, two years', record: { type: 'customer', id: 2, name: 'Hyatt Hotels Corporation' }, type: 'renewal', result: 'won', amount: '4950.00', closed_on: '2026-10-10' }],
  lost: [{ id: 23, name: 'Spotify premium support upsell', record: { type: 'customer', id: 6, name: 'Spotify' }, type: 'expansion', result: 'lost', amount: '1200.00', closed_on: '2026-10-12' }],
  attention: [
    { record: UBER, score: 271320, arr: '95000.00', kinds: ['support', 'renewal'], reasons: [{ text: 'renews in 34 days · health Poor', source: { type: 'renewal', label: 'Needs attention' } }, { text: 'Critical ticket open since 9 Oct: SSO login failures after the Okta migration', source: TICKET('TKT-4821') }] },
    ...['Shopify', 'Kraft Heinz', 'Stripe', 'Arista Networks', 'Twilio'].map((name, index) => ({ record: { type: 'customer' as const, id: 30 + index, name }, score: 100000 - index, arr: '100000.00', kinds: ['support'], reasons: [{ text: '3 open High/Critical tickets', source: { type: 'support', label: 'Needs attention' } }] })),
  ],
};

export const PORTFOLIO_DOWNLOAD = '/api/v1/agents/bundles/910/steps/911/deck/';

const DECK_STEP = step({
  id: 911,
  position: 1,
  kind: 'report.portfolio',
  label: KIND_LABEL['report.portfolio'],
  title: 'Create the portfolio deck',
  question: 'You have Monthly Customer Portfolio Review tomorrow at 10:00. Should I create the deck for it?',
  preview: { portfolio_deck: PORTFOLIO_BEFORE },
});

/** The organiser's priority bundle, made when the meeting was saved. */
export const B_PORTFOLIO: Bundle = bundle({
  id: 910,
  agent: 'cs',
  agent_label: 'CS agent',
  title: 'Create the portfolio deck for Monthly Customer Portfolio Review',
  record: null,
  source: PORTFOLIO_MEETING,
  routed_to: 'person',
  guided: true,
  priority: 'high',
  next_step: 911,
  can_stop: true,
  steps: [DECK_STEP],
});

/** Ran: the organiser's brief, and its deck. */
export const B_PORTFOLIO_DONE: Bundle = {
  ...B_PORTFOLIO,
  status: 'done',
  next_step: null,
  can_stop: false,
  run_by: { id: 1, name: 'Alice' },
  steps: [{ ...DECK_STEP, status: 'applied', preview: { portfolio_deck: { ...PORTFOLIO_BEFORE, report: PORTFOLIO_BRIEF, download_url: PORTFOLIO_DOWNLOAD } } }],
};

/** Ran, as anyone but its runner reads it: no brief. */
export const B_PORTFOLIO_OTHERS: Bundle = { ...B_PORTFOLIO_DONE, steps: [{ ...B_PORTFOLIO_DONE.steps[0], preview: { portfolio_deck: PORTFOLIO_BEFORE } }] };

/** Meeting one pager (2026-10-19): Jesh asked Faiz, a guest, for a one pager on Twilio. */
export const ONE_PAGER_BEFORE: OnePagerPreview = {
  meeting: { title: 'Twilio QBR', starts_at: '2026-10-20T10:00:00+00:00' },
  record: 'Twilio',
  counts: { tickets: 2, deals: 1 },
  report: null,
  download_url: null,
};
export const ONE_PAGER: OnePager = {
  title: 'Customer one pager',
  currency: 'USD',
  generated_at: '2026-10-19T08:00:00+00:00',
  prepared_for: 'Faiz',
  record: { type: 'customer', id: 12, name: 'Twilio' },
  empty: false,
  owner: 'Jesh',
  summary: "Twilio's health is 6.1 (average), down from 7.8 30 days ago.",
  health: { score: '6.1', category: 'average', from: '7.8', direction: 'down' },
  arr: '480000.00',
  renewal: { on: '2026-11-28', label: '28 Nov', days: 40 },
  seats: { active: 410, contracted: 600 },
  tickets: [{ id: 1, number: 'TW-4101', title: 'EU verification texts arriving late', priority: 'Critical', days_open: 2 }],
  deals: [{ id: 2, title: 'Twilio EU expansion', stage: 'Negotiation', mrr: '6500.00' }],
  closed: [],
  risks: [{ text: 'Seat use 68% (410 of 600 seats)', source: { type: 'usage', label: 'Licence utilisation' } }],
  talking_points: ['Confirm the renewal due on 28 Nov (40 days away).', 'Give an update on TW-4101: EU verification texts arriving late.'],
};
export const ONE_PAGER_DOWNLOAD = '/api/v1/agents/bundles/920/steps/921/one-pager/';
export const B_ONE_PAGER: Bundle = bundle({
  id: 920,
  agent: 'sales',
  agent_label: 'Sales agent',
  title: 'Prepare the one pager for Twilio QBR',
  record: { type: 'customer', id: 12, name: 'Twilio' },
  source: { ...PORTFOLIO_MEETING, title: 'Twilio QBR' },
  routed_to: 'person',
  guided: true,
  priority: 'high',
  next_step: 921,
  can_stop: true,
  steps: [
    step({
      id: 921,
      position: 1,
      kind: 'report.onepager',
      label: KIND_LABEL['report.onepager'],
      title: 'Prepare the one pager',
      question: 'Jesh asked you to prepare for Twilio QBR tomorrow at 10:00. Should I prepare the one pager on Twilio?',
      preview: { one_pager: ONE_PAGER_BEFORE },
    }),
  ],
});

const RESULTS: Partial<Record<BundleStep['kind'], (s: BundleStep, fields: StepFields) => Partial<BundleStep>>> = {
  'record.diagnose': (s) => ({ preview: { diagnose: s.id === 821 ? TICKET_LED_AFTER : DIAGNOSE_AFTER } }),
  'mail.compose': () => ({ preview: { compose: COMPOSE_AFTER }, outputs: { draft_id: 41 } }),
  'message.choose': (s, fields) => ({ preview: { choose: { ...s.preview.choose!, chosen: fields.choice as 'task' | 'diagnose' } } }),
  'report.sales': () => ({ preview: { sales_report: { ...SALES_BEFORE, report: SALES_REPORT, download_url: SALES_DOWNLOAD } } }),
  'report.onepager': () => ({ preview: { one_pager: { ...ONE_PAGER_BEFORE, report: ONE_PAGER, download_url: ONE_PAGER_DOWNLOAD } } }),
  'report.portfolio': () => ({ preview: { portfolio_deck: { ...PORTFOLIO_BEFORE, report: PORTFOLIO_BRIEF, download_url: PORTFOLIO_DOWNLOAD } } }),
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
  'mail.send_draft': (_s, fields) => ({
    preview: { send: { ...SEND_AFTER, to: { name: 'Dana Smith', address: String(fields.to ?? SEND_AFTER.to?.address) }, subject: String(fields.subject ?? SEND_AFTER.subject) } },
    links: [{ label: 'Open the sent email', url: '/communications?source=mailbox:google&message=9', external: false }],
  }),
};

export interface GuidedStub extends BundlesStub {
  /** Step id: the error its first run gives (a retry succeeds). */
  failRun?: Record<number, string>;
  /** The next step run answers this instead, once. */
  refuseNextStep?: { status: number; body: unknown };
  /** Each step run waits for this before it answers. */
  gate?: Promise<void>;
}

const json = (status: number, body: unknown) => {
  const copy = JSON.parse(JSON.stringify(body)) as unknown;
  return { ok: status >= 200 && status < 300, status, json: async () => copy };
};

/** stubBundles, plus POST .../steps/<id>/run/, .../stop/ and a guided retry. */
export function stubGuided(stub: GuidedStub = {}) {
  const base = stubBundles({ bundles: [B_GUIDED, B_TICKET_LED, B_PLANNED, B_CHOICE], ...stub });
  const failing = { ...(stub.failRun ?? {}) };
  let refuse = stub.refuseNextStep ?? null;
  const settle = (b: Bundle) => {
    const waiting = [...b.steps].sort((x, y) => x.position - y.position).find((s) => s.status === 'proposed' || s.status === 'failed');
    b.next_step = waiting && waiting.status === 'proposed' ? waiting.id : null;
    if (!b.steps.some((s) => s.status === 'proposed' || s.status === 'failed')) {
      b.status = b.steps.some((s) => s.status === 'failed') ? 'partly_done' : 'done';
      b.can_stop = false;
    }
  };
  const apply = (b: Bundle, s: BundleStep, fields: StepFields) => {
    if (failing[s.id]) {
      Object.assign(s, { status: 'failed', error: failing[s.id] });
      delete failing[s.id];
    } else Object.assign(s, { status: 'applied', error: '' }, RESULTS[s.kind]?.(s, fields) ?? {});
    if (s.kind === 'message.choose') {
      // The track not chosen is skipped, as the server does.
      for (const other of b.steps) {
        const track = DIAGNOSE_TRACK.includes(other.kind) ? 'diagnose' : 'task';
        if (other.status === 'proposed' && other.id !== s.id && track !== fields.choice) Object.assign(other, { status: 'skipped', note: 'Not chosen.' });
      }
    }
    if (s.kind === 'mail.compose') {
      const send = b.steps.find((x) => x.kind === 'mail.send_draft');
      if (send) Object.assign(send, { preview: { send: SEND_READY }, editable: ['to', 'subject', 'body'], fields: { to: 'dana@nimbus.example', subject: COMPOSE_AFTER.subject, body: COMPOSE_AFTER.body } });
    }
    b.run_by = { id: 1, name: 'Alice' };
    settle(b);
  };
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input)).pathname.replace(/^\/api\/v1/, '');
    const method = init?.method ?? 'GET';
    const body = init?.body ? (JSON.parse(String(init.body)) as { fields?: StepFields }) : {};
    if (method === 'GET' && /^\/agents\/bundles\/\d+\/steps\/\d+\/report\/$/.test(path)) {
      return { ok: true, status: 200, json: async () => null, blob: async () => new Blob([SALES_HTML], { type: 'text/html; charset=utf-8' }) };
    }
    if (method === 'GET' && /^\/agents\/bundles\/\d+\/steps\/\d+\/(deck|one-pager)\/$/.test(path)) {
      return { ok: true, status: 200, json: async () => null, blob: async () => new Blob([DECK_BYTES], { type: PPTX_TYPE }) };
    }
    const run = /^\/agents\/bundles\/(\d+)\/steps\/(\d+)\/(run|retry)\/$/.exec(path);
    const stop = /^\/agents\/bundles\/(\d+)\/stop\/$/.exec(path);
    if (method === 'POST' && (run || stop)) {
      const b = base.bundles.get(Number((run ?? stop)?.[1]));
      if (!b) return json(404, { code: 'NO_SUCH_BUNDLE', detail: 'No such bundle.' });
      if (refuse) {
        const answer = refuse;
        refuse = null;
        return json(answer.status, answer.body);
      }
      if (stop) {
        for (const s of b.steps) if (s.status === 'proposed') Object.assign(s, { status: 'skipped', note: 'Stopped by Alice.' });
        settle(b);
        b.next_step = null;
        return json(200, { bundle: b });
      }
      await stub.gate;
      const s = b.steps.find((x) => x.id === Number(run?.[2]));
      if (!s) return json(404, { code: 'NO_SUCH_BUNDLE', detail: 'No such bundle.' });
      if (run?.[3] === 'retry') {
        if (s.status !== 'failed') return json(409, { code: 'NOT_FAILED', detail: 'Only a failed step can be retried.', bundle: b });
      } else if (b.next_step !== s.id) {
        return json(409, { code: 'NOT_NEXT', detail: 'Answer step 1 first.', step: b.next_step, bundle: b });
      }
      apply(b, s, body.fields ?? {});
      return json(200, { bundle: b });
    }
    return base.spy(input, init);
  });
  vi.stubGlobal('fetch', spy);
  return { ...base, spy };
}

/** The bodies of the step runs sent, by step id. */
export const stepRuns = (spy: ReturnType<typeof vi.fn>) =>
  spy.mock.calls
    .filter(([url, init]) => /\/steps\/\d+\/run\/$/.test(new URL(String(url)).pathname) && (init as RequestInit | undefined)?.method === 'POST')
    .map(([url, init]) => ({ step: Number(/steps\/(\d+)\//.exec(String(url))?.[1]), body: JSON.parse(String((init as RequestInit).body)) as unknown }));

export const TWILIO_RECORD = { type: 'customer' as const, id: 12, name: 'Twilio' };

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
  record: TWILIO_RECORD,
  source: { ...SLACK_MESSAGE_SOURCE, excerpt: "@Faiz Twilio is unhappy with us. Their EU verification texts are arriving 40+ seconds late and sign-ups are timing out (TW-4101). Can you please diagnose? It's urgent." },
  routed_to: 'person',
  guided: true,
  priority: 'high',
  next_step: 821,
  can_stop: true,
  steps: [TICKET_LED_STEP],
});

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
