import { describe, expect, it } from 'vitest';
import { atRiskPath, chanceOf, countLine, driversLine, recordPath, withinBook } from './atRisk';
import type { AtRiskRow } from './atRisk';
import { sourceUnmeasuredNote } from './moduleText';

const row = (id: number, over: Partial<AtRiskRow> = {}): AtRiskRow => ({
  id,
  name: `Record ${id}`,
  probability: 0.5,
  source: 'estimate',
  drivers: [{ label: 'Poor health', weight: 0.5 }],
  health_score: '2.0',
  health_category: 'poor',
  renewal_date: null,
  owner: null,
  ...over,
});

describe('atRisk: the words', () => {
  it('asks for one record type, a hundred at most', () => {
    expect(atRiskPath('organization')).toBe('/health/at-risk/?applies_to=organization&limit=100');
    expect(atRiskPath('account')).toBe('/health/at-risk/?applies_to=account&limit=100');
  });

  it('says a probability as a whole percentage', () => {
    expect(chanceOf(0.81)).toBe('81%');
    expect(chanceOf(0.255)).toBe('26%');
    expect(chanceOf(0)).toBe('0%');
  });

  it('joins the reasons, largest first as the server sent them', () => {
    expect(driversLine([{ label: 'Poor health', weight: 0.5 }, { label: 'No contact in 75 days', weight: 0.1 }])).toBe(
      'Poor health · No contact in 75 days',
    );
    expect(driversLine([])).toBe('');
  });

  it('links each record to its own page', () => {
    expect(recordPath('organization', 9)).toBe('/organizations/9');
    expect(recordPath('account', 9)).toBe('/accounts/9');
  });

  it('counts in the record type’s own noun', () => {
    expect(countLine(3, 'organization')).toBe('3 organizations at risk');
    expect(countLine(1, 'account')).toBe('1 account at risk');
    expect(countLine(0, 'organization')).toBe('No organizations at risk');
  });
});

describe('atRisk: following the filter bar', () => {
  it('keeps every row when no filter is on', () => {
    expect(withinBook([row(1), row(2)], null).map((r) => r.id)).toEqual([1, 2]);
  });

  it('keeps only the organizations in the filtered book, in the server’s order', () => {
    const rows = [row(3), row(1), row(2)];
    expect(withinBook(rows, new Set(['2', '3'])).map((r) => r.id)).toEqual([3, 2]);
    expect(withinBook(rows, new Set())).toEqual([]);
  });
});

describe('moduleText: the horizon is the server’s', () => {
  it('names however many days the catalogue reports', () => {
    expect(sourceUnmeasuredNote(365)).toBe(
      'A record with nothing from this source in the last 365 days has no data for this module.',
    );
  });
});
