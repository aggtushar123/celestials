import { describe, expect, it } from 'vitest';
import { JIRA_TICKETS, MODULE_CATALOGUE } from './moduleFixtures';
import {
  FLAG_ERROR,
  NAME_ERROR,
  SAME_VALUES_ERROR,
  isModuleKey,
  lockedPresetsSentence,
  moduleDraftFromRubric,
  moduleErrors,
  moduleSentence,
  moduleWriteRows,
  newModule,
  settingsOf,
} from './moduleText';
import type { ModuleDraft } from './moduleText';
import { WEIGHT_ERROR } from './rubricText';

const stored = (key: string, settings: Record<string, number | string>, weight = '2.0') => ({
  key,
  weight,
  when_missing: 'neutral' as const,
  settings,
});

const own = (patch: Partial<ModuleDraft['form']> = {}, weight = '1.0'): ModuleDraft => {
  const draft = newModule([], 1);
  return { ...draft, weight, form: { ...draft.form, name: 'Renewal chatter', ...patch } };
};

const errorOf = (draft: ModuleDraft) => moduleErrors(MODULE_CATALOGUE, [draft])[draft.key];

describe('moduleText: the draft', () => {
  it('knows a module by its key', () => {
    expect(isModuleKey('signal:jira_ticket_volume')).toBe(true);
    expect(isModuleKey('ai_pulse')).toBe(false);
  });

  it('lists the connector modules on offer, off until stored, and leaves out the locked ones', () => {
    const draft = moduleDraftFromRubric(MODULE_CATALOGUE, [stored('ai_pulse', {})]);
    expect(draft.map((row) => [row.key, row.preset, row.enabled])).toEqual([['signal:jira_ticket_volume', true, false]]);
    expect(draft[0].form).toMatchObject({ name: 'Jira: tickets opened', window_days: '30', bad_at: '10', good_at: '0' });
    expect(draft[0].description).toBe('Tickets opened in Jira in the last 30 days. Fewer is healthier.');
  });

  it('reads a stored module with its own weight, rule and thresholds', () => {
    const [row] = moduleDraftFromRubric(MODULE_CATALOGUE, [stored('signal:jira_ticket_volume', { ...JIRA_TICKETS, bad_at: 25 })]);
    expect([row.enabled, row.weight, row.when_missing, row.form.bad_at]).toEqual([true, '2.0', 'neutral', '25']);
  });

  it('keeps a stored connector module whose connector is gone, and says why it is locked', () => {
    const settings = { ...JIRA_TICKETS, name: 'Zendesk: tickets opened', source: 'zendesk' };
    const draft = moduleDraftFromRubric(MODULE_CATALOGUE, [stored('signal:zendesk_ticket_volume', settings)]);
    const zendesk = draft.find((row) => row.key === 'signal:zendesk_ticket_volume');
    expect([zendesk?.enabled, zendesk?.unavailable]).toEqual([true, 'Connect Zendesk first']);
  });

  it('puts the workspace’s own modules after the connector ones, always on', () => {
    const mine = stored('signal:c_abc', { name: 'Renewal chatter', source: '', kind: 'email', measure: 'days_since_last', bad_at: 45, good_at: 7 });
    const draft = moduleDraftFromRubric(MODULE_CATALOGUE, [mine]);
    expect(draft.map((row) => row.key)).toEqual(['signal:jira_ticket_volume', 'signal:c_abc']);
    expect([draft[1].preset, draft[1].enabled, draft[1].form.name]).toEqual([false, true, 'Renewal chatter']);
  });

  it('is empty on a server with no module catalogue', () => {
    expect(moduleDraftFromRubric(null, [stored('ai_pulse', {})])).toEqual([]);
  });

  it('says once what to connect for the rest, or nothing when all are on offer', () => {
    expect(lockedPresetsSentence(MODULE_CATALOGUE)).toBe(
      'More modules come with Zendesk and Slack. Connect one in Settings › Connections.',
    );
    const all = { ...MODULE_CATALOGUE, presets: MODULE_CATALOGUE.presets.slice(0, 1) };
    expect(lockedPresetsSentence(all)).toBeNull();
    expect(lockedPresetsSentence(null)).toBeNull();
  });

  it('gives a new module a key no other row has', () => {
    const first = newModule([], 100);
    const second = newModule([first.key], 100);
    expect(first.key).toMatch(/^signal:c_[a-z0-9]+$/);
    expect(second.key).not.toBe(first.key);
    expect([first.preset, first.enabled, first.form.measure]).toEqual([false, true, 'count']);
  });
});

describe('moduleText: the rules, said before the save', () => {
  it('passes a complete module', () => {
    expect(errorOf(own())).toBeUndefined();
  });

  it('refuses each incomplete or out-of-range part in the server’s words', () => {
    expect(errorOf(own({ name: '  ' }))).toBe(NAME_ERROR);
    expect(errorOf(own({ name: 'x'.repeat(81) }))).toBe('Keep the name to 80 characters.');
    expect(errorOf(own({}, '0'))).toBe(WEIGHT_ERROR);
    expect(errorOf(own({ window_days: '91' }))).toBe('The window must be between 1 and 90.');
    expect(errorOf(own({ window_days: '7.5' }))).toBe('The window must be a whole number.');
    expect(errorOf(own({ bad_at: 'many' }))).toBe('Scores zero at must be a number.');
    expect(errorOf(own({ good_at: '1001' }))).toBe('Scores full marks at must be between 0 and 1000.');
    expect(errorOf(own({ bad_at: '3', good_at: '3' }))).toBe(SAME_VALUES_ERROR);
    expect(errorOf(own({ measure: 'flagged' }))).toBe(FLAG_ERROR);
  });

  it('takes decimals for sentiment only, and no window for recency', () => {
    expect(errorOf(own({ measure: 'avg_sentiment', bad_at: '-0.5', good_at: '0.5' }))).toBeUndefined();
    expect(errorOf(own({ measure: 'count', bad_at: '0.5', good_at: '2' }))).toBe('Scores zero at must be a whole number.');
    expect(errorOf(own({ measure: 'days_since_last', window_days: '', bad_at: '45', good_at: '7' }))).toBeUndefined();
  });

  it('does not judge a connector module that is switched off', () => {
    const [off] = moduleDraftFromRubric(MODULE_CATALOGUE, []);
    expect(moduleErrors(MODULE_CATALOGUE, [{ ...off, weight: '0' }])).toEqual({});
  });
});

describe('moduleText: what is saved and how it reads', () => {
  it('sends only the fields the measure has, as numbers', () => {
    expect(settingsOf(own({ name: '  Renewal   chatter ' }).form)).toEqual({
      name: 'Renewal chatter', source: '', kind: '', measure: 'count', window_days: 30, bad_at: 10, good_at: 0,
    });
    expect(settingsOf(own({ measure: 'flagged', flag: 'p1_ticket' }).form).flag).toBe('p1_ticket');
    const recency = settingsOf(own({ measure: 'days_since_last', bad_at: '45', good_at: '7' }).form);
    expect('window_days' in recency || 'flag' in recency).toBe(false);
  });

  it('writes the enabled modules after the catalogue rows', () => {
    const [off] = moduleDraftFromRubric(MODULE_CATALOGUE, []);
    const rows = moduleWriteRows([off, own()], 2);
    expect(rows).toHaveLength(1);
    expect([rows[0].key, rows[0].position, rows[0].weight, rows[0].when_missing]).toEqual([own().key, 2, '1.0', 'exclude']);
  });

  it('reads a definition back as a sentence', () => {
    const [jira] = moduleDraftFromRubric(MODULE_CATALOGUE, []);
    expect(moduleSentence(MODULE_CATALOGUE, jira.form)).toBe(
      'Counts tickets from Jira over the last 30 days. 10 scores zero and 0 scores full marks.',
    );
    expect(moduleSentence(MODULE_CATALOGUE, own({ measure: 'flagged', flag: 'cancellation_intent', kind: 'email' }).form)).toBe(
      'Counts emails flagged “Cancellation language” over the last 30 days. 10 scores zero and 0 scores full marks.',
    );
    expect(moduleSentence(MODULE_CATALOGUE, own({ measure: 'days_since_last', kind: 'email', bad_at: '45', good_at: '7' }).form)).toBe(
      'Counts the days since the last of the emails. 45 scores zero and 7 scores full marks.',
    );
    expect(moduleSentence(MODULE_CATALOGUE, own({ measure: 'avg_sentiment', bad_at: '-0.5', good_at: '0.5' }).form)).toBe(
      'Averages the sentiment of signals over the last 30 days, from -1 to 1. -0.5 scores zero and 0.5 scores full marks.',
    );
  });
});
