import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { OUTSIDE } from '../../features/agents/bundleText';
import { GUIDED } from '../../features/agents/guidedText';
import { PLANNED } from '../../features/agents/plannedText';
import { B_PLANNED, stepRuns, stubGuided } from '../../features/agents/testGuided';
import { renderWork } from '../../pages/work/testPages';
import { resetViewport } from '../../test/viewport';

const open = async () => {
  renderWork(`/work?queue=mine&bundle=${B_PLANNED.id}`);
  return screen.findByRole('dialog', { name: B_PLANNED.title });
};
const bar = (panel: HTMLElement) => within(panel).getByRole('group', { name: GUIDED.ANSWER });
const thread = (panel: HTMLElement) => within(panel).getByRole('list', { name: GUIDED.THREAD });

describe('planned steps in the conversation (guided diagnose demo D3)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetViewport();
    document.body.style.overflow = '';
  });

  it('asks for the Jira issue with its card: summary, project, assignee', async () => {
    stubGuided();
    const panel = await open();
    expect(within(thread(panel)).getByText('Create a KAN issue and assign it to Jesh Sanghvi?')).toBeInTheDocument();
    const card = within(panel).getByRole('article', { name: 'Twilio: EU verification texts arriving late' });
    expect(within(card).getByText('KAN')).toBeInTheDocument();
    expect(within(card).getByText('Jesh Sanghvi')).toBeInTheDocument();
  });

  it('Change picks another assignee, and Yes sends them', async () => {
    const stub = stubGuided();
    const panel = await open();
    const card = within(panel).getByRole('article', { name: 'Twilio: EU verification texts arriving late' });
    await userEvent.click(within(card).getByRole('button', { name: PLANNED.CHANGE }));
    await userEvent.selectOptions(await within(card).findByLabelText(OUTSIDE.ASSIGNEE), 'acc-erin');
    await userEvent.click(within(card).getByRole('button', { name: PLANNED.DONE }));
    expect(within(card).getByText('Erin Eng')).toBeInTheDocument();
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.YES }));
    await waitFor(() => expect(stepRuns(stub.spy)).toEqual([{ step: 842, body: { fields: { assignee: { id: 'acc-erin', name: 'Erin Eng' } } } }]));
    expect(await within(thread(panel)).findByText('Created KAN-12, assigned to Erin Eng.')).toBeInTheDocument();
  });

  it('the reply is an email card that says it goes as a new email, and Edit changes it', async () => {
    const stub = stubGuided({ bundles: [{ ...B_PLANNED, next_step: 843, steps: B_PLANNED.steps.map((s) => (s.id === 842 ? { ...s, status: 'applied' as const } : s)) }] });
    const panel = await open();
    const card = within(panel).getByRole('article', { name: 'Re: EU verification texts are still late' });
    expect(within(card).getByText('dana@example.org')).toBeInTheDocument();
    expect(within(panel).getByText(PLANNED.WILL_QUOTE)).toBeInTheDocument();
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.EDIT }));
    const message = within(panel).getByLabelText(GUIDED.BODY);
    await userEvent.clear(message);
    await userEvent.type(message, 'Hi Dana, fixed today.');
    await userEvent.click(within(bar(panel)).getByRole('button', { name: GUIDED.YES }));
    await waitFor(() => expect(stepRuns(stub.spy)).toEqual([{ step: 843, body: { fields: { body: 'Hi Dana, fixed today.' } } }]));
    expect(await within(thread(panel)).findByText(PLANNED.NEW_EMAIL)).toBeInTheDocument();
  });

  it('the Slack summary shows the Jira key and link as chips', async () => {
    stubGuided({ bundles: [{ ...B_PLANNED, next_step: 844, steps: B_PLANNED.steps.map((s) => (s.id === 842 || s.id === 843 ? { ...s, status: 'applied' as const } : s)) }] });
    const panel = await open();
    const card = within(panel).getByRole('article', { name: PLANNED.SLACK_REPLY });
    expect([...card.querySelectorAll('[data-part="placeholder"]')].map((chip) => chip.textContent)).toHaveLength(2);
    expect(within(card).getByText('#twilio · Alice')).toBeInTheDocument();
  });

  it('a Jira step waiting on its project shows the project choice, not the card', async () => {
    const waiting = B_PLANNED.steps[1];
    stubGuided({ bundles: [{ ...B_PLANNED, steps: B_PLANNED.steps.map((s) => (s.id === 842 ? { ...waiting, preview: { jira: { ...waiting.preview.jira!, needs_project: true, project_choices: [{ key: 'KAN', name: 'Kanban' }] } } } : s)) }] });
    const panel = await open();
    expect(within(panel).queryByRole('article', { name: 'Twilio: EU verification texts arriving late' })).toBeNull();
  });
});
