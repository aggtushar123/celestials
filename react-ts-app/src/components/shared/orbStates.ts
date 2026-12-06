import type { OrbState } from 'thinking-orbs';

/** The orb for each kind of step Alfred runs: what he is doing, drawn. */
const BY_KIND: Record<string, OrbState> = {
  'record.diagnose': 'searching',
  'mail.compose': 'composing',
  'mail.send_reply': 'composing',
  'slack.reply': 'composing',
  'note.create': 'composing',
  'jira.comment': 'composing',
  'mail.send_draft': 'connecting',
  'jira.create': 'connecting',
  'jira.assign': 'connecting',
  'report.sales': 'weaving',
  'report.portfolio': 'weaving',
  'report.onepager': 'weaving',
  'record.summary': 'composing',
};

/** A step's orb; `null` (nothing running: stopping) breathes, an unknown kind works. */
export function orbForStep(kind: string | null): OrbState {
  if (kind === null) return 'breathing';
  return BY_KIND[kind] ?? 'working';
}

/** Whether this browser can draw the orb at all (a test's DOM cannot). */
export function canDrawOrb(): boolean {
  return typeof IntersectionObserver === 'function' && typeof requestAnimationFrame === 'function';
}
