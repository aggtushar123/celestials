// Test-only: jira.create steps with no project (Jira project choice,
// 2026-10-18; backend docs/API_CONTRACTS.md "Jira project choice: ask
// which, or make one") and the POST .../jira-project/ route in front of
// stubGuided. Fake projects only; nothing is sent anywhere. No em dash.
import { vi } from 'vitest';
import type { JiraPreview, JiraProjectChoice } from './agentTypes';
import type { Bundle, BundleStep } from './bundleTypes';
import { JIRA_PROJECT } from './jiraProject';
import { bundle, step } from './testBundleFixtures';
import { stubGuided, type GuidedStub } from './testGuided';

export const PROJECTS: JiraProjectChoice[] = [
  { key: 'KAN', name: 'Kanban board' },
  { key: 'SUP', name: 'Support' },
];

const JIRA: JiraPreview = { site: 'acme.atlassian.net', project: '', issue_type: 'Task', summary: 'Login loop after password reset', excerpt: 'Nobody can log in.', priority: null, assignee: null, as: 'Jira Bot', as_you: false };

export function jiraStep(over: Partial<JiraPreview> = {}, rest: Partial<BundleStep> = {}): BundleStep {
  return step({
    id: 951,
    position: 1,
    kind: 'jira.create',
    label: 'Create a Jira issue',
    title: 'Log the login loop',
    outside: true,
    irreversible: true,
    question: JIRA_PROJECT.ASK,
    fields: { project: '', issue_type: { id: '', name: 'Task' }, summary: 'Login loop after password reset', description: 'Nobody can log in.', priority: null, assignee: null },
    editable: ['project', 'issue_type', 'summary', 'description', 'priority', 'assignee'],
    preview: { jira: { ...JIRA, needs_project: true, project_choices: PROJECTS, can_create_project: false, suggested_project: null, ...over } },
    ...rest,
  });
}

/** No projects yet, and the runner may make one. */
export const MAY_CREATE: Partial<JiraPreview> = { project_choices: [], can_create_project: true, suggested_project: { name: 'Customer Escalations', key: 'CE' } };

/** A guided bundle asking which project its one Jira step goes in. */
export function guidedJira(over: Partial<JiraPreview> = {}, rest: Partial<BundleStep> = {}): Bundle {
  const s = jiraStep(over, rest);
  return bundle({ id: 950, title: 'Log the login loop', guided: true, priority: 'normal', next_step: s.status === 'proposed' ? s.id : null, can_stop: true, routed_to: 'person', steps: [s] });
}

/** The same step in a checklist bundle. */
export function panelJira(over: Partial<JiraPreview> = {}, rest: Partial<BundleStep> = {}): Bundle {
  return { ...guidedJira(over, rest), id: 960, guided: false, next_step: null, can_stop: false, steps: [{ ...jiraStep(over, rest), question: JIRA_PROJECT.ASK }] };
}

export interface JiraProjectStub extends GuidedStub {
  /** The next create answers this instead, once. */
  refuseCreate?: { status: number; body: unknown };
}

const json = (status: number, body: unknown) => {
  const copy = JSON.parse(JSON.stringify(body)) as unknown;
  return { ok: status >= 200 && status < 300, status, json: async () => copy };
};

/** stubGuided, plus POST .../steps/<id>/jira-project/: the made key becomes the step's project. */
export function stubJiraProject(stub: JiraProjectStub = {}) {
  const base = stubGuided(stub);
  let refuse = stub.refuseCreate ?? null;
  const spy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input)).pathname.replace(/^\/api\/v1/, '');
    const made = /^\/agents\/bundles\/(\d+)\/steps\/(\d+)\/jira-project\/$/.exec(path);
    if (made && init?.method === 'POST') {
      if (refuse) {
        const answer = refuse;
        refuse = null;
        return json(answer.status, answer.body);
      }
      const b = base.bundles.get(Number(made[1]));
      const s = b?.steps.find((x) => x.id === Number(made[2]));
      if (!b || !s?.preview.jira) return json(404, { code: 'NO_SUCH_BUNDLE', detail: 'No such bundle.' });
      const body = JSON.parse(String(init.body)) as { key: string };
      s.fields = { ...s.fields, project: body.key, issue_type: { id: '', name: 'Task' } };
      s.preview.jira = { ...s.preview.jira, project: body.key, needs_project: false, project_choices: [], can_create_project: false, suggested_project: null };
      s.question = b.guided ? 'Next: Log the login loop. Should I go ahead?' : null;
      s.edited = true;
      return json(201, { bundle: b });
    }
    return base.spy(input, init);
  });
  vi.stubGlobal('fetch', spy);
  return { ...base, spy };
}

/** The bodies of the project creates sent. */
export const creates = (spy: ReturnType<typeof vi.fn>) =>
  spy.mock.calls.filter(([url, init]) => String(url).endsWith('/jira-project/') && (init as RequestInit | undefined)?.method === 'POST').map(([, init]) => JSON.parse(String((init as RequestInit).body)) as unknown);
