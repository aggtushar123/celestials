import { describe, expect, it } from 'vitest';
import { VERSION_MARKER_LABEL, versionChangeMonths } from './versionMarkers';

/**
 * Where a scorecard change gets marked on the book-wide trend.
 *
 * The rules worth pinning are the negative ones: a gap is not a change, a
 * record that was never scored by a scorecard contributes nothing, and a
 * month nobody changed in gets no line. A marker that appears where nothing
 * happened is worse than no marker, because the next step is somebody going
 * to look for customers who did not move.
 */

const MONTHS = ['Jan 31, 2026', 'Feb 28, 2026', 'Mar 31, 2026', 'Apr 30, 2026'];

const row = (versions: (number | null | undefined)[]) => ({
  history: MONTHS.map((month, index) => ({ month, rubricVersion: versions[index] })),
});

describe('versionChangeMonths', () => {
  it('marks the month a version changed, and only that one', () => {
    const changed = versionChangeMonths([row([1, 1, 2, 2])], MONTHS);
    expect([...changed]).toEqual(['Mar 31, 2026']);
  });

  it('marks nothing when the version never moves', () => {
    expect(versionChangeMonths([row([3, 3, 3, 3])], MONTHS).size).toBe(0);
  });

  it('never marks the first month: there is nothing before it to differ from', () => {
    const changed = versionChangeMonths([row([2, 2, 2, 2])], MONTHS);
    expect(changed.has('Jan 31, 2026')).toBe(false);
  });

  it('marks every change when there are several', () => {
    const changed = versionChangeMonths([row([1, 2, 2, 3])], MONTHS);
    expect([...changed].sort()).toEqual(['Apr 30, 2026', 'Feb 28, 2026']);
  });

  it('marks nothing at all when no month carries a version', () => {
    // Every row recorded before scorecards existed. The chart draws as it
    // always did, which is what an older backend sends.
    expect(versionChangeMonths([row([null, null, null, null])], MONTHS).size).toBe(0);
  });

  it('marks nothing when the field is absent rather than null', () => {
    expect(versionChangeMonths([row([])], MONTHS).size).toBe(0);
  });

  it('does not treat the first version appearing as a change', () => {
    // Before: no scorecard. After: version 1. Nothing *changed* — a scorecard
    // started existing, and the score before it was not produced by one.
    const changed = versionChangeMonths([row([null, null, 1, 1])], MONTHS);
    expect(changed.size).toBe(0);
  });

  it('does not treat a version disappearing as a change either', () => {
    const changed = versionChangeMonths([row([1, 1, null, null])], MONTHS);
    expect(changed.size).toBe(0);
  });

  it('reads across a gap rather than marking it twice', () => {
    // Jan v1, Feb not recorded, Mar v1: the same scorecard throughout, so a
    // gap must not read as two changes — or as one.
    expect(versionChangeMonths([row([1, null, 1, 1])], MONTHS).size).toBe(0);
  });

  it('marks the month either side of a gap when the version really did change', () => {
    const changed = versionChangeMonths([row([1, null, 2, 2])], MONTHS);
    expect([...changed]).toEqual(['Mar 31, 2026']);
  });

  it('marks a month any single record changed in, not only a majority', () => {
    // One publish can move one segment's scorecard and nothing else; the step
    // in the line is still explained by it.
    const changed = versionChangeMonths([row([1, 1, 1, 1]), row([1, 1, 2, 2])], MONTHS);
    expect([...changed]).toEqual(['Mar 31, 2026']);
  });

  it('collects the months across records rather than per record', () => {
    const changed = versionChangeMonths([row([1, 2, 2, 2]), row([5, 5, 5, 6])], MONTHS);
    expect([...changed].sort()).toEqual(['Apr 30, 2026', 'Feb 28, 2026']);
  });

  it('reads a record against the axis, not against its own array order', () => {
    // A record whose history arrives newest-first, or short, must still line
    // up with the months being drawn — the rule buildFlow follows.
    const reversed = {
      history: [
        { month: 'Mar 31, 2026', rubricVersion: 2 },
        { month: 'Jan 31, 2026', rubricVersion: 1 },
      ],
    };
    expect([...versionChangeMonths([reversed], MONTHS)]).toEqual(['Mar 31, 2026']);
  });

  it('ignores a record whose history names months not on the axis', () => {
    const elsewhere = { history: [{ month: 'Dec 31, 2025', rubricVersion: 9 }] };
    expect(versionChangeMonths([elsewhere], MONTHS).size).toBe(0);
  });

  it('marks nothing for an empty book, or no months', () => {
    expect(versionChangeMonths([], MONTHS).size).toBe(0);
    expect(versionChangeMonths([row([1, 2])], []).size).toBe(0);
  });

  it('says that a scorecard changed, not which version it changed to', () => {
    // The trend is the whole book and version numbers are per scorecard, so
    // "version 3" would be ambiguous across records on different ones.
    expect(VERSION_MARKER_LABEL).toBe('Scorecard changed');
    expect(VERSION_MARKER_LABEL).not.toMatch(/\d/);
  });
});
