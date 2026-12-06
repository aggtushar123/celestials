// Jira project choice (backend docs/API_CONTRACTS.md "Jira project choice:
// ask which, or make one", 2026-10-18): a jira.create step with no project
// asks which, offers the runner's projects, or offers to make one. Kept free
// of React. No em dash.
import { ApiError } from '../../lib/apiClient';
import type { Bundle, BundleStep, StepFields } from './bundleTypes';

export const JIRA_PROJECT = {
  /** The server's question, used when an older backend sends none. */
  ASK: 'Which Jira project should this ticket go in?',
  CHOICES: 'Jira projects',
  NONE_YET: 'You have no Jira projects yet. Make one for these tickets.',
  CANT_CREATE: "You have no Jira projects to choose from, and you can't create one here. Ask an admin to make one, then open this again.",
  NAME: 'Project name',
  KEY: 'Project key',
  KEY_HINT: '2 to 10 capital letters or digits, starting with a letter. Issue keys start with it.',
  CREATE: 'Create project',
  CREATING: 'Creating…',
  CREATE_FAILED: "Couldn't create the project. Try again.",
} as const;

/** A waiting or failed jira.create step whose runner must choose or make a project. */
export function needsProject(step: BundleStep): boolean {
  return step.kind === 'jira.create' && (step.status === 'proposed' || step.status === 'failed') && step.preview.jira?.needs_project === true;
}

/** A key as typed: capitals only, at most 10. */
export function keyOf(text: string): string {
  return text.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 10);
}

export interface CreateRefusal {
  form: string | null;
  fields: { name?: string; key?: string };
  /** 404: the bundle or step is gone for this reader. */
  lost: boolean;
}

const firstOf = (value: unknown): string | undefined => (Array.isArray(value) && typeof value[0] === 'string' ? value[0] : undefined);

/** A refused create: the field errors (400), else the server's sentence. */
export function readCreateRefusal(err: unknown): CreateRefusal {
  const out: CreateRefusal = { form: null, fields: {}, lost: false };
  if (!(err instanceof ApiError) || typeof err.body !== 'object' || err.body === null) return { ...out, form: JIRA_PROJECT.CREATE_FAILED };
  if (err.status === 404) return { ...out, lost: true };
  const body = err.body as Record<string, unknown>;
  const name = firstOf(body.name);
  const key = firstOf(body.key);
  if (name) out.fields.name = name;
  if (key) out.fields.key = key;
  if (name || key) return out;
  const other = Object.values(body).map(firstOf).find(Boolean);
  if (typeof body.detail === 'string') return { ...out, form: body.detail };
  return { ...out, form: other ?? JIRA_PROJECT.CREATE_FAILED };
}

/** A create refused because the step changed, or Jira may have made it
 *  (409s, JIRA_UNCONFIRMED): the bundle is read again, the sentence kept. */
export function isStaleCreate(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false;
  const code = typeof err.body === 'object' && err.body !== null ? (err.body as Record<string, unknown>).code : undefined;
  return err.status === 409 || code === 'JIRA_UNCONFIRMED';
}

/** The made project's step fields, to carry into the panel's draft. */
export function projectFieldsOf(bundle: Bundle, stepId: number): StepFields {
  const fields = bundle.steps.find((s) => s.id === stepId)?.fields ?? {};
  const out: StepFields = { project: fields.project ?? '' };
  if ('issue_type' in fields) out.issue_type = fields.issue_type;
  return out;
}
