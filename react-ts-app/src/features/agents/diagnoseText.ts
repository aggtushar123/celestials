// Guided diagnose demo D1 (backend contract 2026-10-18-guided-diagnose-d1-api):
// the words of a ticket-led diagnosis in the conversation. No em dash.
import type { DiagnoseFacts, DiagnoseRelated, RelatedItem } from './agentTypes';

export const DIAGNOSE = {
  TICKETS: 'Related Jira issues',
  CONVERSATIONS: 'Related conversations',
  EMAILS: 'Related emails',
  NOTES: 'Related notes',
  FOUND: 'What I found',
  /** The model's findings, when the checked facts take "What I found" (owner, 2026-10-18). */
  FINDINGS: 'Findings',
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
