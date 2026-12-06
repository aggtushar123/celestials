import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { ApiError } from '../../lib/apiClient';
import { GUIDED } from '../../features/agents/guidedText';
import { JIRA_PROJECT, keyOf, needsProject, readCreateRefusal } from '../../features/agents/jiraProject';
import { MAY_CREATE, PROJECTS, creates, guidedJira, jiraStep, panelJira, stubJiraProject } from '../../features/agents/testJiraProject';
import { stepRuns } from '../../features/agents/testGuided';
import { renderWork } from '../../pages/work/testPages';
import { resetViewport } from '../../test/viewport';
import { JiraProjectChoice } from './JiraProjectChoice';

const runs = (spy: ReturnType<typeof vi.fn>) =>
  spy.mock.calls.filter(([url, init]) => /\/bundles\/\d+\/run\/$/.test(String(url)) && (init as RequestInit | undefined)?.method === 'POST').map(([, init]) => JSON.parse(String((init as RequestInit).body)) as unknown);

const saves = (spy: ReturnType<typeof vi.fn>) =>
  spy.mock.calls.filter(([url, init]) => /\/steps\/\d+\/$/.test(String(url)) && (init as RequestInit | undefined)?.method === 'PATCH').map(([, init]) => JSON.parse(String((init as RequestInit).body)) as unknown);

describe('Jira project choice rules (2026-10-18)', () => {
  it('asks only for a waiting or failed jira.create step that needs a project', () => {
    expect(needsProject(jiraStep())).toBe(true);
    expect(needsProject(jiraStep({}, { status: 'failed' }))).toBe(true);
    expect(needsProject(jiraStep({ needs_project: false }))).toBe(false);
    expect(needsProject(jiraStep({}, { status: 'applied' }))).toBe(false);
    expect(needsProject(jiraStep({}, { kind: 'jira.assign' }))).toBe(false);
  });

  it('types a key in capitals, at most ten', () => {
    expect(keyOf('ce-2 escalations')).toBe('CE2ESCALAT');
  });

  it('reads a refused create: field errors, the sentence, or gone', () => {
    expect(readCreateRefusal(new ApiError(400, { key: ['Jira already has a project with this key. Try another.'] }, ''))).toEqual({ form: null, fields: { key: 'Jira already has a project with this key. Try another.' }, lost: false });
    expect(readCreateRefusal(new ApiError(403, { code: 'CANT_CREATE_PROJECT', detail: 'Your Jira account can\'t create projects.' }, '')).form).toBe("Your Jira account can't create projects.");
    expect(readCreateRefusal(new ApiError(404, { code: 'NO_SUCH_BUNDLE' }, '')).lost).toBe(true);
    expect(readCreateRefusal(new Error('offline')).form).toBe(JIRA_PROJECT.CREATE_FAILED);
  });
});

describe('JiraProjectChoice', () => {
  afterEach(() => vi.unstubAllGlobals());

  const renderIt = (props: Partial<Parameters<typeof JiraProjectChoice>[0]> = {}) => {
    const b = panelJira();
    const onChoose = vi.fn();
    const onCreated = vi.fn();
    render(
      <MemoryRouter>
        <JiraProjectChoice bundle={b} step={b.steps[0]} mode="panel" value="" onChoose={onChoose} onCreated={onCreated} {...props} />
      </MemoryRouter>,
    );
    return { onChoose, onCreated };
  };

  it('asks the question and offers the runner projects as a choice', async () => {
    const { onChoose } = renderIt();
    const group = screen.getByRole('radiogroup', { name: JIRA_PROJECT.ASK });
    expect(within(group).getAllByRole('radio').map((r) => r.getAttribute('value'))).toEqual(['KAN', 'SUP']);
    await userEvent.click(within(group).getByRole('radio', { name: /Support/ }));
    expect(onChoose).toHaveBeenCalledWith('SUP');
  });

  it('says so, and offers nothing to make, when the runner has no projects and may not make one', () => {
    const b = panelJira({ project_choices: [], can_create_project: false });
    render(<JiraProjectChoice bundle={b} step={b.steps[0]} mode="panel" value="" onChoose={vi.fn()} onCreated={vi.fn()} />);
    expect(screen.getByText(JIRA_PROJECT.CANT_CREATE)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: JIRA_PROJECT.CREATE })).toBeNull();
  });

  it('makes the suggested project and hands back the bundle', async () => {
    const b = panelJira(MAY_CREATE);
    const stub = stubJiraProject({ bundles: [b] });
    const onCreated = vi.fn();
    render(<JiraProjectChoice bundle={b} step={b.steps[0]} mode="panel" value="" onChoose={vi.fn()} onCreated={onCreated} />);
    expect(screen.getByLabelText(JIRA_PROJECT.NAME)).toHaveValue('Customer Escalations');
    const key = screen.getByLabelText(JIRA_PROJECT.KEY);
    expect(key).toHaveValue('CE');
    await userEvent.clear(key);
    await userEvent.type(key, 'esc');
    await userEvent.click(screen.getByRole('button', { name: JIRA_PROJECT.CREATE }));
    await waitFor(() => expect(onCreated).toHaveBeenCalled());
    expect(creates(stub.spy)).toEqual([{ name: 'Customer Escalations', key: 'ESC' }]);
    expect(onCreated.mock.calls[0][0].steps[0].fields.project).toBe('ESC');
  });

  it('shows Jira refusing the key under the key, and its own refusal above the button', async () => {
    const b = panelJira(MAY_CREATE);
    stubJiraProject({ bundles: [b], refuseCreate: { status: 400, body: { key: ['Jira already has a project with this key. Try another.'] } } });
    const onCreated = vi.fn();
    render(<JiraProjectChoice bundle={b} step={b.steps[0]} mode="panel" value="" onChoose={vi.fn()} onCreated={onCreated} />);
    await userEvent.click(screen.getByRole('button', { name: JIRA_PROJECT.CREATE }));
    expect(await screen.findByText('Jira already has a project with this key. Try another.')).toBeInTheDocument();
    expect(screen.getByLabelText(JIRA_PROJECT.KEY)).toHaveAttribute('aria-invalid', 'true');
    expect(onCreated).not.toHaveBeenCalled();
  });

  it('sends one create however often it is pressed', async () => {
    const b = panelJira(MAY_CREATE);
    let release = () => {};
    const gate = new Promise<void>((r) => (release = r));
    const stub = stubJiraProject({ bundles: [b] });
    const inner = stub.spy.getMockImplementation();
    stub.spy.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/jira-project/')) await gate;
      return inner?.(input, init);
    });
    render(<JiraProjectChoice bundle={b} step={b.steps[0]} mode="panel" value="" onChoose={vi.fn()} onCreated={vi.fn()} />);
    const button = screen.getByRole('button', { name: JIRA_PROJECT.CREATE });
    await userEvent.click(button);
    await userEvent.click(screen.getByRole('button', { name: JIRA_PROJECT.CREATING }));
    release();
    await waitFor(() => expect(creates(stub.spy)).toHaveLength(1));
  });

  it('reads the bundle again when a create is refused as stale or unconfirmed, keeping the sentence', async () => {
    for (const [status, code] of [[409, 'STEP_NOT_WAITING'], [502, 'JIRA_UNCONFIRMED']] as const) {
      const b = panelJira(MAY_CREATE);
      stubJiraProject({ bundles: [b], refuseCreate: { status, body: { code, detail: `Refused ${code}.` } } });
      const onStale = vi.fn();
      const { unmount } = render(<JiraProjectChoice bundle={b} step={b.steps[0]} mode="panel" value="" onChoose={vi.fn()} onCreated={vi.fn()} onStale={onStale} />);
      await userEvent.click(screen.getByRole('button', { name: JIRA_PROJECT.CREATE }));
      expect(await screen.findByText(`Refused ${code}.`)).toBeInTheDocument();
      expect(onStale).toHaveBeenCalledTimes(1);
      unmount();
      vi.unstubAllGlobals();
    }
  });

  it('a gone bundle calls onLost and shows nothing more', async () => {
    const b = panelJira(MAY_CREATE);
    stubJiraProject({ bundles: [b], refuseCreate: { status: 404, body: { code: 'NO_SUCH_BUNDLE', detail: 'No such bundle.' } } });
    const onLost = vi.fn();
    render(<JiraProjectChoice bundle={b} step={b.steps[0]} mode="panel" value="" onChoose={vi.fn()} onCreated={vi.fn()} onLost={onLost} />);
    await userEvent.click(screen.getByRole('button', { name: JIRA_PROJECT.CREATE }));
    await waitFor(() => expect(onLost).toHaveBeenCalled());
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the step refusal under the choice, and names each project apart from its key', () => {
    renderIt({ error: 'Choose a Jira project.' });
    const group = screen.getByRole('radiogroup', { name: JIRA_PROJECT.ASK });
    expect(group).toHaveAttribute('aria-invalid', 'true');
    expect(screen.getByRole('alert')).toHaveTextContent('Choose a Jira project.');
    expect(within(group).getByRole('radio', { name: 'Support SUP' })).toBeInTheDocument();
  });

  it('refuses an empty name before asking the server', async () => {
    const b = panelJira(MAY_CREATE);
    const stub = stubJiraProject({ bundles: [b] });
    render(<JiraProjectChoice bundle={b} step={b.steps[0]} mode="panel" value="" onChoose={vi.fn()} onCreated={vi.fn()} />);
    await userEvent.clear(screen.getByLabelText(JIRA_PROJECT.NAME));
    await userEvent.click(screen.getByRole('button', { name: JIRA_PROJECT.CREATE }));
    expect(screen.getByLabelText(JIRA_PROJECT.NAME)).toHaveAttribute('aria-invalid', 'true');
    expect(creates(stub.spy)).toEqual([]);
  });
});

describe('Jira project choice in a guided bundle', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetViewport();
    document.body.style.overflow = '';
  });
  const open = async () => {
    renderWork('/work?queue=mine&bundle=950');
    return screen.findByRole('dialog', { name: 'Log the login loop' });
  };

  it('asks which project, offers no Yes, and runs the step in the one picked', async () => {
    const stub = stubJiraProject({ bundles: [guidedJira()] });
    const panel = await open();
    expect(within(panel).getByRole('list', { name: GUIDED.THREAD })).toHaveTextContent(JIRA_PROJECT.ASK);
    const bar = within(panel).getByRole('group', { name: GUIDED.ANSWER });
    expect(within(bar).queryByRole('button', { name: GUIDED.YES })).toBeNull();
    const choices = within(panel).getByRole('group', { name: JIRA_PROJECT.CHOICES });
    expect(within(choices).getAllByRole('button').map((b) => b.textContent)).toEqual(PROJECTS.map((p) => expect.stringContaining(p.name)));
    await userEvent.click(within(choices).getByRole('button', { name: /Support/ }));
    await waitFor(() => expect(stepRuns(stub.spy)).toEqual([{ step: 951, body: { fields: { project: 'SUP' } } }]));
  });

  it('makes a project, then runs the step', async () => {
    const stub = stubJiraProject({ bundles: [guidedJira(MAY_CREATE)] });
    const panel = await open();
    await userEvent.click(within(panel).getByRole('button', { name: JIRA_PROJECT.CREATE }));
    await waitFor(() => expect(stepRuns(stub.spy)).toEqual([{ step: 951, body: {} }]));
    expect(creates(stub.spy)).toEqual([{ name: 'Customer Escalations', key: 'CE' }]);
  });

  it('holds Not now and the choices while a project is being made', async () => {
    let release = () => {};
    const gate = new Promise<void>((r) => (release = r));
    const stub = stubJiraProject({ bundles: [guidedJira(MAY_CREATE)] });
    const inner = stub.spy.getMockImplementation();
    stub.spy.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/jira-project/')) await gate;
      return inner?.(input, init);
    });
    const panel = await open();
    await userEvent.click(within(panel).getByRole('button', { name: JIRA_PROJECT.CREATE }));
    const bar = within(panel).getByRole('group', { name: GUIDED.ANSWER });
    expect(within(bar).getByRole('button', { name: GUIDED.NOT_NOW })).toHaveAttribute('aria-disabled', 'true');
    release();
    await waitFor(() => expect(stepRuns(stub.spy)).toHaveLength(1));
  });

  it('shows a refused project under the question, not in the email editor', async () => {
    stubJiraProject({ bundles: [guidedJira()], refuseNextStep: { status: 400, body: { steps: { 951: { project: ['Choose a Jira project.'] } } } } });
    const panel = await open();
    const choices = within(panel).getByRole('group', { name: JIRA_PROJECT.CHOICES });
    await userEvent.click(within(choices).getByRole('button', { name: /Support/ }));
    expect(await within(panel).findByText('Choose a Jira project.')).toBeInTheDocument();
  });

  it('a failed step that needs a project retries in the one picked', async () => {
    const stub = stubJiraProject({ bundles: [guidedJira({}, { status: 'failed', error: 'Choose a Jira project, then Retry.' })] });
    const panel = await open();
    const choices = within(panel).getByRole('group', { name: JIRA_PROJECT.CHOICES });
    await userEvent.click(within(choices).getByRole('button', { name: /Kanban board/ }));
    await waitFor(() =>
      expect(stub.spy.mock.calls.some(([url, init]) => String(url).endsWith('/steps/951/retry/') && JSON.parse(String((init as RequestInit).body)).fields?.project === 'KAN')).toBe(true),
    );
  });
});

describe('Jira project choice in the bundle panel', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetViewport();
    document.body.style.overflow = '';
  });
  const open = async () => {
    renderWork('/work?queue=mine&bundle=960');
    return screen.findByRole('dialog', { name: 'Log the login loop' });
  };

  it('asks which project, and runs with the one picked', async () => {
    const stub = stubJiraProject({ bundles: [panelJira()] });
    const panel = await open();
    const group = within(panel).getByRole('radiogroup', { name: JIRA_PROJECT.ASK });
    await userEvent.click(within(group).getByRole('radio', { name: /Kanban board/ }));
    await userEvent.click(within(panel).getByRole('button', { name: /^Run/ }));
    // Leaving the choice saves it (Decision 6), then the step runs.
    await waitFor(() => expect(runs(stub.spy)).toEqual([{ steps: [{ id: 951, selected: true }] }]));
    expect(saves(stub.spy)).toEqual([{ fields: { project: 'KAN' } }]);
    // The project comes from the preview: no second read of Jira's projects.
    expect(stub.spy.mock.calls.some(([url]) => String(url).includes('/options/jira_projects/'))).toBe(false);
  });

  it('makes a project; the step then carries it and Run sends no stale project', async () => {
    const stub = stubJiraProject({ bundles: [panelJira(MAY_CREATE)] });
    const panel = await open();
    await userEvent.click(within(panel).getByRole('button', { name: JIRA_PROJECT.CREATE }));
    await waitFor(() => expect(within(panel).queryByRole('button', { name: JIRA_PROJECT.CREATE })).toBeNull());
    await userEvent.click(within(panel).getByRole('button', { name: /^Run/ }));
    await waitFor(() => expect(runs(stub.spy)).toEqual([{ steps: [{ id: 951, selected: true }] }]));
    expect(saves(stub.spy).some((body) => JSON.stringify(body).includes('"project":""'))).toBe(false);
  });

  it('shows Run refused for want of a project under the choice', async () => {
    stubJiraProject({ bundles: [panelJira()], refuseNextRun: { status: 400, body: { steps: { 951: { project: ['Choose a Jira project.'] } } } } });
    const panel = await open();
    await userEvent.click(within(panel).getByRole('button', { name: /^Run/ }));
    const group = await within(panel).findByRole('radiogroup', { name: JIRA_PROJECT.ASK });
    await waitFor(() => expect(group).toHaveAttribute('aria-invalid', 'true'));
    expect(within(panel).getByText('Choose a Jira project.')).toBeInTheDocument();
  });

  it('after a project is made, focus stays in the step', async () => {
    stubJiraProject({ bundles: [panelJira(MAY_CREATE)] });
    const panel = await open();
    await userEvent.click(within(panel).getByRole('button', { name: JIRA_PROJECT.CREATE }));
    await waitFor(() => expect(within(panel).queryByRole('button', { name: JIRA_PROJECT.CREATE })).toBeNull());
    await waitFor(() => expect(within(panel).getByTestId('step-951')).toContainElement(document.activeElement as HTMLElement));
  });
});
