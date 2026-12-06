/**
 * Where a scorecard change shows up on a book-wide trend.
 *
 * HR-7's point is that a step in the line is **explained rather than
 * investigated**: when a month's health shifts because somebody republished a
 * scorecard, the chart should say so instead of leaving a CSM to go looking
 * for the customers who moved.
 *
 * **FD-10 asked for the new version number on the marker, and that cannot be
 * right on this chart.** The trend is the whole book, and version numbers are
 * per scorecard — the default's "version 3" and Enterprise's "version 3" are
 * unrelated publishes of unrelated rubrics. A line labelled "version 3" across
 * a book whose records sit on several scorecards would be ambiguous at best
 * and wrong at worst. So the marker says *that* a scorecard changed, which is
 * true book-wide and is the part a reader needs; which scorecard, and to what,
 * is one click away in Settings › Health scoring and in the record's own
 * breakdown line.
 *
 * A number would be honest on a single record's trend, where there is exactly
 * one scorecard at a time. This repo has no per-record health trend to put it
 * on; when one exists, it should carry the version.
 */

export interface VersionedHistory {
  month: string;
  /** Null for a month recorded before scorecards existed, or by a workspace
   *  with none published; absent when an older backend did not send it. Both
   *  draw nothing: there is no change to mark either way. */
  rubricVersion?: number | null;
}

/**
 * The month labels where at least one record's scorecard version changed.
 *
 * Walked along `months` rather than along each record's own array, so a record
 * with a shorter or differently ordered history is read against the axis it is
 * actually drawn on — the same rule `buildFlow` follows.
 *
 * A change is counted only between two months that both have a version. A gap
 * (null, or no snapshot) is not a change: it is an absence, and marking it
 * would put a line on the chart for a record that simply was not recorded.
 */
export function versionChangeMonths(
  rows: readonly { history?: readonly VersionedHistory[] }[],
  months: readonly string[],
): Set<string> {
  const changed = new Set<string>();
  for (const row of rows) {
    const byMonth = new Map((row.history ?? []).map((entry) => [entry.month, entry.rubricVersion]));
    let previous: number | null = null;
    for (const month of months) {
      const version = byMonth.get(month) ?? null;
      if (version !== null) {
        if (previous !== null && version !== previous) changed.add(month);
        previous = version;
      }
      // A month with no version leaves `previous` alone, so a one-month gap
      // between two readings of the same version is not read as two changes.
    }
  }
  return changed;
}

/** What the marker says. Not a version number — see this module's docstring. */
export const VERSION_MARKER_LABEL = 'Scorecard changed';
