/**
 * The At risk list: the records most likely to churn, and why
 * (`GET /api/v1/health/at-risk/`, live health delivery 5). No React here.
 *
 * Each row says where its number came from. `model` is the workspace's own
 * churn model; `estimate` is the stated-assumption rule every workspace has
 * from day one. The screen never presents an estimate as a prediction.
 */

import type { HealthBand, RubricAppliesTo } from './rubricTypes';

export type AtRiskSource = 'model' | 'estimate';

export interface AtRiskDriver {
  label: string;
  weight: number;
}

export interface AtRiskRow {
  id: number;
  name: string;
  /** 0–1. */
  probability: number;
  source: AtRiskSource;
  drivers: AtRiskDriver[];
  health_score: string;
  health_category: HealthBand;
  renewal_date: string | null;
  owner: { id: number; name: string } | null;
}

export interface AtRiskResponse {
  applies_to: RubricAppliesTo;
  threshold: number;
  /** The whole list, not only the rows sent. */
  count: number;
  results: AtRiskRow[];
}

export const AT_RISK_LIMIT = 100;

export const atRiskPath = (appliesTo: RubricAppliesTo): string =>
  `/health/at-risk/?applies_to=${appliesTo}&limit=${AT_RISK_LIMIT}`;

/** "81%": a probability the way a person says it. */
export const chanceOf = (probability: number): string => `${Math.round(probability * 100)}%`;

export const SOURCE_LABEL: Record<AtRiskSource, string> = {
  model: 'Model',
  estimate: 'Estimate',
};

export const SOURCE_NOTE: Record<AtRiskSource, string> = {
  model: 'From this workspace’s own churn model, trained on its history.',
  estimate: 'A rule of thumb from health, contact and stage. Not a prediction.',
};

/** "Poor health · No contact in 75 days" */
export const driversLine = (drivers: readonly AtRiskDriver[]): string =>
  drivers.map((driver) => driver.label).join(' · ');

export const recordPath = (appliesTo: RubricAppliesTo, id: number): string =>
  appliesTo === 'account' ? `/accounts/${id}` : `/organizations/${id}`;

/**
 * Organizations narrowed to the book the page's filter bar shows. `bookIds`
 * null means no filter is on (or the book has not loaded): every row stays.
 */
export function withinBook(rows: readonly AtRiskRow[], bookIds: ReadonlySet<string> | null): AtRiskRow[] {
  if (bookIds === null) return [...rows];
  return rows.filter((row) => bookIds.has(String(row.id)));
}

/** "3 organizations at risk" / "1 account at risk" / "No organizations at risk" */
export function countLine(count: number, appliesTo: RubricAppliesTo): string {
  const noun = appliesTo === 'account' ? 'account' : 'organization';
  if (count === 0) return `No ${noun}s at risk`;
  return `${count} ${noun}${count === 1 ? '' : 's'} at risk`;
}

export const AT_RISK_INTRO =
  'Ranked by chance of churning in the next 90 days. Refreshed every night.';
export const AT_RISK_EMPTY_DETAIL = 'Nothing is at or above a 25% chance of churning.';
export const ACCOUNTS_FILTER_NOTE = 'The filters above apply to organizations.';
