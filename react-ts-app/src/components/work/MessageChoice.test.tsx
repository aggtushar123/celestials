import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GUIDED, threadOf } from '../../features/agents/guidedText';
import { CHOICE, askDraft, chosenLabel } from '../../features/agents/messageChoice';
import type { Bundle } from '../../features/agents/bundleTypes';
import { B_CHOICE, stepRuns, stubGuided } from '../../features/agents/testGuided';
import { renderPage, renderWork, where } from '../../pages/work/testPages';
import { calls, stubWork } from '../../features/work/testWork';
import { CALL_PIZZA } from '../../features/work/testWorkFixtures';
import { resetViewport } from '../../test/viewport';
import { clearAskRequest } from './askAbout';

// Slack message choices (2026-10-19; backend docs/API_CONTRACTS.md "Slack
// message choices"): a Slack message's bundle asks "What should I do?" first.

const open = async () => {
  renderWork(`/work?queue=mine&bundle=${B_CHOICE.id}`);
  return screen.findByRole('dialog', { name: B_CHOICE.title });
};
const choices = (panel: HTMLElement) => within(panel).getByRole('group', { name: CHOICE.OPTIONS });
const DRAFT = 'About Tushar\'s Slack message: "Can you look into Nimbus? They want a call."';
const thread = (panel: HTMLElement) => within(panel).getByRole('list', { name: GUIDED.THREAD });

describe('message choice text', () => {
  it('keeps the track not chosen out of the thread and answers with the option', () => {
    const chose: Bundle = {
      ...B_CHOICE,
      next_step: 852,
      steps: B_CHOICE.steps.map((s) =>
        s.kind === 'message.choose'
          ? { ...s, status: 'applied', preview: { choose: { ...s.preview.choose!, chosen: 'task' } } }
          : s.kind === 'task.create'
            ? s
            : { ...s, status: 'skipped', note: CHOICE.NOT_CHOSEN },
      ),
    };
    expect(threadOf(chose).map((e) => e.kind)).toEqual(['ask', 'yes', 'ask']);
    expect(chosenLabel(chose.steps[0])).toBe('Add the to-do');
  });

  it('hands the Ask pane who wrote the message and its words', () => {
    expect(askDraft('Tushar', 'Can you look into Nimbus?')).toBe('About Tushar\'s Slack message: "Can you look into Nimbus?" ');
    expect(askDraft('', ' ')).toBe('');
  });
});

describe('Message choice (Slack message choices, 2026-10-19)', () => {
  afterEach(() => {
    clearAskRequest();
    vi.unstubAllGlobals();
    resetViewport();
    document.body.style.overflow = '';
  });

  it('asks what to do with the options, chat and not now, and no Yes', async () => {
    stubGuided();
    const panel = await open();
    expect(within(thread(panel)).getByText('What should I do?')).toBeInTheDocument();
    const bar = choices(panel);
    const buttons = within(bar).getAllByRole('button').map((b) => b.textContent);
    expect(buttons).toEqual([GUIDED.NOT_NOW, CHOICE.CHAT, 'Add the to-do', 'Diagnose first']);
    // The likeliest option is the one primary.
    expect(within(bar).getByRole('button', { name: 'Diagnose first' }).className).toContain('bg-accent');
    expect(within(bar).getByRole('button', { name: 'Add the to-do' }).className).not.toContain('bg-accent');
    expect(within(panel).queryByRole('button', { name: GUIDED.YES })).not.toBeInTheDocument();
  });

  it('doing what was asked sends the choice, then asks about the task alone', async () => {
    const { spy } = stubGuided();
    const panel = await open();
    await userEvent.click(within(choices(panel)).getByRole('button', { name: 'Add the to-do' }));
    await within(thread(panel)).findByText('Next: Call Nimbus. Should I go ahead?');
    expect(stepRuns(spy)).toEqual([{ step: 851, body: { fields: { choice: 'task' } } }]);
    expect(within(thread(panel)).getByText('Add the to-do')).toBeInTheDocument();
    expect(within(thread(panel)).queryByText(CHOICE.NOT_CHOSEN)).not.toBeInTheDocument();
    expect(within(panel).getByRole('button', { name: GUIDED.YES })).toBeInTheDocument();
  });

  it('diagnose first is also the yes to diagnosing: the diagnosis runs straight after', async () => {
    const { spy } = stubGuided();
    const panel = await open();
    await userEvent.click(within(choices(panel)).getByRole('button', { name: 'Diagnose first' }));
    await waitFor(() => expect(stepRuns(spy).map((r) => r.step)).toEqual([851, 853]));
    expect(stepRuns(spy)[0].body).toEqual({ fields: { choice: 'diagnose' } });
    await within(thread(panel)).findByText('Should I write an email to save Nimbus?');
    expect(within(thread(panel)).getByText('Diagnose first')).toBeInTheDocument();
    expect(within(thread(panel)).queryByText('Next: Call Nimbus. Should I go ahead?')).not.toBeInTheDocument();
  });

  it('chat closes the item and fills the Ask pane with the message and the record, deciding nothing', async () => {
    const { spy } = stubGuided();
    const panel = await open();
    await userEvent.click(within(choices(panel)).getByRole('button', { name: CHOICE.CHAT }));
    await waitFor(() => expect(screen.queryByRole('dialog', { name: B_CHOICE.title })).not.toBeInTheDocument());
    const pane = screen.getByRole('complementary', { name: 'Ask Alfred' });
    expect(within(pane).getByDisplayValue(DRAFT)).toBeInTheDocument();
    expect(within(pane).getByText('Nimbus')).toBeInTheDocument();
    expect(stepRuns(spy)).toEqual([]);
  });

  it('below lg, chat opens Ask Alfred as a sheet that closes', async () => {
    stubGuided();
    renderWork(`/work?queue=mine&bundle=${B_CHOICE.id}`, { width: 390 });
    const panel = await screen.findByRole('dialog', { name: B_CHOICE.title });
    await userEvent.click(within(choices(panel)).getByRole('button', { name: CHOICE.CHAT }));
    const sheet = await screen.findByRole('dialog', { name: 'Ask Alfred' });
    expect(within(sheet).getByDisplayValue(DRAFT)).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole('button', { name: 'Close Ask Alfred' }));
    expect(screen.queryByRole('dialog', { name: 'Ask Alfred' })).not.toBeInTheDocument();
  });
});

describe('a to-do from a Slack tag points to its item (owner report, 2026-10-19)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetViewport();
  });

  it('shows the question the item asks, and Open goes to the item with the to-do closed', async () => {
    stubWork({ tasks: [{ ...CALL_PIZZA, agent_item: { bundle_id: 37, title: 'Uber: Health check requested by Tushar', question: 'What should I do?' } }] });
    renderPage(<p>Work</p>, `/work?queue=mine&task=${CALL_PIZZA.id}`);
    const panel = await screen.findByRole('dialog', { name: CALL_PIZZA.title });
    const item = within(panel).getByRole('region', { name: 'Uber: Health check requested by Tushar' });
    expect(within(item).getByText('Alfred can help with this.')).toBeInTheDocument();
    expect(within(item).getByText('What should I do?')).toBeInTheDocument();
    expect(within(item).getByRole('link', { name: 'Open Uber: Health check requested by Tushar' })).toHaveAttribute('href', '/work?queue=mine&bundle=37');
  });

  it('shows nothing for a to-do with no item', async () => {
    stubWork({ tasks: [{ ...CALL_PIZZA, agent_item: null }] });
    renderPage(<p>Work</p>, `/work?queue=mine&task=${CALL_PIZZA.id}`);
    const panel = await screen.findByRole('dialog', { name: CALL_PIZZA.title });
    expect(within(panel).queryByText('Alfred can help with this.')).not.toBeInTheDocument();
  });
});

describe('Ask Alfred on a task (owner, 2026-12-06)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    resetViewport();
  });

  it('asks once and opens the item it made, with the task closed', async () => {
    const { spy } = stubWork({ tasks: [{ ...CALL_PIZZA, agent_item: null }] });
    renderPage(<p>Work</p>, `/work?queue=mine&task=${CALL_PIZZA.id}`);
    const panel = await screen.findByRole('dialog', { name: CALL_PIZZA.title });
    const ask = within(panel).getByRole('region', { name: 'Want Alfred to work on this?' });
    await userEvent.click(within(ask).getByRole('button', { name: 'Ask Alfred' }));
    await waitFor(() => expect(where()).toBe('/work?queue=mine&bundle=77'));
    expect(calls(spy, 'POST', '/tasks/')).toEqual([`/tasks/${CALL_PIZZA.id}/ask-alfred/`]);
  });

  it('says why when Alfred cannot take it, and stays on the task', async () => {
    stubWork({ tasks: [{ ...CALL_PIZZA, agent_item: null }], refuseAskAlfred: "Alfred's diagnosis is switched off for this workspace." });
    renderPage(<p>Work</p>, `/work?queue=mine&task=${CALL_PIZZA.id}`);
    const panel = await screen.findByRole('dialog', { name: CALL_PIZZA.title });
    await userEvent.click(within(panel).getByRole('button', { name: 'Ask Alfred' }));
    expect(await within(panel).findByRole('alert')).toHaveTextContent("Alfred's diagnosis is switched off for this workspace.");
    expect(where()).toBe(`/work?queue=mine&task=${CALL_PIZZA.id}`);
  });

  it('is not offered on a finished task or one with no record', async () => {
    stubWork({ tasks: [{ ...CALL_PIZZA, agent_item: null, status: 'completed' }] });
    renderPage(<p>Work</p>, `/work?queue=mine&task=${CALL_PIZZA.id}`);
    const panel = await screen.findByRole('dialog', { name: CALL_PIZZA.title });
    expect(within(panel).queryByRole('button', { name: 'Ask Alfred' })).not.toBeInTheDocument();
  });
});
