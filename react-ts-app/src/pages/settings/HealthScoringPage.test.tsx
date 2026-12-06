import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { MemoryRouter } from 'react-router-dom';
import authReducer from '../../features/auth/authSlice';
import healthReducer, { initialHealthState } from '../../features/health/healthSlice';
import type { RubricAppliesTo, RubricSummary } from '../../features/health/rubricTypes';
import { capabilitiesForRole } from '../../test/capabilities';
import { HealthScoringPage } from './HealthScoringPage';

/**
 * Settings › Health scoring, the page itself.
 *
 * The claim worth holding here is the one the backend cannot enforce for us:
 * **a member without `manage_health_rubric` reaches this page and finds
 * nothing on it that writes.** The route test proves they are not bounced;
 * this proves the page they land on is read-only rather than a set of buttons
 * that will be refused.
 */

const summary = (over: Partial<RubricSummary> = {}): RubricSummary => ({
  id: 1,
  name: 'Alfred default',
  applies_to: 'organization',
  segment: null,
  priority: 0,
  is_default: true,
  is_archived: false,
  status: 'published',
  latest_version: { number: 1, published_at: '2026-10-27T09:00:00Z', published_by: null, note: '' },
  has_unpublished_changes: false,
  bands: { good_min: '7.0', average_min: '4.0' },
  ...over,
});

/**
 * The page dispatches on mount, and `pending` fires synchronously — so a
 * preloaded list is replaced by the loading state before any assertion can
 * reach it. Rows therefore arrive the way they do in the product: through the
 * response. Tests await with `findBy*`.
 */
function serve(rubrics: RubricSummary[], refuseWith?: string) {
  vi.spyOn(globalThis, 'fetch').mockImplementation((input) => {
    const url = String(input);
    if (url.includes('/health/catalogue/')) {
      return Promise.resolve(
        new Response(JSON.stringify({ components: [] }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
    }
    if (refuseWith) {
      return Promise.resolve(
        new Response(JSON.stringify({ detail: refuseWith }), {
          status: 500,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
    }
    return Promise.resolve(
      new Response(JSON.stringify({ count: rubrics.length, results: rubrics }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
  });
}

function renderPage({
  role = 'admin',
  rubrics = [summary()],
  refuseWith,
  appliesTo = 'organization',
}: {
  role?: 'admin' | 'csm';
  rubrics?: RubricSummary[];
  refuseWith?: string;
  appliesTo?: RubricAppliesTo;
} = {}) {
  serve(rubrics, refuseWith);
  const store = configureStore({
    reducer: { auth: authReducer, health: healthReducer },
    preloadedState: {
      auth: {
        user: {
          id: 1, email: 'alice@acme.io', name: 'Alice', avatar: '', role, role_id: 1,
          role_name: role === 'admin' ? 'Admin' : 'CSM',
          permissions: capabilitiesForRole(role),
          function: 'cs' as const, function_display: 'Customer Success', reports_to: null,
          organisation: {
            id: 1, name: 'Acme Inc', slug: 'acme-inc', currency: 'USD' as const,
            currency_display: 'US Dollar ($)', default_lifecycle_stage: '',
            ai_agent_enabled: true, ai_agent_tone: 'professional' as const,
            ai_agent_tone_display: 'Professional',
          },
          is_active: true,
        },
        accessToken: 'token', refreshToken: 'refresh', isAuthenticated: true,
        isLoading: false, error: null,
      },
      health: { ...initialHealthState },
    },
  });
  render(
    <Provider store={store}>
      <MemoryRouter>
        <HealthScoringPage appliesTo={appliesTo} />
      </MemoryRouter>
    </Provider>,
  );
  return store;
}

describe('HealthScoringPage', () => {
  it('names itself with the nav label, so the page and the nav cannot disagree', () => {
    renderPage();
    expect(screen.getByRole('heading', { level: 1, name: 'Health scoring' })).toBeInTheDocument();
  });

  it('says the order on screen is the order that decides (HR-10)', () => {
    renderPage();
    expect(
      screen.getByText('Rubrics are read in this order. The first one that matches a record wins.'),
    ).toBeInTheDocument();
  });

  it('does not render the tab strip for a lone section', () => {
    // A single tab is a control that does nothing, and it would restate the
    // h1 directly beneath it. The strip returns in delivery 2 with Accounts.
    renderPage();
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
  });

  it('tells a member without the capability that it is read-only, and why', () => {
    renderPage({ role: 'csm' });
    expect(screen.getByText(/You can see how health is scored, but not change it/)).toBeInTheDocument();
  });

  it('says nothing about permissions to someone who has them', () => {
    renderPage({ role: 'admin' });
    expect(screen.queryByText(/but not change it/)).not.toBeInTheDocument();
  });

  it('shows a loading state rather than an empty list while fetching', () => {
    // Synchronous on purpose: the page dispatches on mount, so the loading
    // state is what is on screen before any response arrives. This is also
    // why the two states below are driven through a real response rather
    // than preloaded — a preloaded error is overwritten by the mount fetch's
    // own `pending` before anything can assert on it.
    renderPage({ rubrics: [] });
    expect(screen.getByText('Loading scorecards…')).toBeInTheDocument();
  });

  it("shows the server's own refusal, with a way to retry", async () => {
    renderPage({ rubrics: [], refuseWith: 'Could not load the scorecards.' });
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the scorecards.');
    expect(screen.getByRole('button', { name: /try again/i })).toBeInTheDocument();
  });

  it('explains an empty list rather than showing a blank card', async () => {
    renderPage({ rubrics: [] });
    expect(await screen.findByText('No scorecards yet')).toBeInTheDocument();
    expect(screen.getByText(/scored the way Alfred ships it/)).toBeInTheDocument();
  });
});

describe('HealthScoringPage: the list', () => {
  const enterprise = summary({
    id: 2, name: 'Enterprise', is_default: false, priority: 10,
    segment: { id: 11, name: 'Enterprise' },
  });
  const smb = summary({
    id: 3, name: 'SMB', is_default: false, priority: 50,
    segment: { id: 12, name: 'SMB' },
  });

  const names = () => screen.getAllByRole('listitem').map((row) => row.textContent ?? '');
  const rows = async () => {
    await screen.findAllByRole('listitem');
    return names();
  };

  it('reads in resolution order: the default first, then priority descending', async () => {
    // Handed in deliberately scrambled. The order on this screen is the
    // explanation of which scorecard wins, so it is derived from is_default
    // and priority rather than taken on trust from the response.
    renderPage({ rubrics: [enterprise, summary(), smb] });
    const listed = await rows();
    expect(listed[0]).toContain('Alfred default');
    expect(listed[1]).toContain('SMB');
    expect(listed[2]).toContain('Enterprise');
  });

  it('names what the default covers, rather than leaving it blank', async () => {
    renderPage({ rubrics: [summary()] });
    expect(await screen.findByText('Everything no segment scorecard claims')).toBeInTheDocument();
  });

  it("gives a segment scorecard its segment and its priority, which is what decides it", async () => {
    renderPage({ rubrics: [enterprise] });
    expect(await screen.findByText('Enterprise · Priority 10')).toBeInTheDocument();
  });

  it('badges a published scorecard with edits waiting', async () => {
    renderPage({ rubrics: [summary({ has_unpublished_changes: true })] });
    expect(await screen.findByText('Unpublished changes')).toBeInTheDocument();
  });

  it('does not badge one whose published version is current', async () => {
    renderPage({ rubrics: [summary({ has_unpublished_changes: false })] });
    await screen.findByRole('listitem');
    expect(screen.queryByText('Unpublished changes')).not.toBeInTheDocument();
  });

  it('says a draft is scoring nothing yet, rather than showing a version it has not got', async () => {
    renderPage({ rubrics: [summary({ status: 'draft', latest_version: null, has_unpublished_changes: true })] });
    expect(await screen.findByText('Draft — not scoring anything yet')).toBeInTheDocument();
    expect(screen.getByText('Draft')).toBeInTheDocument();
    // One badge, not two: "Draft" already says everything is unpublished.
    expect(screen.queryByText('Unpublished changes')).not.toBeInTheDocument();
  });

  it('names the published version otherwise', async () => {
    renderPage({ rubrics: [summary({ latest_version: { number: 4, published_at: '2026-10-27T09:00:00Z', published_by: 'Alice Admin', note: '' } })] });
    expect(await screen.findByText('Version 4')).toBeInTheDocument();
  });

  it('hides archived scorecards until asked', async () => {
    renderPage({ rubrics: [summary(), summary({ id: 9, name: 'Retired', is_default: false, is_archived: true })] });
    await screen.findByText('Alfred default');
    expect(screen.queryByText('Retired')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('switch', { name: /show archived/i }));
    expect(await screen.findByText('Retired')).toBeInTheDocument();
  });

  it('sorts an archived scorecard last, whatever its priority', async () => {
    renderPage({
      rubrics: [
        summary({ id: 9, name: 'Retired', is_default: false, is_archived: true, priority: 99, segment: { id: 1, name: 'Old' } }),
        summary(),
        enterprise,
      ],
    });
    await userEvent.click(screen.getByRole('switch', { name: /show archived/i }));
    const listed = await rows();
    expect(listed[listed.length - 1]).toContain('Retired');
  });

  it('offers New scorecard and Archive to someone who may write', async () => {
    renderPage({ rubrics: [summary(), enterprise] });
    expect(await screen.findByRole('button', { name: /new scorecard/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Archive' })).toBeInTheDocument();
  });

  it('offers neither to a member without the capability', async () => {
    renderPage({ role: 'csm', rubrics: [summary(), enterprise] });
    await screen.findByText('Enterprise · Priority 10');
    expect(screen.queryByRole('button', { name: /new scorecard/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Archive' })).not.toBeInTheDocument();
  });

  it('never offers to archive the default, because the server would refuse it', async () => {
    // A workspace always has a default (HRA-7), and a button that will be
    // refused is worse than no button.
    renderPage({ rubrics: [summary()] });
    await screen.findByRole('listitem');
    expect(screen.queryByRole('button', { name: 'Archive' })).not.toBeInTheDocument();
  });

  it('does not offer to archive one that already is', async () => {
    renderPage({ rubrics: [summary({ id: 9, name: 'Retired', is_default: false, is_archived: true })] });
    await userEvent.click(screen.getByRole('switch', { name: /show archived/i }));
    expect(await screen.findByText('Retired')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Archive' })).not.toBeInTheDocument();
  });

  it('opens the new-scorecard form with its segment consequence in words (FD-4)', async () => {
    renderPage({ rubrics: [summary()] });
    await userEvent.click(screen.getByRole('button', { name: /new scorecard/i }));
    expect(await screen.findByRole('heading', { name: 'New scorecard' })).toBeInTheDocument();
    expect(
      screen.getByText(
        'A segment rubric is applied to every matching record in the workspace, not only to the ones you own.',
      ),
    ).toBeInTheDocument();
  });

  it('asks for a priority only once a segment is chosen', async () => {
    // A default has no priority to set: it is what everything else falls back
    // to, and offering the field would imply it competes.
    renderPage({ rubrics: [summary()] });
    await userEvent.click(screen.getByRole('button', { name: /new scorecard/i }));
    expect(await screen.findByLabelText('Name')).toBeInTheDocument();
    expect(screen.queryByLabelText('Priority')).not.toBeInTheDocument();
  });
});

describe('HealthScoringPage: the Accounts tab (health rubric delivery 2)', () => {
  const accountDefault = summary({
    id: 21,
    applies_to: 'account',
    status: 'draft',
    latest_version: null,
    has_unpublished_changes: true,
  });

  it('asks for Account scorecards only', async () => {
    renderPage({ appliesTo: 'account', rubrics: [accountDefault] });
    await screen.findAllByRole('listitem');
    const urls = vi.mocked(globalThis.fetch).mock.calls.map(([input]) => String(input));
    expect(urls.some((url) => url.includes('/health/rubrics/?applies_to=account'))).toBe(true);
  });

  it('names Accounts, and opens a scorecard under its own tab', async () => {
    renderPage({ appliesTo: 'account', rubrics: [accountDefault] });
    expect(await screen.findByText('Account scorecards')).toBeInTheDocument();
    expect(screen.getByText(/Accounts are scored by the default scorecard/)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Alfred default/ })).toHaveAttribute('href', '/settings/health/accounts/21');
  });

  it('says why nothing scores an Account while the default is a draft', async () => {
    renderPage({ appliesTo: 'account', rubrics: [accountDefault] });
    expect(await screen.findByText(/Account scores are stored, not computed/)).toBeInTheDocument();
  });

  it('drops that note once the default is published', async () => {
    renderPage({ appliesTo: 'account', rubrics: [summary({ id: 21, applies_to: 'account' })] });
    await screen.findAllByRole('listitem');
    expect(screen.queryByText(/Account scores are stored, not computed/)).not.toBeInTheDocument();
  });

  it('never lists an Organization scorecard under Accounts', async () => {
    renderPage({ appliesTo: 'account', rubrics: [accountDefault, summary({ id: 1, name: 'Org default' })] });
    await screen.findAllByRole('listitem');
    expect(screen.queryByText('Org default')).not.toBeInTheDocument();
  });

  it('never shows the Account note on the Organizations tab', async () => {
    renderPage({ rubrics: [summary()] });
    await screen.findAllByRole('listitem');
    expect(screen.queryByText(/Account scores are stored, not computed/)).not.toBeInTheDocument();
  });
});
