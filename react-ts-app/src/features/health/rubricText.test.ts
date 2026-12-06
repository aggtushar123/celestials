/**
 * Unit tier: the scorecard editor's arithmetic and its words, no DOM.
 *
 * The two rules worth testing hardest are the ones that would otherwise only
 * be exercisable by clicking: the live share (FD-1) and when Publish is
 * allowed (FD-2). Every transition of the second is enumerated here, because
 * "Publish is disabled until a preview" has four ways to be wrong and only
 * one to be right.
 */

import { describe, expect, it } from 'vitest';

import {
  BAND_ERROR,
  BAND_RANGE_ERROR,
  DIFF_LABELS,
  MAX_SCORE,
  PUBLISH_HINT_EMPTY,
  PUBLISH_HINT_NOTHING_TO_PUBLISH,
  PUBLISH_HINT_PREVIEW_FIRST,
  PUBLISH_HINT_READ_ONLY,
  WHEN_MISSING_LABELS,
  bandError,
  canPreview,
  canPublish,
  diffVersions,
  entriesFor,
  hiddenMoversSentence,
  isWeightValid,
  overriddenSentence,
  scoredByLabel,
  settingsWithDefaults,
  shareOf,
  unscorableSentence,
  versionLine,
  weightValue,
} from './rubricText';
import type { PublishGateState } from './rubricText';
import type { CatalogueEntry, WhenMissing } from './rubricTypes';

const gate = (over: Partial<PublishGateState> = {}): PublishGateState => ({
  hasPreviewed: true,
  editedSincePreview: false,
  hasUnpublishedChanges: true,
  enabledCount: 2,
  isBusy: false,
  canWrite: true,
  ...over,
});

describe('shareOf', () => {
  it('turns the shipped weights into the shares the editor shows', () => {
    const shares = shareOf([
      { key: 'customer_touch', weight: '4.0' },
      { key: 'ai_pulse', weight: '2.0' },
      { key: 'licence_utilization', weight: '2.0' },
      { key: 'adoption', weight: '1.5' },
      { key: 'support_tickets', weight: '0.5' },
    ]);
    expect(shares).toEqual({
      customer_touch: 40,
      ai_pulse: 20,
      licence_utilization: 20,
      adoption: 15,
      support_tickets: 5,
    });
  });

  it('does not force awkward weights to sum to 100', () => {
    // Three equal components are 33.3 each. Inventing a 33.4 to tidy the
    // arithmetic would show a number nobody configured.
    const shares = shareOf([
      { key: 'a', weight: '1' },
      { key: 'b', weight: '1' },
      { key: 'c', weight: '1' },
    ]);
    expect(Object.values(shares)).toEqual([33.3, 33.3, 33.3]);
    expect(Object.values(shares).reduce((a, b) => a + b, 0)).toBeCloseTo(99.9);
  });

  it('gives a single enabled component the whole of it', () => {
    expect(shareOf([{ key: 'only', weight: '0.5' }])).toEqual({ only: 100 });
  });

  it('only the proportions matter, not the scale', () => {
    expect(shareOf([{ key: 'a', weight: '3' }, { key: 'b', weight: '7' }])).toEqual(
      shareOf([{ key: 'a', weight: '30' }, { key: 'b', weight: '70' }]),
    );
  });

  it('is empty with nothing enabled, rather than dividing by zero', () => {
    expect(shareOf([])).toEqual({});
  });

  it('is empty when every weight is unusable', () => {
    expect(shareOf([{ key: 'a', weight: '' }, { key: 'b', weight: '0' }])).toEqual({});
  });

  it('counts a trailing decimal point as the number typed so far', () => {
    // parseFloat('1.') is 1, so a row mid-keystroke keeps its weight rather
    // than dropping out and jolting every other share on the screen.
    expect(shareOf([{ key: 'a', weight: '1.' }, { key: 'b', weight: '3' }])).toEqual({
      a: 25,
      b: 75,
    });
  });

  it('treats an unusable weight as not counted yet, never as NaN', () => {
    // A NaN here would blank every other share on the screen, so the row
    // contributes nothing and the rest still add up.
    const shares = shareOf([{ key: 'a', weight: 'abc' }, { key: 'b', weight: '3' }]);
    expect(shares.b).toBe(100);
    expect(shares.a).toBe(0);
  });

  it('rounds to one decimal place', () => {
    const shares = shareOf([{ key: 'a', weight: '1' }, { key: 'b', weight: '6' }]);
    expect(shares.a).toBe(14.3);
    expect(shares.b).toBe(85.7);
  });
});

describe('weightValue and isWeightValid', () => {
  it.each([
    ['4.0', 4],
    ['0.01', 0.01],
    ['', 0],
    ['0', 0],
    ['-2', 0],
    ['abc', 0],
  ])('%s reads as %s', (input, expected) => {
    expect(weightValue(input)).toBe(expected);
  });

  it('refuses zero and negative, because a component weighted zero claims to count and does not', () => {
    expect(isWeightValid('0')).toBe(false);
    expect(isWeightValid('-1')).toBe(false);
    expect(isWeightValid('0.1')).toBe(true);
  });
});

describe('canPublish (FD-2)', () => {
  it('allows it after a preview with changes pending', () => {
    expect(canPublish(gate())).toEqual({ allowed: true, hint: '' });
  });

  it('refuses before any preview, and says why', () => {
    expect(canPublish(gate({ hasPreviewed: false }))).toEqual({
      allowed: false,
      hint: PUBLISH_HINT_PREVIEW_FIRST,
    });
  });

  it('refuses again after an edit that followed the preview', () => {
    // The preview is evidence about the set it ran against, and nothing else.
    expect(canPublish(gate({ editedSincePreview: true }))).toEqual({
      allowed: false,
      hint: PUBLISH_HINT_PREVIEW_FIRST,
    });
  });

  it('refuses when there is nothing to publish', () => {
    expect(canPublish(gate({ hasUnpublishedChanges: false }))).toEqual({
      allowed: false,
      hint: PUBLISH_HINT_NOTHING_TO_PUBLISH,
    });
  });

  it('refuses an empty scorecard', () => {
    expect(canPublish(gate({ enabledCount: 0 }))).toEqual({
      allowed: false,
      hint: PUBLISH_HINT_EMPTY,
    });
  });

  it('refuses a member without the capability, first of all', () => {
    // Checked before everything else: the reason a CSM cannot publish is not
    // that they have not previewed.
    expect(
      canPublish(gate({ canWrite: false, hasPreviewed: false, enabledCount: 0 })),
    ).toEqual({ allowed: false, hint: PUBLISH_HINT_READ_ONLY });
  });

  it('refuses while a request is in flight, without a scolding hint', () => {
    expect(canPublish(gate({ isBusy: true }))).toEqual({ allowed: false, hint: '' });
  });

  it('walks the whole session: load, edit, preview, edit, preview, publish', () => {
    let state = gate({ hasPreviewed: false, editedSincePreview: false });
    expect(canPublish(state).allowed).toBe(false);
    state = { ...state, hasPreviewed: true };
    expect(canPublish(state).allowed).toBe(true);
    state = { ...state, editedSincePreview: true };
    expect(canPublish(state).allowed).toBe(false);
    state = { ...state, editedSincePreview: false };
    expect(canPublish(state).allowed).toBe(true);
    state = { ...state, hasUnpublishedChanges: false };
    expect(canPublish(state).allowed).toBe(false);
  });
});

describe('canPreview', () => {
  it('needs the capability, something enabled, and nothing in flight', () => {
    expect(canPreview({ canWrite: true, enabledCount: 1, isBusy: false })).toBe(true);
    expect(canPreview({ canWrite: false, enabledCount: 1, isBusy: false })).toBe(false);
    expect(canPreview({ canWrite: true, enabledCount: 0, isBusy: false })).toBe(false);
    expect(canPreview({ canWrite: true, enabledCount: 1, isBusy: true })).toBe(false);
  });
});

describe('bandError (FD-5)', () => {
  it('accepts the shipped cutoffs', () => {
    expect(bandError({ good_min: '7.0', average_min: '4.0' })).toBeNull();
  });

  it('refuses equal cutoffs, which would make a score both', () => {
    expect(bandError({ good_min: '5.0', average_min: '5.0' })).toBe(BAND_ERROR);
  });

  it('refuses an inverted pair', () => {
    expect(bandError({ good_min: '3.0', average_min: '6.0' })).toBe(BAND_ERROR);
  });

  it('accepts a one-tenth-wide average band', () => {
    expect(bandError({ good_min: '5.1', average_min: '5.0' })).toBeNull();
  });

  it.each([
    ['-1', '4'],
    ['11', '4'],
    ['7', '-0.5'],
    ['', '4'],
    ['abc', '4'],
  ])('refuses %s / %s as out of range or unparseable', (good, average) => {
    expect(bandError({ good_min: good, average_min: average })).toBe(BAND_RANGE_ERROR);
  });

  it('accepts the ends of the scale', () => {
    expect(bandError({ good_min: String(MAX_SCORE), average_min: '0' })).toBeNull();
  });
});

describe('the sentences', () => {
  it('states the override exclusions in words (FD-7)', () => {
    expect(overriddenSentence(7)).toBe(
      '7 records with a manual override are not counted, because publishing does not change them.',
    );
  });

  it('says it in the singular for one', () => {
    expect(overriddenSentence(1)).toBe(
      '1 record with a manual override is not counted, because publishing does not change them.',
    );
  });

  it('says nothing when there are none', () => {
    expect(overriddenSentence(0)).toBeNull();
  });

  it('names the unscorable count, because it is a configuration mistake', () => {
    expect(unscorableSentence(3)).toBe(
      '3 records cannot be scored by this rubric, because none of its components have data for them.',
    );
    expect(unscorableSentence(1)).toContain('1 record cannot be scored');
    expect(unscorableSentence(0)).toBeNull();
  });

  it('counts the movers it may not name', () => {
    expect(hiddenMoversSentence(2)).toBe(
      '2 records that moved are not listed, because you cannot open them.',
    );
    expect(hiddenMoversSentence(0)).toBeNull();
    expect(hiddenMoversSentence(undefined)).toBeNull();
  });

  it('labels the rubric on a record (FD-8)', () => {
    expect(scoredByLabel('Enterprise', 3)).toBe('Scored by Enterprise, version 3');
  });

  it('names Alfred as the publisher of the scorecard nobody chose', () => {
    const line = versionLine(
      { number: 1, published_at: '2026-10-27T09:00:00Z', published_by: null },
      () => '27 Oct 2026',
    );
    expect(line).toBe('Version 1 · 27 Oct 2026 · Alfred');
  });

  it('names a person when there was one', () => {
    const line = versionLine(
      { number: 4, published_at: '2026-10-27T09:00:00Z', published_by: 'Alice Admin' },
      () => '27 Oct 2026',
    );
    expect(line).toBe('Version 4 · 27 Oct 2026 · Alice Admin');
  });

  it('offers all three missing-data options in the words the plan quotes', () => {
    expect(WHEN_MISSING_LABELS).toEqual({
      exclude: 'Leave it out',
      zero: 'Count it as zero',
      neutral: 'Count it as neutral',
    });
  });
});

describe('diffVersions', () => {
  const row = (
    key: string,
    weight: string,
    when_missing: WhenMissing = 'exclude',
    settings: Record<string, number> = {},
  ) => ({ key, label: key, weight, when_missing, settings });

  it('has nothing to say about version 1', () => {
    expect(diffVersions({ components: [row('a', '1')] }, undefined)).toEqual([]);
  });

  it('names an added component', () => {
    const diff = diffVersions({ components: [row('a', '1'), row('b', '1')] }, { components: [row('a', '1')] });
    expect(diff).toEqual([{ key: 'b', label: 'b', kind: 'added' }]);
  });

  it('names a removed component', () => {
    const diff = diffVersions({ components: [row('a', '1')] }, { components: [row('a', '1'), row('b', '1')] });
    expect(diff).toEqual([{ key: 'b', label: 'b', kind: 'removed' }]);
  });

  it('names a re-weight', () => {
    const diff = diffVersions({ components: [row('a', '3')] }, { components: [row('a', '1')] });
    expect(diff).toEqual([{ key: 'a', label: 'a', kind: 'reweighted' }]);
  });

  it('does not call 1.0 and 1.00 a re-weight', () => {
    expect(diffVersions({ components: [row('a', '1.00')] }, { components: [row('a', '1.0')] })).toEqual([]);
  });

  it('names a changed threshold separately from a re-weight', () => {
    const diff = diffVersions(
      { components: [row('a', '1', 'exclude', { horizon_days: 30 })] },
      { components: [row('a', '1', 'exclude', { horizon_days: 90 })] },
    );
    expect(diff).toEqual([{ key: 'a', label: 'a', kind: 'threshold' }]);
  });

  it('names a changed missing-data rule separately again', () => {
    const diff = diffVersions(
      { components: [row('a', '1', 'zero')] },
      { components: [row('a', '1', 'exclude')] },
    );
    expect(diff).toEqual([{ key: 'a', label: 'a', kind: 'policy' }]);
  });

  it('says nothing when nothing changed', () => {
    const same = { components: [row('a', '4', 'exclude', { horizon_days: 90 })] };
    expect(diffVersions(same, same)).toEqual([]);
  });

  it('has a label for every kind it can report', () => {
    for (const kind of ['added', 'removed', 'reweighted', 'threshold', 'policy'] as const) {
      expect(DIFF_LABELS[kind]).toBeTruthy();
    }
  });
});

describe('catalogue helpers', () => {
  const entry = (key: string, appliesTo: CatalogueEntry['applies_to']): CatalogueEntry => ({
    key,
    label: key,
    description: '',
    applies_to: appliesTo,
    default_weight: '1.0',
    default_enabled: false,
    available: true,
    unavailable_reason: '',
    settings: [{ key: 'horizon_days', label: 'Days to zero', type: 'integer', default: 90, min: 7, max: 730 }],
  });

  it('keeps only the entries that can score this record type', () => {
    const catalogue = [entry('both', ['organization', 'account']), entry('orgs', ['organization'])];
    expect(entriesFor(catalogue, 'organization').map((e) => e.key)).toEqual(['both', 'orgs']);
    expect(entriesFor(catalogue, 'account').map((e) => e.key)).toEqual(['both']);
  });

  it("fills a threshold in from the entry's own default", () => {
    expect(settingsWithDefaults(entry('a', ['organization']), undefined)).toEqual({ horizon_days: 90 });
  });

  it('keeps a stored threshold over the default', () => {
    expect(settingsWithDefaults(entry('a', ['organization']), { horizon_days: 120 })).toEqual({
      horizon_days: 120,
    });
  });
});
