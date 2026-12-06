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
