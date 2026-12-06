import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { MemoryRouter, Routes } from 'react-router-dom';
import authReducer from '../features/auth/authSlice';
import healthReducer from '../features/health/healthSlice';
import { settingsRoutes } from '../pages/settings/routes';
import { capabilitiesForRole } from '../test/capabilities';
import type {
  CatalogueEntry,
  RubricDetail,
  RubricSummary,
  RubricVersionDetail,
} from '../features/health/rubricTypes';

/**
 * End-to-end: Settings › Health scoring, through the real route tree, the
 * real slice and the real components, against a fake server.
 *
 * Alice finds the scorecard her workspace already had, builds one bound to a
 * segment, weights it her way, is refused Publish until she has previewed,
 * previews, publishes, and sees the new version in the history. Carl, a CSM,
 * opens the same page and finds nothing on it that writes.
 *
 * The server here is a small in-memory one rather than a pile of per-URL
 * stubs: the flow depends on state moving between requests — a scorecard
 * created by one call is listed by the next, components replaced by a PUT
 * come back from the GET, a publish adds a version — and stubs that each
 * answer in isolation would let a broken flow pass.
 */

const CATALOGUE: CatalogueEntry[] = [
  {
    key: 'customer_touch',
    label: 'Customer Touch',
    description: 'How recently anyone touched this record.',
    applies_to: ['organization', 'account'],
    default_weight: '4.0',
    default_enabled: true,
    available: true,
    unavailable_reason: '',
    settings: [{ key: 'horizon_days', label: 'Days to zero', type: 'integer', default: 90, min: 7, max: 730 }],
  },
  {
    key: 'ai_pulse',
    label: 'AI Pulse',
    description: "The model's own read of the relationship.",
    applies_to: ['organization', 'account'],
    default_weight: '2.0',
    default_enabled: true,
    available: true,
    unavailable_reason: '',
    settings: [],
  },
  {
    key: 'ces',
    label: 'CES',
    description: 'Customer effort score.',
    applies_to: ['organization'],
    default_weight: '1.0',
    default_enabled: false,
    available: false,
    unavailable_reason: 'Polarity not yet confirmed',
    settings: [],
  },
];

const DEFAULT_RUBRIC: RubricDetail = {
  id: 1,
  name: 'Alfred default',
  applies_to: 'organization',
  segment: null,
  priority: 0,
  is_default: true,
  is_archived: false,
  status: 'published',
  latest_version: { number: 1, published_at: '2026-10-20T09:00:00Z', published_by: null, note: 'The scorecard Alfred shipped with.' },
  has_unpublished_changes: false,
  bands: { good_min: '7.0', average_min: '4.0' },
  components: [
    { key: 'customer_touch', label: 'Customer Touch', enabled: true, weight: '4.0', share: 66.7, when_missing: 'exclude', settings: { horizon_days: 90 }, position: 0 },
    { key: 'ai_pulse', label: 'AI Pulse', enabled: true, weight: '2.0', share: 33.3, when_missing: 'exclude', settings: {}, position: 1 },
  ],
};

/** The Account default as a workspace gets it (delivery 2): a draft nothing is scored by yet. */
const ACCOUNT_DRAFT: RubricDetail = {
  ...DEFAULT_RUBRIC,
  id: 50,
  applies_to: 'account',
  status: 'draft',
  latest_version: null,
  has_unpublished_changes: true,
};

/** A fake server that remembers what it was told. */
function server() {
  const rubrics = new Map<number, RubricDetail>([
    [1, structuredClone(DEFAULT_RUBRIC)],
    [50, structuredClone(ACCOUNT_DRAFT)],
  ]);
  const versions = new Map<number, RubricVersionDetail[]>([
    [1, [{ ...DEFAULT_RUBRIC.latest_version!, bands: DEFAULT_RUBRIC.bands, components: DEFAULT_RUBRIC.components }]],
    [50, []],
  ]);
  let nextId = 2;

  /** The list shape: the detail without its components, as the API sends it. */
  const summary = ({ components, ...rest }: RubricDetail): RubricSummary => {
    void components;
    return rest;
  };

  const json = (body: unknown, status = 200) =>
    Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }));

  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? 'GET').toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    const id = Number(/\/health\/rubrics\/(\d+)/.exec(url)?.[1]);

    if (url.includes('/health/catalogue/')) return json({ components: CATALOGUE });
    if (url.includes('/segments/')) {
      return json([{ id: 11, name: 'Enterprise', kind: 'customer' }]);
    }
    if (url.includes('/components/') && method === 'PUT') {
      const rubric = rubrics.get(id)!;
      rubric.components = body.components.map((row: Record<string, unknown>, index: number) => ({
        ...row,
        label: CATALOGUE.find((entry) => entry.key === row.key)?.label ?? String(row.key),
        enabled: true,
        share: 0,
        position: index,
      }));
      rubric.has_unpublished_changes = true;
      return json(rubric);
    }
    if (url.includes('/preview/')) {
      return json({
        scored: 3,
        overridden_excluded: 1,
        unscorable: 1,
        distribution: { before: { good: 2, average: 1, poor: 0 }, after: { good: 1, average: 1, poor: 1 } },
        moved: { up: 0, down: 2, unchanged: 1 },
        movers: [{ id: 904, name: 'Initech', before: '8.1', after: '6.4', before_band: 'good', after_band: 'average', change: '-1.7' }],
        movers_hidden: 0,
      });
    }
    if (url.includes('/publish/')) {
      const rubric = rubrics.get(id)!;
      const number = (rubric.latest_version?.number ?? 0) + 1;
      const version: RubricVersionDetail = {
        number,
        published_at: '2026-10-29T09:00:00Z',
        published_by: 'Alice',
        note: body.note ?? '',
        bands: rubric.bands,
        components: rubric.components,
      };
      rubric.latest_version = { number, published_at: version.published_at, published_by: 'Alice', note: version.note };
      rubric.status = 'published';
      rubric.has_unpublished_changes = false;
      versions.set(id, [version, ...(versions.get(id) ?? [])]);
      return json({ version: rubric.latest_version, recomputed: 3, overrides_kept: 1 });
    }
    if (url.includes('/versions/')) {
      const rows = versions.get(id) ?? [];
      return json({ count: rows.length, results: rows });
    }
    if (url.includes('/health/rubrics/') && Number.isFinite(id)) {
      if (method === 'PATCH') {
        const rubric = rubrics.get(id)!;
        if (body.bands) rubric.bands = body.bands;
        return json(rubric);
      }
      return json(rubrics.get(id));
    }
    if (url.includes('/health/rubrics/') && method === 'POST') {
      const created: RubricDetail = {
        ...structuredClone(DEFAULT_RUBRIC),
        id: nextId,
        applies_to: body.applies_to,
        name: body.name,
        segment: body.segment ? { id: body.segment, name: 'Enterprise' } : null,
        priority: body.priority ?? 0,
        is_default: !body.segment,
        status: 'draft',
        latest_version: null,
        has_unpublished_changes: true,
      };
      rubrics.set(nextId, created);
      versions.set(nextId, []);
      nextId += 1;
      return json(created, 201);
    }
    if (url.includes('/health/rubrics/')) {
      const type = new URL(url, 'http://test').searchParams.get('applies_to');
      const rows = [...rubrics.values()].filter((rubric) => !type || rubric.applies_to === type).map(summary);
      return json({ count: rows.length, results: rows });
    }
    return json({});
  });

  return { fetchMock, rubrics, versions };
}

function renderAt(url: string, role: 'admin' | 'csm' = 'admin') {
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
        accessToken: 'token', refreshToken: 'refresh', isAuthenticated: true, isLoading: false, error: null,
      },
    },
  });
  render(
    <Provider store={store}>
      <MemoryRouter initialEntries={[url]}>
        <Routes>{settingsRoutes()}</Routes>
      </MemoryRouter>
    </Provider>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Settings › Health scoring, end to end', () => {
  it('an admin edits a scorecard, is made to preview, publishes, and sees the version', async () => {
    const { fetchMock } = server();
    vi.stubGlobal('fetch', fetchMock);
    renderAt('/settings/health/organizations');

    // 1. The workspace already has the scorecard it had before, published.
    expect(await screen.findByText('Alfred default')).toBeInTheDocument();
    expect(screen.getByText('Version 1')).toBeInTheDocument();
    expect(
      screen.getByText('Rubrics are read in this order. The first one that matches a record wins.'),
    ).toBeInTheDocument();

    // 2. A new one, bound to a segment, with its consequence said in words.
    await userEvent.click(screen.getByRole('button', { name: /new scorecard/i }));
    expect(
      await screen.findByText(
        'A segment rubric is applied to every matching record in the workspace, not only to the ones you own.',
      ),
    ).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('Name'), 'Enterprise');
    await userEvent.selectOptions(screen.getByLabelText('Segment'), '11');
    await userEvent.click(screen.getByRole('button', { name: 'Create scorecard' }));

    await waitFor(() => expect(screen.getAllByRole('listitem').length).toBeGreaterThan(1));
    expect(screen.getByText('Enterprise · Priority 10')).toBeInTheDocument();
  });

  it('refuses Publish until a preview has run, then takes it', async () => {
    const { fetchMock, versions } = server();
    vi.stubGlobal('fetch', fetchMock);
    renderAt('/settings/health/organizations/1');

    // Every catalogue entry has a row, including the one that cannot be used.
    expect(await screen.findByRole('switch', { name: 'Customer Touch' })).toBeChecked();
    expect(screen.getByRole('switch', { name: 'CES' })).toBeDisabled();
    expect(screen.getByText('Polarity not yet confirmed')).toBeInTheDocument();

    // A weight change moves the shares, with no request.
    const pulseRow = screen.getByText('AI Pulse').closest('li') as HTMLElement;
    await userEvent.clear(within(pulseRow).getByLabelText('Weight'));
    await userEvent.type(within(pulseRow).getByLabelText('Weight'), '4');
    expect(await screen.findByLabelText('AI Pulse share')).toHaveTextContent('50.0%');

    // Publish is refused, and says why.
    expect(screen.getByRole('button', { name: 'Publish' })).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByText('Preview the change before publishing.')).toBeInTheDocument();

    // Preview saves first, then opens with what would change.
    await userEvent.click(screen.getByRole('button', { name: 'Preview changes' }));
    const sheet = await screen.findByRole('dialog');
    expect(within(sheet).getByText('Now')).toBeInTheDocument();
    expect(within(sheet).getByText('After this change')).toBeInTheDocument();
    expect(
      within(sheet).getByText(
        '1 record with a manual override is not counted, because publishing does not change them.',
      ),
    ).toBeInTheDocument();
    expect(within(sheet).getByText('Initech')).toBeInTheDocument();

    // Publishing adds a version, and the history shows it.
    await userEvent.type(within(sheet).getByLabelText('Note (optional)'), 'Pulse matters more here');
    await userEvent.click(within(sheet).getByRole('button', { name: 'Publish' }));

    await waitFor(() => expect(versions.get(1)).toHaveLength(2));
    expect(versions.get(1)?.[0].note).toBe('Pulse matters more here');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(await screen.findByText('Pulse matters more here')).toBeInTheDocument();
    expect(await screen.findByText('Re-weighted: AI Pulse')).toBeInTheDocument();
  });

  it('a CSM reads the whole thing and finds no control that writes', async () => {
    const { fetchMock } = server();
    vi.stubGlobal('fetch', fetchMock);
    renderAt('/settings/health/organizations', 'csm');

    // Not bounced: reads are open to every member (HRA-2).
    expect(await screen.findByText('Alfred default')).toBeInTheDocument();
    expect(screen.getByText(/You can see how health is scored, but not change it/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /new scorecard/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Archive' })).not.toBeInTheDocument();
  });

  it('the Accounts tab: a draft nothing scores by yet, previewed and published (delivery 2)', async () => {
    const { fetchMock, versions } = server();
    vi.stubGlobal('fetch', fetchMock);
    renderAt('/settings/health/accounts');

    // 1. A tab beside Organizations, listing only Account scorecards, and
    //    saying why no Account is scored while the default is a draft.
    expect(await screen.findByText('Account scorecards')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Organizations' })).toBeInTheDocument();
    expect(screen.getByText(/Account scores are stored, not computed/)).toBeInTheDocument();
    expect(screen.getAllByRole('listitem')).toHaveLength(1);
    expect(screen.getByText('Draft')).toBeInTheDocument();

    // 2. Its editor, under the Accounts tab, offers only what an Account can
    //    feed: CES reads an Organization-only field, so it has no row here.
    await userEvent.click(screen.getByRole('link', { name: /Alfred default/ }));
    expect(await screen.findByText('Every Account no segment scorecard claims is scored by this one.')).toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Customer Touch' })).toBeChecked();
    expect(screen.queryByRole('switch', { name: 'CES' })).not.toBeInTheDocument();

    // 3. Preview, then publish: the movers are Accounts, and the version lands.
    await userEvent.click(screen.getByRole('button', { name: 'Preview changes' }));
    const sheet = await screen.findByRole('dialog');
    expect(within(sheet).getByRole('columnheader', { name: 'Account' })).toBeInTheDocument();
    await userEvent.click(within(sheet).getByRole('button', { name: 'Publish' }));
    await waitFor(() => expect(versions.get(50)).toHaveLength(1));
  });

  it('a CSM opens a scorecard read-only, with every control disabled', async () => {
    const { fetchMock } = server();
    vi.stubGlobal('fetch', fetchMock);
    renderAt('/settings/health/organizations/1', 'csm');

    // The explanation is the point: a CSM has to be able to see why a
    // customer scores what it does.
    expect(await screen.findByRole('switch', { name: 'Customer Touch' })).toBeDisabled();
    expect(screen.getByLabelText('Good starts at')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Preview changes' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publish' })).not.toBeInTheDocument();
  });
});
