import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { GUIDED } from '../features/agents/guidedText';
import { PLANNED } from '../features/agents/plannedText';
import { B_PLANNED, stubGuided } from '../features/agents/testGuided';
import { renderWork } from '../pages/work/testPages';
import { resetViewport, setViewport } from '../test/viewport';

// End-to-end tier (jsdom): the real router, pages and store; only fetch is
// stubbed, in the guided diagnose D2 contract's shapes. Fake people. No em dash.

afterEach(() => {
  vi.unstubAllGlobals();
  resetViewport();
  document.body.style.overflow = '';
});

describe('Guided diagnose demo D3, end to end', () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
  });

  it('on a phone: the Jira issue, the reply and the Slack summary, each on its own Yes', { timeout: 60000 }, async () => {
    setViewport(390);
    stubGuided();
    renderWork(`/work?queue=mine&bundle=${B_PLANNED.id}`);
    const panel = await screen.findByRole('dialog', { name: B_PLANNED.title });
    const yes = () => userEvent.click(within(panel).getByRole('button', { name: GUIDED.YES }));
    expect(within(panel).getByText('Create a KAN issue and assign it to Jesh Sanghvi?')).toBeInTheDocument();
    await yes();
    expect(await within(panel).findByText('Created KAN-12, assigned to Jesh Sanghvi.')).toBeInTheDocument();
    expect(within(panel).getByText("Reply to Dana Smith's email from 2 days ago?")).toBeInTheDocument();
    await yes();
    expect(await within(panel).findByText(PLANNED.NEW_EMAIL)).toBeInTheDocument();
    expect(within(panel).getByText("Tell Tushar in Slack what's done?")).toBeInTheDocument();
    await yes();
    expect(await within(panel).findByText(PLANNED.POSTED)).toBeInTheDocument();
    expect(within(panel).getByRole('link', { name: GUIDED.OPEN_HISTORY })).toBeInTheDocument();
  });
});
