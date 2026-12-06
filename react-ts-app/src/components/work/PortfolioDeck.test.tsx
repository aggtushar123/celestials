import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { KIND_LABEL, SHORT_KIND_LABEL, previewText } from '../../features/agents/agentsText';
import { stepAsAction } from '../../features/agents/bundleText';
import { PORTFOLIO, deckFilename, portfolioReadsText, reasonText, renewsInText } from '../../features/agents/portfolioDeck';
import { GUIDED } from '../../features/agents/guidedText';
import { B_PORTFOLIO, B_PORTFOLIO_DONE, B_PORTFOLIO_OTHERS, PORTFOLIO_DOWNLOAD, stepRuns, stubGuided } from '../../features/agents/testGuided';
import { prepText } from '../../features/calendar/meetingText';
import { renderWork } from '../../pages/work/testPages';
import { resetViewport } from '../../test/viewport';

const open = async (title = B_PORTFOLIO.title, id = B_PORTFOLIO.id) => {
  renderWork(`/work?queue=mine&bundle=${id}`);
  return screen.findByRole('dialog', { name: title });
};
const thread = (panel: HTMLElement) => within(panel).getByRole('list', { name: GUIDED.THREAD });
const deck = (panel: HTMLElement) => panel.querySelector<HTMLElement>('[data-part="portfolio-deck"]') as HTMLElement;
const deckFetches = (spy: ReturnType<typeof vi.fn>) => spy.mock.calls.filter(([url]) => new URL(String(url)).pathname === PORTFOLIO_DOWNLOAD);

describe('portfolio review deck text (2026-10-18)', () => {
  it('names the kind and words its preview and reads from the meeting', () => {
    expect(KIND_LABEL['report.portfolio']).toBe('Create the portfolio deck');
    expect(SHORT_KIND_LABEL['report.portfolio']).toBe('Portfolio deck');
    expect(previewText(stepAsAction(B_PORTFOLIO, B_PORTFOLIO.steps[0]))).toBe('Create the portfolio deck for Monthly Customer Portfolio Review');
    expect(portfolioReadsText({ accounts: 10, renewals: 5, outcomes: 7 })).toBe('Reads 10 accounts, 5 renewals and 7 renewal or expansion outcomes.');
    expect(portfolioReadsText({ accounts: 1, renewals: 1, outcomes: 1 })).toBe('Reads 1 account, 1 renewal and 1 renewal or expansion outcome.');
  });

  it('words a renewal, a reason with its source, and the file name', () => {
    expect(renewsInText(0)).toBe('Renews today');
    expect(renewsInText(1)).toBe('Renews tomorrow');
    expect(renewsInText(34)).toBe('Renews in 34 days');
    expect(reasonText({ text: 'Critical ticket open since 9 Oct: SSO', source: { type: 'ticket', id: 4, label: 'TKT-4821' } })).toBe('Critical ticket open since 9 Oct: SSO (TKT-4821)');
    expect(deckFilename('2026-10-18')).toBe('portfolio-health-renewals-brief-2026-10-18.pptx');
  });

  it("words a meeting's prep step: asked, done, or gone", () => {
    expect(prepText({ bundle_id: 1, kind: 'report.portfolio', status: 'proposed' })).toBe('Create the deck');
    expect(prepText({ bundle_id: 1, kind: 'report.portfolio', status: 'applied' })).toBe('Open the deck');
    expect(prepText({ bundle_id: 1, kind: 'report.sales', status: 'proposed' })).toBe('Prepare the report');
    expect(prepText({ bundle_id: 1, kind: 'report.portfolio', status: 'skipped' })).toBeNull();
    expect(prepText(null)).toBeNull();
  });
});

describe('portfolio deck in the guided conversation (2026-10-18)', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    resetViewport();
    document.body.style.overflow = '';
  });

  it('asks about the meeting with what it will read, then Yes shows the brief with Download as the primary', async () => {
    const { spy } = stubGuided({ bundles: [B_PORTFOLIO] });
    const panel = await open();
    expect(within(panel).getByTestId('bundle-source')).toHaveTextContent('Meeting · Monthly Customer Portfolio Review');
    const question = within(thread(panel)).getByText('You have Monthly Customer Portfolio Review tomorrow at 10:00. Should I create the deck for it?');
    expect(question.closest('[data-bubble="agent"]')).toHaveTextContent('Reads 10 accounts, 5 renewals and 7 renewal or expansion outcomes.');
    await userEvent.click(within(panel).getByRole('button', { name: 'Yes' }));
    expect(await within(panel).findByText(PORTFOLIO.READY)).toBeInTheDocument();
    expect(stepRuns(spy)).toEqual([{ step: 911, body: {} }]);
    const card = deck(panel);
    expect(within(card).getByRole('heading', { name: 'Portfolio Health & Renewals Brief' })).toBeInTheDocument();
    expect(within(panel).queryByRole('button', { name: 'Yes' })).toBeNull();
    expect(within(card).getByRole('button', { name: PORTFOLIO.DOWNLOAD })).toHaveClass('bg-accent');
  });

  it('draws the four figures, the summary, and attention and renewals with their sourced reasons', async () => {
    stubGuided({ bundles: [B_PORTFOLIO_DONE] });
    const panel = await open();
    const card = deck(panel);
    const tiles = within(card).getAllByRole('group').filter((g) => g.getAttribute('data-part') === 'tile');
    expect(tiles.map((t) => t.textContent)).toEqual(['Health fell41 improved', 'Renewals in 90 days5$417,400.00', 'Renewals at risk3Not in good health', 'Won / lost5 / 2$12,400.00']);
    expect(within(card).getByText(/largest fall was Uber/)).toBeInTheDocument();
    const attention = within(card).getByRole('region', { name: PORTFOLIO.ATTENTION });
    expect(within(attention).getAllByRole('link').map((a) => a.textContent)).toEqual(['Uber', 'Shopify', 'Kraft Heinz', 'Stripe']);
    expect(within(attention).getByRole('link', { name: 'Uber' })).toHaveAttribute('href', '/organizations/11');
    expect(attention).toHaveTextContent('Critical ticket open since 9 Oct: SSO login failures after the Okta migration (TKT-4821)');
    expect(attention).toHaveTextContent('+2 more');
    const renewals = within(card).getByRole('region', { name: PORTFOLIO.RENEWALS_LIST });
    expect(renewals).toHaveTextContent('Renews in 19 days · 6 Nov 2026 · Health 7.2');
    expect(renewals).toHaveTextContent('No contact in 60 days (last 19 Aug) (Activity)');
    expect(renewals).toHaveTextContent('+3 more');
  });

  it('Download fetches the deck with the session and saves it as .pptx', async () => {
    const { spy } = stubGuided({ bundles: [B_PORTFOLIO_DONE] });
    const create = vi.fn(() => 'blob:deck');
    const revoke = vi.fn();
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: create, revokeObjectURL: revoke }));
    const saved: { href: string; download: string }[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      saved.push({ href: this.href, download: this.download });
    });
    const panel = await open();
    await userEvent.click(within(deck(panel)).getByRole('button', { name: PORTFOLIO.DOWNLOAD }));
    await waitFor(() => expect(saved).toEqual([{ href: 'blob:deck', download: 'portfolio-health-renewals-brief-2026-10-18.pptx' }]));
    expect(deckFetches(spy)).toHaveLength(1);
    const blob = (create.mock.calls[0] as unknown as [Blob])[0];
    expect(blob.type).toBe('application/vnd.openxmlformats-officedocument.presentationml.presentation');
    expect(revoke).toHaveBeenCalledWith('blob:deck');
  });

  it('says so when the deck cannot be fetched', async () => {
    const { spy } = stubGuided({ bundles: [B_PORTFOLIO_DONE] });
    const original = spy.getMockImplementation();
    spy.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) =>
      new URL(String(input)).pathname === PORTFOLIO_DOWNLOAD ? ({ ok: false, status: 404, json: async () => ({ code: 'NO_SUCH_BUNDLE', detail: 'No such bundle.' }) } as unknown as Response) : (original as (i: RequestInfo | URL, n?: RequestInit) => Promise<Response>)(input, init),
    );
    const panel = await open();
    await userEvent.click(within(deck(panel)).getByRole('button', { name: PORTFOLIO.DOWNLOAD }));
    expect(await within(panel).findByRole('alert')).toHaveTextContent(PORTFOLIO.DOWNLOAD_FAILED);
  });

  it('shows anyone but its runner no brief and no download', async () => {
    stubGuided({ bundles: [B_PORTFOLIO_OTHERS] });
    const panel = await open();
    expect(await within(panel).findByText('Only Alice can open the report.')).toBeInTheDocument();
    expect(deck(panel)).toBeNull();
    expect(within(panel).queryByRole('button', { name: PORTFOLIO.DOWNLOAD })).toBeNull();
  });
});
