import { afterEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import type { AtRiskResponse, AtRiskRow } from '../../../../features/health/atRisk';
import { AtRiskView } from './AtRiskView';
import { healthRow, renderWithHealth } from './testUtils';

/**
 * The At risk view (live health, delivery 5): the server's ranking, each
 * row saying whether its number is the workspace's model or the estimate.
 */

afterEach(() => vi.unstubAllGlobals());

const row = (id: number, name: string, over: Partial<AtRiskRow> = {}): AtRiskRow => ({
  id,
  name,
  probability: 0.5,
  source: 'estimate',
  drivers: [{ label: 'Poor health', weight: 0.5 }],
  health_score: '2.0',
  health_category: 'poor',
  renewal_date: null,
  owner: null,
  ...over,
});

const ORGANIZATIONS: AtRiskResponse = {
  applies_to: 'organization',
  threshold: 0.25,
  count: 2,
  results: [
    row(11, 'Initech', {
      probability: 0.81,
      source: 'model',
      drivers: [
        { label: 'Days since last contact', weight: 0.4 },
        { label: 'Health change over 3 months', weight: 0.2 },
      ],
      health_score: '4.2',
      health_category: 'average',
      renewal_date: '2027-01-31',
      owner: { id: 7, name: 'Carl CSM' },
    }),
    row(12, 'Hooli'),
  ],
};

const ACCOUNTS: AtRiskResponse = {
  applies_to: 'account',
  threshold: 0.25,
  count: 1,
  results: [row(40, 'Hooli EMEA')],
};

function stub(answers: { organization?: AtRiskResponse; account?: AtRiskResponse; fail?: string } = {}) {
  const urls: string[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      urls.push(url);
      if (answers.fail) {
        return Promise.resolve(
          new Response(JSON.stringify({ detail: answers.fail }), { status: 500, headers: { 'Content-Type': 'application/json' } }),
        );
      }
      const body = url.includes('applies_to=account') ? (answers.account ?? ACCOUNTS) : (answers.organization ?? ORGANIZATIONS);
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    }),
  );
  return urls;
}

const renderView = (options: Parameters<typeof renderWithHealth>[1] = {}) =>
  renderWithHealth(
    <MemoryRouter>
      <AtRiskView />
    </MemoryRouter>,
    options,
  );

const tableRow = async (name: string) => (await screen.findByRole('link', { name })).closest('tr') as HTMLElement;

describe('AtRiskView', () => {
  it('lists the organizations in the server’s order with their chance, reasons and where the number came from', async () => {
    const urls = stub();
    renderView();
    const initech = await tableRow('Initech');
    expect(screen.getByRole('heading', { name: '2 organizations at risk' })).toBeInTheDocument();
    expect(urls[0]).toContain('/health/at-risk/?applies_to=organization&limit=100');

    expect(within(initech).getByText('81%')).toBeInTheDocument();
    expect(within(initech).getByText('Model')).toBeInTheDocument();
    expect(within(initech).getByText('Days since last contact · Health change over 3 months')).toBeInTheDocument();
    expect(within(initech).getByText('Average')).toBeInTheDocument();
    expect(within(initech).getByText('4.2')).toBeInTheDocument();
    expect(within(initech).getByText('31 Jan 2027')).toBeInTheDocument();
    expect(within(initech).getByText('Carl CSM')).toBeInTheDocument();
    expect(within(initech).getByRole('link', { name: 'Initech' })).toHaveAttribute('href', '/organizations/11');

    const hooli = await tableRow('Hooli');
    expect(within(hooli).getByText('50%')).toBeInTheDocument();
    expect(within(hooli).getByText('Estimate')).toBeInTheDocument();
    expect(within(hooli).getByText('Unassigned')).toBeInTheDocument();

    const names = screen.getAllByRole('link').map((link) => link.textContent);
    expect(names).toEqual(['Initech', 'Hooli']);
  });

  it('says an estimate is not a prediction, and what the model is', async () => {
    stub();
    renderView();
    await tableRow('Initech');
    expect(screen.getByText(/A rule of thumb from health, contact and stage. Not a prediction./)).toBeInTheDocument();
    expect(screen.getByText(/trained on its history/)).toBeInTheDocument();
  });

  it('switches to accounts, which link to their own pages', async () => {
    const urls = stub();
    renderView();
    await tableRow('Initech');
    await userEvent.click(screen.getByRole('button', { name: 'Accounts' }));
    const emea = await tableRow('Hooli EMEA');
    expect(within(emea).getByRole('link', { name: 'Hooli EMEA' })).toHaveAttribute('href', '/accounts/40');
    expect(screen.getByRole('heading', { name: '1 account at risk' })).toBeInTheDocument();
    expect(urls[urls.length - 1]).toContain('applies_to=account');
    expect(screen.queryByRole('link', { name: 'Initech' })).toBeNull();
  });

  it('follows the filter bar by keeping only the organizations in the book it shows', async () => {
    stub();
    renderView({
      rows: [healthRow({ id: '12', account: 'Hooli', ownerKey: '7' }), healthRow({ id: '11', account: 'Initech', ownerKey: '8' })],
      filters: { owner: '7', lifecycle: null, account: null },
    });
    await tableRow('Hooli');
    expect(screen.queryByRole('link', { name: 'Initech' })).toBeNull();
    expect(screen.getByRole('heading', { name: '1 organization at risk' })).toBeInTheDocument();
  });

  it('says so when nothing is at risk', async () => {
    stub({ organization: { ...ORGANIZATIONS, count: 0, results: [] } });
    renderView();
    expect(await screen.findByText('Nothing is at or above a 25% chance of churning.')).toBeInTheDocument();
    expect(screen.queryByRole('table')).toBeNull();
  });

  it('shows a failure with a way to try again', async () => {
    stub({ fail: 'The list could not be built.' });
    renderView();
    expect(await screen.findByRole('button', { name: /again|retry/i })).toBeInTheDocument();
    expect(screen.queryByRole('table')).toBeNull();
  });
});
