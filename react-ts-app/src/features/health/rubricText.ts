/**
 * The scorecard editor's arithmetic and its words. No React, no store.
 *
 * Everything here is pure so it can be tested without a DOM, and because two
 * of these rules are the kind that quietly rot in a component: the live share
 * (FD-1) and when Publish is allowed (FD-2). A rule you can only exercise by
 * clicking is a rule nobody re-checks.
 *
 * Decimals arrive from the API as strings and stay strings in the payload we
 * send back. Shares are computed here in floating point because a percentage
 * to one decimal place is a *display* figure — the score itself is never
 * computed in this file, or in this repo.
 */

import type { CatalogueEntry, RubricAppliesTo, RubricBands, RubricStatus, SettingValue, WhenMissing } from './rubricTypes';

/** The fixed scale a score is reported on. Not configurable in delivery 1. */
export const MAX_SCORE = 10;

/** What the editor needs from a row to compute its share. */
export interface WeightedRow {
  key: string;
  weight: string;
}

/**
 * `{key: share}` — each weight as a percentage of the enabled total.
 *
 * FD-1: a raw weight means nothing on its own once no total is required
 * (4.0 of what?), so the row shows its share and keeps the weight as the
 * input beside it. Recomputed from the rows being edited, never read from a
 * server response that is one keystroke out of date.
 *
 * The shares are deliberately **not** forced to sum to 100: three equal
 * components read 33.3 each, and inventing a 33.4 to tidy the arithmetic
 * would put a number on screen that the admin did not configure.
 */
export function shareOf(rows: WeightedRow[]): Record<string, number> {
  const total = rows.reduce((sum, row) => sum + weightValue(row.weight), 0);
  if (total <= 0) return {};
  const shares: Record<string, number> = {};
  for (const row of rows) {
    shares[row.key] = Math.round((weightValue(row.weight) / total) * 1000) / 10;
  }
  return shares;
}

/**
 * A weight as a number, or 0 for anything unparseable.
 *
 * Zero rather than NaN on purpose: a half-typed weight ("", "-", "1.") makes
 * its row contribute nothing to the shares for a keystroke, which reads as
 * "not counted yet". NaN would blank every other share on the screen.
 */
export function weightValue(weight: string): number {
  const parsed = Number.parseFloat(weight);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0;
}

/** Whether a weight is one the server will accept (HR-4: any Decimal > 0). */
export function isWeightValid(weight: string): boolean {
  return weightValue(weight) > 0;
}

export const WEIGHT_ERROR = 'A weight has to be greater than zero.';

// --- Publish gating (FD-2) -------------------------------------------------

/**
 * What the editor knows about where it is in an edit session.
 *
 * "Edit session" means since the last successful publish or load. A preview
 * is only evidence about the working set it ran against, so any change after
 * it invalidates it — which is the whole point of making a preview mandatory.
 */
export interface PublishGateState {
  /** True once a preview has succeeded in this session. */
  hasPreviewed: boolean;
  /** True when the working set changed after that preview. */
  editedSincePreview: boolean;
  /** False when there is nothing to publish (the server refuses it too). */
  hasUnpublishedChanges: boolean;
  /** An empty scorecard cannot be published, and should not be previewable. */
  enabledCount: number;
  /** True while a request is in flight. */
  isBusy: boolean;
  /** False for a member without `manage_health_rubric`. */
  canWrite: boolean;
}

export const PUBLISH_HINT_PREVIEW_FIRST = 'Preview the change before publishing.';
export const PUBLISH_HINT_NOTHING_TO_PUBLISH = 'There are no unpublished changes.';
export const PUBLISH_HINT_EMPTY =
  'Turn on at least one component before publishing.';
export const PUBLISH_HINT_READ_ONLY =
  'You do not have permission to change health scoring.';

/**
 * Whether Publish is allowed, and if not, the sentence to show beside it.
 *
 * Returns the reason rather than a bare boolean so the button and its hint
 * cannot disagree — a disabled control with no explanation is the thing this
 * is built to avoid.
 */
export function canPublish(state: PublishGateState): { allowed: boolean; hint: string } {
  if (!state.canWrite) return { allowed: false, hint: PUBLISH_HINT_READ_ONLY };
  if (state.enabledCount === 0) return { allowed: false, hint: PUBLISH_HINT_EMPTY };
  if (!state.hasUnpublishedChanges) {
    return { allowed: false, hint: PUBLISH_HINT_NOTHING_TO_PUBLISH };
  }
  if (!state.hasPreviewed || state.editedSincePreview) {
    return { allowed: false, hint: PUBLISH_HINT_PREVIEW_FIRST };
  }
  if (state.isBusy) return { allowed: false, hint: '' };
  return { allowed: true, hint: '' };
}

/** Whether Preview is worth offering: anything enabled, and nothing in flight. */
export function canPreview(state: Pick<PublishGateState, 'enabledCount' | 'isBusy' | 'canWrite'>) {
  return state.canWrite && state.enabledCount > 0 && !state.isBusy;
}

// --- The band constraint (FD-5) -------------------------------------------

export const BAND_ERROR = 'Good must be above average.';
export const BAND_RANGE_ERROR = `Enter a number between 0 and ${MAX_SCORE}.`;

/**
 * `null` when the two cutoffs are usable, otherwise the sentence to show.
 *
 * Checked at **equality** as well as inversion: equal cutoffs would make a
 * score both Good and Average, which is why the database refuses them too.
 */
export function bandError(bands: RubricBands): string | null {
  const good = Number.parseFloat(bands.good_min);
  const average = Number.parseFloat(bands.average_min);
  if (!inRange(good) || !inRange(average)) return BAND_RANGE_ERROR;
  if (good <= average) return BAND_ERROR;
  return null;
}

function inRange(value: number): boolean {
  return Number.isFinite(value) && value >= 0 && value <= MAX_SCORE;
}

// --- The words -------------------------------------------------------------

/** Above the list: why the order on screen is the order that matters (HR-10). */
export const RESOLUTION_ORDER_NOTE =
  'Rubrics are read in this order. The first one that matches a record wins.';

/** What the UI calls each record type, singular and plural. */
export const RECORD_NOUN: Record<RubricAppliesTo, { one: string; many: string }> = {
  organization: { one: 'Organization', many: 'Organizations' },
  account: { one: 'Account', many: 'Accounts' },
};

/** The Settings tab each record type's scorecards live under. */
export const RUBRIC_BASE: Record<RubricAppliesTo, string> = {
  organization: '/settings/health/organizations',
  account: '/settings/health/accounts',
};

/** Why nothing scores an Account yet, said where the Account default is a
 *  draft. Nothing computed an Account's health before scorecards, so the
 *  default ships unpublished and every stored score stands until it is. */
export const ACCOUNT_DRAFT_NOTE =
  'Account scores are stored, not computed, until an Account scorecard is published. Preview the default to see what each one would become, then publish it.';

/** FD-4, above the segment picker. */
export const SEGMENT_SCOPE_NOTE =
  'A segment rubric is applied to every matching record in the workspace, not only to the ones you own.';

export const MISSING_DATA_LABEL = 'When there is no data';

export const WHEN_MISSING_LABELS: Record<WhenMissing, string> = {
  exclude: 'Leave it out',
  zero: 'Count it as zero',
  neutral: 'Count it as neutral',
};

/**
 * Help text under the missing-data select.
 *
 * Says out loud that the default is what every existing score already does,
 * so an admin can tell which option is the status quo without reading a spec.
 */
export const WHEN_MISSING_HELP: Record<WhenMissing, string> = {
  exclude:
    'The component drops out and the others are rescaled, so a record is marked out of what could be measured. This is how every score already works.',
  zero: 'The component counts as nothing, and still counts towards the total.',
  neutral: 'The component counts as half, and still counts towards the total.',
};

export const PREVIEW_NOW_LABEL = 'Now';
export const PREVIEW_AFTER_LABEL = 'After this change';

/** FD-7: the exclusions in a sentence, not a footnote. */
export function overriddenSentence(count: number): string | null {
  if (count <= 0) return null;
  const records = count === 1 ? '1 record' : `${count} records`;
  const verb = count === 1 ? 'is' : 'are';
  return `${records} with a manual override ${verb} not counted, because publishing does not change them.`;
}

/** The `unscorable` count in words — a configuration mistake worth naming. */
export function unscorableSentence(count: number): string | null {
  if (count <= 0) return null;
  const records = count === 1 ? '1 record' : `${count} records`;
  const them = count === 1 ? 'it' : 'them';
  return `${records} cannot be scored by this rubric, because none of its components have data for ${them}.`;
}

/** Movers the caller may not open — counted, never named. */
export function hiddenMoversSentence(count: number | undefined): string | null {
  if (!count || count <= 0) return null;
  const records = count === 1 ? '1 record' : `${count} records`;
  const verb = count === 1 ? 'is' : 'are';
  return `${records} that moved ${verb} not listed, because you cannot open them.`;
}

/** FD-8, on a record's health breakdown. */
export function scoredByLabel(name: string, version: number): string {
  return `Scored by ${name}, version ${version}`;
}

export const PUBLISHED_BY_SYSTEM = 'Alfred';

/** "Version 3 · 27 Oct 2026 · Alice Admin" — the version-history line. */
export function versionLine(
  version: { number: number; published_at: string; published_by: string | null },
  formatDate: (iso: string) => string,
): string {
  const who = version.published_by ?? PUBLISHED_BY_SYSTEM;
  return `Version ${version.number} · ${formatDate(version.published_at)} · ${who}`;
}

// --- The editor's draft ----------------------------------------------------

/** One row of the editor: every catalogue entry, on or off. */
export interface DraftRow {
  key: string;
  enabled: boolean;
  /** A string, so a half-typed weight is the user's text and not a rounded number. */
  weight: string;
  when_missing: WhenMissing;
  settings: Record<string, number>;
}

/**
 * The editor's starting rows: **every** applicable catalogue entry, with the
 * stored ones switched on.
 *
 * The API sends only the enabled components — a stored row *is* an enabled one
 * — so the editor cannot be a map of the response. It is the catalogue with
 * the response laid over it, which is also the only way an admin can see what
 * they are *not* measuring. A scorecard you can only add to by remembering
 * what exists is not a scorecard you can reason about.
 *
 * An entry with no stored row takes the catalogue's own defaults, so switching
 * it on starts from something sensible rather than from zero.
 */
export function draftFromRubric(
  catalogue: CatalogueEntry[],
  appliesTo: 'organization' | 'account',
  components: readonly { key: string; weight: string; when_missing: WhenMissing; settings: Record<string, SettingValue> }[],
): DraftRow[] {
  const stored = new Map(components.map((row) => [row.key, row]));
  return entriesFor(catalogue, appliesTo).map((entry) => {
    const row = stored.get(entry.key);
    return {
      key: entry.key,
      enabled: Boolean(row),
      weight: row?.weight ?? entry.default_weight,
      when_missing: row?.when_missing ?? 'exclude',
      settings: settingsWithDefaults(entry, row?.settings),
    };
  });
}

/** The enabled rows, in the order shown, as `PUT .../components/` wants them. */
export function toWriteRows(draft: readonly DraftRow[]) {
  return draft
    .filter((row) => row.enabled)
    .map((row, index) => ({
      key: row.key,
      weight: row.weight,
      when_missing: row.when_missing,
      settings: row.settings,
      position: index,
    }));
}

export function enabledCount(draft: readonly DraftRow[]): number {
  return draft.reduce((count, row) => count + (row.enabled ? 1 : 0), 0);
}

/** The shares of the enabled rows only — a switched-off row has no share. */
export function draftShares(draft: readonly DraftRow[]): Record<string, number> {
  return shareOf(draft.filter((row) => row.enabled));
}

/**
 * Whether every enabled row is one the server will accept.
 *
 * Checked before the request rather than after: the server refuses a weight of
 * zero and an out-of-range threshold, and a round trip to be told what the
 * field beside you could have said is a worse way to learn it. Its refusals
 * are still shown verbatim when they arrive — this is a first pass, not a
 * replacement for them.
 */
export function draftErrors(
  catalogue: CatalogueEntry[],
  draft: readonly DraftRow[],
): Record<string, string> {
  const byKey = new Map(catalogue.map((entry) => [entry.key, entry]));
  const errors: Record<string, string> = {};
  for (const row of draft) {
    if (!row.enabled) continue;
    if (!isWeightValid(row.weight)) {
      errors[row.key] = WEIGHT_ERROR;
      continue;
    }
    const entry = byKey.get(row.key);
    for (const field of entry?.settings ?? []) {
      const problem = settingError(field, row.settings[field.key]);
      if (problem) {
        errors[row.key] = problem;
        break;
      }
    }
  }
  return errors;
}

// --- List order ------------------------------------------------------------

/**
 * The order resolution reads them in: the default first, then segment
 * scorecards by priority descending (HR-10).
 *
 * Derived here from `is_default` and `priority` rather than trusting the order
 * the array arrived in. The API does send them this way, and relying on that
 * would make the list's order a fact about a network response instead of a
 * fact about the data — untestable, and silently wrong the day a caller maps
 * or filters the list on the way in. The order on this screen *is* the
 * explanation of which scorecard wins, so it is worth deriving.
 *
 * Archived rows sort last whatever their priority: they explain nothing about
 * what is scoring the book now.
 */
export function orderForResolution<T extends { is_default: boolean; priority: number; is_archived: boolean; name: string }>(
  rubrics: readonly T[],
): T[] {
  return [...rubrics].sort((a, b) => {
    if (a.is_archived !== b.is_archived) return a.is_archived ? 1 : -1;
    if (a.is_default !== b.is_default) return a.is_default ? -1 : 1;
    if (a.priority !== b.priority) return b.priority - a.priority;
    // Two live segment rubrics cannot share a priority — the database refuses
    // it — so this only ever breaks a tie between archived ones.
    return a.name.localeCompare(b.name);
  });
}

/** "Version 3 · 27 Oct" for a list row, or the draft word. */
export function statusLine(
  rubric: { status: RubricStatus; latest_version: { number: number } | null },
): string {
  if (rubric.status === 'draft' || !rubric.latest_version) return 'Draft — not scoring anything yet';
  return `Version ${rubric.latest_version.number}`;
}

export const UNPUBLISHED_BADGE = 'Unpublished changes';
export const DRAFT_BADGE = 'Draft';
export const ARCHIVED_BADGE = 'Archived';
export const DEFAULT_BADGE = 'Default';

// --- Version diffs (Task 6) ------------------------------------------------

export interface ComponentDiff {
  key: string;
  label: string;
  kind: 'added' | 'removed' | 'reweighted' | 'threshold' | 'policy';
}

/**
 * What changed between two frozen versions. Computed here; the API stores none.
 *
 * Deliberately not one "changed" bucket: "support tickets changed" does not
 * say whether somebody switched it on, switched it off or doubled its weight,
 * and those are different decisions to have to explain a year later.
 */
export function diffVersions(
  newer: { components: { key: string; label: string; weight: string; when_missing: WhenMissing; settings: Record<string, SettingValue> }[] },
  older:
    | { components: { key: string; label: string; weight: string; when_missing: WhenMissing; settings: Record<string, SettingValue> }[] }
    | undefined,
): ComponentDiff[] {
  if (!older) return [];
  const was = new Map(older.components.map((row) => [row.key, row]));
  const now = new Map(newer.components.map((row) => [row.key, row]));
  const diffs: ComponentDiff[] = [];

  for (const row of newer.components) {
    const before = was.get(row.key);
    if (!before) {
      diffs.push({ key: row.key, label: row.label, kind: 'added' });
      continue;
    }
    if (weightValue(before.weight) !== weightValue(row.weight)) {
      diffs.push({ key: row.key, label: row.label, kind: 'reweighted' });
      continue;
    }
    if (before.when_missing !== row.when_missing) {
      diffs.push({ key: row.key, label: row.label, kind: 'policy' });
      continue;
    }
    if (!sameSettings(before.settings, row.settings)) {
      diffs.push({ key: row.key, label: row.label, kind: 'threshold' });
    }
  }
  for (const row of older.components) {
    if (!now.has(row.key)) {
      diffs.push({ key: row.key, label: row.label, kind: 'removed' });
    }
  }
  return diffs;
}

export const DIFF_LABELS: Record<ComponentDiff['kind'], string> = {
  added: 'Added',
  removed: 'Removed',
  reweighted: 'Re-weighted',
  threshold: 'Threshold changed',
  policy: 'Missing-data rule changed',
};

function sameSettings(a: Record<string, SettingValue>, b: Record<string, SettingValue>): boolean {
  const keys = new Set([...Object.keys(a ?? {}), ...Object.keys(b ?? {})]);
  for (const key of keys) {
    if ((a ?? {})[key] !== (b ?? {})[key]) return false;
  }
  return true;
}

// --- Catalogue helpers -----------------------------------------------------

/** The entries that can score this record type, in catalogue order. */
export function entriesFor(
  catalogue: CatalogueEntry[],
  appliesTo: 'organization' | 'account',
): CatalogueEntry[] {
  return catalogue.filter((entry) => entry.applies_to.includes(appliesTo));
}

/** The settings an entry declares, filled in from its own defaults. */
export function settingsWithDefaults(
  entry: CatalogueEntry,
  stored: Record<string, SettingValue> | undefined,
): Record<string, number> {
  const filled: Record<string, number> = {};
  for (const field of entry.settings) {
    const value = stored?.[field.key];
    filled[field.key] = typeof value === 'number' ? value : field.default;
  }
  return filled;
}

/** `null` when a threshold is usable, otherwise the sentence to show. */
export function settingError(field: CatalogueSettingFieldLike, value: number): string | null {
  if (!Number.isInteger(value)) return `${field.label} must be a whole number.`;
  if (value < field.min || value > field.max) {
    return `${field.label} must be between ${field.min} and ${field.max}.`;
  }
  return null;
}

type CatalogueSettingFieldLike = { label: string; min: number; max: number };
