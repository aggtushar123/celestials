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
