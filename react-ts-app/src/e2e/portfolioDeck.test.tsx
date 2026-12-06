import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { taskChanged } from '../components/work/taskChanges';
import { PORTFOLIO } from '../features/agents/portfolioDeck';
import { B_PORTFOLIO, PORTFOLIO_DOWNLOAD, stepRuns, stubGuided } from '../features/agents/testGuided';
import type { Meeting } from '../features/calendar/calendarApi';
import { renderWork } from '../pages/work/testPages';
import { resetViewport } from '../test/viewport';

// End-to-end tier (jsdom, no browser): the real Work page, Scheduled card,
// bundle panel and router; only fetch is stubbed, in the backend's shapes
// (docs/API_CONTRACTS.md "Portfolio review deck"). No Google, no model.
// Faiz's portfolio review lands on his calendar; the priority push (what
// DashboardLayout does on agent_bundle_priority) makes the Scheduled card
// read again at once and offer Create the deck; Yes builds the brief and
// Download saves the .pptx.

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  resetViewport();
  document.body.style.overflow = '';
});

function review(prep: Meeting['prep']): Meeting {
  const starts = new Date(Date.now() + 26 * 3_600_000);
  return {
    id: 78,
    title: 'Monthly Customer Portfolio Review',
    starts_at: starts.toISOString(),
    ends_at: new Date(starts.getTime() + 3_600_000).toISOString(),
    all_day: false,
    status: 'confirmed',
    owner: { id: 1, name: 'Alice' },
    organizer_email: 'alice@acme.io',
    attendee_count: 4,
    meet_url: '',
    customer: null,
    account: null,
    prep,
  };
}

describe('Portfolio review deck, end to end (2026-10-18)', () => {
  it('a meeting saved since shows at once with Create the deck, which opens the step, builds the brief and downloads the deck', { timeout: 30000 }, async () => {
    const meetings: Meeting[] = [];
    const { spy } = stubGuided({ bundles: [B_PORTFOLIO], meetings });
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: vi.fn(() => 'blob:deck'), revokeObjectURL: vi.fn() }));
    const saved: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      if (this.download) saved.push(this.download);
    });
    renderWork('/work?queue=mine', { width: 1440 });
    const card = await screen.findByRole('region', { name: 'Scheduled' });
    await within(card).findByRole('list', { name: 'Scheduled to-dos and tasks' });
    expect(within(card).queryByRole('list', { name: 'Meetings' })).toBeNull();

    // The meeting syncs and its step is made; the socket's priority push follows.
    meetings.push(review({ bundle_id: B_PORTFOLIO.id, kind: 'report.portfolio', status: 'proposed' }));
    act(() => taskChanged());
    const list = await within(card).findByRole('list', { name: 'Meetings' });
    expect(list).toHaveTextContent('Monthly Customer Portfolio Review');
    await userEvent.click(within(list).getByRole('link', { name: 'Create the deck: Monthly Customer Portfolio Review' }));

    const panel = await screen.findByRole('dialog', { name: B_PORTFOLIO.title });
    expect(within(panel).getByText('You have Monthly Customer Portfolio Review tomorrow at 10:00. Should I create the deck for it?')).toBeInTheDocument();
    await userEvent.click(within(panel).getByRole('button', { name: 'Yes' }));
    expect(await within(panel).findByText(PORTFOLIO.READY)).toBeInTheDocument();
    expect(stepRuns(spy)).toEqual([{ step: 911, body: {} }]);
    await userEvent.click(within(panel).getByRole('button', { name: PORTFOLIO.DOWNLOAD }));
    await waitFor(() => expect(saved).toEqual(['portfolio-health-renewals-brief-2026-10-18.pptx']));
    expect(spy.mock.calls.filter(([url]) => new URL(String(url)).pathname === PORTFOLIO_DOWNLOAD)).toHaveLength(1);
  });

  it('a done deck reads Open the deck; a stopped one offers nothing', async () => {
    const meetings = [review({ bundle_id: B_PORTFOLIO.id, kind: 'report.portfolio', status: 'applied' })];
    stubGuided({ bundles: [B_PORTFOLIO], meetings });
    renderWork('/work?queue=mine', { width: 1440 });
    const card = await screen.findByRole('region', { name: 'Scheduled' });
    const list = await within(card).findByRole('list', { name: 'Meetings' });
    expect(within(list).getByRole('link', { name: 'Open the deck: Monthly Customer Portfolio Review' })).toBeInTheDocument();
    meetings[0] = review({ bundle_id: B_PORTFOLIO.id, kind: 'report.portfolio', status: 'skipped' });
    act(() => taskChanged());
    await waitFor(() => expect(within(list).queryByRole('link', { name: /the deck/ })).toBeNull());
  });
});
