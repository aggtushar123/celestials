/**
 * Health modules in the scorecard editor: their draft, their rules and their
 * words. No React, no store.
 *
 * A module is a scorecard component a workspace defines over its own signals
 * (live health, delivery 3). Its key starts `signal:` and its `settings` are
 * its whole definition, so it is saved through the same `PUT .../components/`
 * as every other row and shares the weight total with them.
 *
 * Numbers are held as the text the person typed, like a weight, and become
 * numbers only in `moduleWriteRows`.
 */

import { WEIGHT_ERROR, isWeightValid } from './rubricText';
import type {
  ComponentWriteRow,
  ModuleCatalogue,
  ModuleMeasure,
  ModuleSettings,
  SettingValue,
  WhenMissing,
} from './rubricTypes';

export const MODULE_PREFIX = 'signal:';

export const isModuleKey = (key: string): boolean => key.startsWith(MODULE_PREFIX);

/** A module's definition as the form holds it. */
export interface ModuleForm {
  name: string;
  source: string;
  kind: string;
  measure: string;
  flag: string;
  window_days: string;
  bad_at: string;
  good_at: string;
}

export interface ModuleDraft {
  key: string;
  /** A connector module (a preset) is switched on and off; a workspace's own
   *  is added and removed, so it is always on. */
  preset: boolean;
  enabled: boolean;
  weight: string;
  when_missing: WhenMissing;
  form: ModuleForm;
  /** A preset's own description, and why it cannot be used, if it cannot. */
  description: string;
  unavailable: string;
}

const text = (value: SettingValue | undefined, fallback = ''): string =>
  value === undefined || value === null ? fallback : String(value);

function formFrom(settings: Record<string, SettingValue> | ModuleSettings): ModuleForm {
  const stored = settings as Record<string, SettingValue | undefined>;
  return {
    name: text(stored.name),
    source: text(stored.source),
    kind: text(stored.kind),
    measure: text(stored.measure, 'count'),
    flag: text(stored.flag),
    window_days: text(stored.window_days, '30'),
    bad_at: text(stored.bad_at),
    good_at: text(stored.good_at),
  };
}

/**
 * The modules this scorecard shows: every connector module that is on or
 * could be switched on, then the workspace's own in the order stored.
 * A preset that is neither on nor available is left to `lockedPresets`.
 */
export function moduleDraftFromRubric(
  catalogue: ModuleCatalogue | null,
  components: readonly { key: string; weight: string; when_missing: WhenMissing; settings: Record<string, SettingValue> }[],
): ModuleDraft[] {
  const stored = new Map(components.filter((row) => isModuleKey(row.key)).map((row) => [row.key, row]));
  const presets = catalogue?.presets ?? [];
  const rows: ModuleDraft[] = [];
  for (const preset of presets) {
    const row = stored.get(preset.key);
    if (!row && !preset.available) continue;
    rows.push({
      key: preset.key,
      preset: true,
      enabled: Boolean(row),
      weight: row?.weight ?? preset.default_weight,
      when_missing: row?.when_missing ?? 'exclude',
      form: formFrom(row?.settings ?? preset.settings),
      description: preset.description,
      unavailable: preset.available ? '' : preset.unavailable_reason,
    });
  }
  const presetKeys = new Set(presets.map((preset) => preset.key));
  for (const row of stored.values()) {
    if (presetKeys.has(row.key)) continue;
    rows.push({
      key: row.key,
      preset: false,
      enabled: true,
      weight: row.weight,
      when_missing: row.when_missing,
      form: formFrom(row.settings),
      description: '',
      unavailable: '',
    });
  }
  return rows;
}

/** What to connect to get the connector modules that are not on offer yet,
 *  each named once, or null when every one is. */
export function lockedPresetsSentence(catalogue: ModuleCatalogue | null): string | null {
  const reasons = new Set(
    (catalogue?.presets ?? []).filter((preset) => !preset.available).map((preset) => preset.unavailable_reason),
  );
  if (reasons.size === 0) return null;
  const names = [...reasons].map((reason) => reason.replace(/^Connect /, '').replace(/ first$/, ''));
  return `More modules come with ${listOf(names)}. Connect one in Settings › Connections.`;
}

function listOf(items: string[]): string {
  if (items.length <= 1) return items.join('');
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`;
}

/** A new module of the workspace's own, with a key no row here uses. */
export function newModule(taken: readonly string[], seed: number = Date.now()): ModuleDraft {
  let n = seed;
  let key = `${MODULE_PREFIX}c_${n.toString(36)}`;
  while (taken.includes(key)) key = `${MODULE_PREFIX}c_${(++n).toString(36)}`;
  return {
    key,
    preset: false,
    enabled: true,
    weight: '1.0',
    when_missing: 'exclude',
    form: { name: '', source: '', kind: '', measure: 'count', flag: '', window_days: '30', bad_at: '10', good_at: '0' },
    description: '',
    unavailable: '',
  };
}

export const measureOf = (catalogue: ModuleCatalogue | null, value: string): ModuleMeasure | undefined =>
  catalogue?.measures.find((measure) => measure.value === value);

export const hasWindow = (measure: string): boolean => measure !== 'days_since_last';
export const hasFlag = (measure: string): boolean => measure === 'flagged';
const wholeOnly = (measure: string): boolean => measure !== 'avg_sentiment';

const NUMBER = /^-?\d+(\.\d+)?$/;

function boundError(label: string, raw: string, low: number, high: number, whole: boolean): string | null {
  const trimmed = raw.trim();
  if (!NUMBER.test(trimmed)) return `${label} must be a number.`;
  const value = Number(trimmed);
  if (whole && !Number.isInteger(value)) return `${label} must be a whole number.`;
  if (value < low || value > high) return `${label} must be between ${low} and ${high}.`;
  return null;
}

export const BAD_AT_LABEL = 'Scores zero at';
export const GOOD_AT_LABEL = 'Scores full marks at';
export const NAME_ERROR = 'Give the module a name.';
export const SAME_VALUES_ERROR = 'The two values must differ, or every record scores the same.';
export const FLAG_ERROR = 'Choose which risk flag to count.';

/** The first problem with each enabled module, by key. The server's own
 *  rules, said before the save rather than after. */
export function moduleErrors(catalogue: ModuleCatalogue | null, drafts: readonly ModuleDraft[]): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const draft of drafts) {
    if (!draft.enabled) continue;
    const problem = moduleError(catalogue, draft);
    if (problem) errors[draft.key] = problem;
  }
  return errors;
}

function moduleError(catalogue: ModuleCatalogue | null, draft: ModuleDraft): string | null {
  const { form } = draft;
  if (!isWeightValid(draft.weight)) return WEIGHT_ERROR;
  if (!form.name.trim()) return NAME_ERROR;
  const nameMax = catalogue?.name_max ?? 80;
  if (form.name.trim().length > nameMax) return `Keep the name to ${nameMax} characters.`;
  const measure = measureOf(catalogue, form.measure);
  if (!measure) return 'Choose what to measure.';
  if (hasFlag(form.measure) && !form.flag) return FLAG_ERROR;
  if (hasWindow(form.measure)) {
    const window = boundError('The window', form.window_days, 1, catalogue?.horizon_days ?? 90, true);
    if (window) return window;
  }
  const whole = wholeOnly(form.measure);
  const bad = boundError(BAD_AT_LABEL, form.bad_at, measure.min, measure.max, whole);
  if (bad) return bad;
  const good = boundError(GOOD_AT_LABEL, form.good_at, measure.min, measure.max, whole);
  if (good) return good;
  if (Number(form.bad_at) === Number(form.good_at)) return SAME_VALUES_ERROR;
  return null;
}

/** The definition the API stores: only the fields this measure has. */
export function settingsOf(form: ModuleForm): ModuleSettings {
  const settings: ModuleSettings = {
    name: form.name.trim().replace(/\s+/g, ' '),
    source: form.source,
    kind: form.kind,
    measure: form.measure,
    bad_at: Number(form.bad_at),
    good_at: Number(form.good_at),
  };
  if (hasFlag(form.measure)) settings.flag = form.flag;
  if (hasWindow(form.measure)) settings.window_days = Number(form.window_days);
  return settings;
}

/** The enabled modules as `PUT .../components/` rows, placed after `offset`
 *  catalogue rows. */
export function moduleWriteRows(drafts: readonly ModuleDraft[], offset: number): ComponentWriteRow[] {
  return drafts
    .filter((draft) => draft.enabled)
    .map((draft, index) => ({
      key: draft.key,
      weight: draft.weight,
      when_missing: draft.when_missing,
      settings: { ...settingsOf(draft.form) },
      position: offset + index,
    }));
}

const labelOf = (options: readonly { value: string; label: string }[] | undefined, value: string): string =>
  options?.find((option) => option.value === value)?.label ?? value;

/**
 * What a module measures, in one sentence, so a definition made of dropdowns
 * can be read back and explained: "Counts tickets from Jira over the last 30
 * days. 10 scores zero and 0 scores full marks."
 */
export function moduleSentence(catalogue: ModuleCatalogue | null, form: ModuleForm): string {
  const kind = form.kind ? labelOf(catalogue?.kinds, form.kind).toLowerCase() : 'signals';
  const source = form.source ? ` from ${labelOf(catalogue?.sources, form.source)}` : '';
  const window = `over the last ${form.window_days || '…'} days`;
  let what: string;
  switch (form.measure) {
    case 'flagged':
      what = `Counts ${kind}${source} flagged “${labelOf(catalogue?.flags, form.flag) || '…'}” ${window}.`;
      break;
    case 'avg_sentiment':
      what = `Averages the sentiment of ${kind}${source} ${window}, from -1 to 1.`;
      break;
    case 'days_since_last':
      what = `Counts the days since the last of the ${kind}${source}.`;
      break;
    default:
      what = `Counts ${kind}${source} ${window}.`;
  }
  return `${what} ${form.bad_at || '…'} scores zero and ${form.good_at || '…'} scores full marks.`;
}

export const MODULES_INTRO =
  'Measures built from what your connected tools report. Each one counts toward the score by its weight, like the components above.';
export const MODULES_EMPTY = 'No modules yet. Add one to measure something the components above do not.';
export const ADD_MODULE = 'Add a module';
/** "A record with nothing from this source in the last 365 days has no data for this module." */
export const sourceUnmeasuredNote = (horizonDays: number): string =>
  `A record with nothing from this source in the last ${horizonDays} days has no data for this module.`;
