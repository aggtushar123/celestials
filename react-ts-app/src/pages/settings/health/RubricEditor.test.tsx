import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import authReducer from '../../../features/auth/authSlice';
import healthReducer, { initialHealthState } from '../../../features/health/healthSlice';
import type {
  CatalogueEntry,
  PreviewResponse,
  RubricDetail,
} from '../../../features/health/rubricTypes';
import { capabilitiesForRole } from '../../../test/capabilities';
import { RubricEditor } from './RubricEditor';

/**
 * The editor. Rows arrive through the real fetch rather than preloaded state,
 * because the page dispatches on mount and `pending` fires synchronously —
 * anything preloaded is replaced before an assertion can reach it.
 */

const entry = (over: Partial<CatalogueEntry> & { key: string }): CatalogueEntry => ({
  label: over.key,
  description: 'What it measures.',
  applies_to: ['organization'],
  default_weight: '1.0',
  default_enabled: false,
  available: true,
  unavailable_reason: '',
  settings: [],
  ...over,
});

const CATALOGUE: CatalogueEntry[] = [
  entry({
    key: 'customer_touch',
    label: 'Customer Touch',
    default_weight: '4.0',
    default_enabled: true,
    settings: [{ key: 'horizon_days', label: 'Days to zero', type: 'integer', default: 90, min: 7, max: 730 }],
  }),
  entry({ key: 'ai_pulse', label: 'AI Pulse', default_weight: '2.0', default_enabled: true }),
  entry({ key: 'nps', label: 'NPS', default_weight: '2.0' }),
  entry({
    key: 'ces',
    label: 'CES',
    available: false,
    unavailable_reason: 'Polarity not yet confirmed',
  }),
];

const RUBRIC: RubricDetail = {
  id: 7,
  name: 'Enterprise',
  applies_to: 'organization',
  segment: { id: 11, name: 'Enterprise' },
  priority: 10,
  is_default: false,
  is_archived: false,
  status: 'published',
  latest_version: { number: 1, published_at: '2026-10-27T09:00:00Z', published_by: 'Alice', note: '' },
  has_unpublished_changes: true,
  bands: { good_min: '7.0', average_min: '4.0' },
  components: [
    { key: 'customer_touch', label: 'Customer Touch', enabled: true, weight: '4.0', share: 66.7, when_missing: 'exclude', settings: { horizon_days: 90 }, position: 0 },
    { key: 'ai_pulse', label: 'AI Pulse', enabled: true, weight: '2.0', share: 33.3, when_missing: 'exclude', settings: {}, position: 1 },
  ],
};

const PREVIEW: PreviewResponse = {
  scored: 12,
  overridden_excluded: 2,
  unscorable: 1,
  distribution: { before: { good: 5, average: 4, poor: 3 }, after: { good: 3, average: 5, poor: 4 } },
  moved: { up: 2, down: 7, unchanged: 3 },
  movers: [
    { id: 904, name: 'Initech', before: '8.1', after: '6.4', before_band: 'good', after_band: 'average', change: '-1.7' },
  ],
  movers_hidden: 0,
};

function renderEditor({
  role = 'admin',
  rubric = RUBRIC,
  refuseComponents,
}: {
  role?: 'admin' | 'csm';
  rubric?: RubricDetail;
  refuseComponents?: string;
} = {}) {
  vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
    const url = String(input);
    const method = (init?.method ?? 'GET').toUpperCase();
    const json = (body: unknown, status = 200) =>
      Promise.resolve(
        new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
      );
    if (url.includes('/health/catalogue/')) return json({ components: CATALOGUE });
    if (url.includes('/components/')) {
      return refuseComponents ? json({ detail: refuseComponents }, 400) : json(rubric);
    }
    if (url.includes('/preview/')) return json(PREVIEW);
    if (url.includes('/publish/')) {
      return json({ version: { number: 2, published_at: '2026-10-28T09:00:00Z', published_by: 'Alice', note: '' }, recomputed: 9, overrides_kept: 2 });
    }
    if (method === 'PATCH') return json(rubric);
    return json(rubric);
  });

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
      health: { ...initialHealthState },
    },
  });

  render(
    <Provider store={store}>
      <MemoryRouter initialEntries={['/settings/health/organizations/7']}>
        <Routes>
          <Route path="/settings/health/organizations/:id" element={<RubricEditor />} />
        </Routes>
      </MemoryRouter>
    </Provider>,
  );
  return store;
}

const rowFor = async (label: string) => {
  const name = await screen.findByText(label);
  return name.closest('li') as HTMLElement;
};

const shareOf = async (label: string) =>
  (await screen.findByLabelText(`${label} share`)).textContent;

describe('RubricEditor: the rows', () => {
  it('gives every applicable catalogue entry a row, not only the enabled ones', async () => {
    // The API sends only the enabled components, so a screen built from the
    // response would hide what this workspace is *not* measuring.
    renderEditor();
    expect(await screen.findByText('Customer Touch')).toBeInTheDocument();
    expect(screen.getByText('NPS')).toBeInTheDocument();
    expect(screen.getByText('CES')).toBeInTheDocument();
  });

  it('switches on the stored ones and leaves the rest off', async () => {
    renderEditor();
    expect(await screen.findByRole('switch', { name: 'Customer Touch' })).toBeChecked();
    expect(screen.getByRole('switch', { name: 'NPS' })).not.toBeChecked();
  });

  it('shows a share for an enabled row and none for a switched-off one (FD-1)', async () => {
    renderEditor();
    expect(await shareOf('Customer Touch')).toBe('66.7%');
    expect(await shareOf('AI Pulse')).toBe('33.3%');
    expect(screen.queryByLabelText('NPS share')).not.toBeInTheDocument();
  });

  it('recomputes shares as a weight changes, without asking the server', async () => {
    renderEditor();
    const row = await rowFor('AI Pulse');
    const weight = within(row).getByLabelText('Weight');
    await userEvent.clear(weight);
    await userEvent.type(weight, '4');
    expect(await shareOf('AI Pulse')).toBe('50.0%');
    expect(await shareOf('Customer Touch')).toBe('50.0%');
  });

  it('recomputes shares when a row is switched on', async () => {
    renderEditor();
    await userEvent.click(await screen.findByRole('switch', { name: 'NPS' }));
    // 4 + 2 + 2: touch drops from 66.7 to 50.
    expect(await shareOf('Customer Touch')).toBe('50.0%');
    expect(await shareOf('NPS')).toBe('25.0%');
  });

  it('refuses a weight of zero in words, before the server has to', async () => {
    renderEditor();
    const row = await rowFor('AI Pulse');
    await userEvent.clear(within(row).getByLabelText('Weight'));
    await userEvent.type(within(row).getByLabelText('Weight'), '0');
    expect(within(row).getByRole('alert')).toHaveTextContent('A weight has to be greater than zero.');
  });

  it('renders an unavailable entry disabled, with its reason (FD-3)', async () => {
    renderEditor();
    const ces = await screen.findByRole('switch', { name: 'CES' });
    expect(ces).toBeDisabled();
    expect(screen.getByText('Polarity not yet confirmed')).toBeInTheDocument();
  });

  it('cannot switch an unavailable entry on', async () => {
    renderEditor();
    const ces = await screen.findByRole('switch', { name: 'CES' });
    await userEvent.click(ces);
    expect(ces).not.toBeChecked();
  });

  it("offers the thresholds the catalogue declares, with the entry's own default", async () => {
    renderEditor();
    const row = await rowFor('Customer Touch');
    expect(within(row).getByLabelText('Days to zero')).toHaveValue(90);
    expect(within(row).getByText('7–730')).toBeInTheDocument();
  });

  it('offers all three missing-data rules, and says what the default does', async () => {
    renderEditor();
    const row = await rowFor('AI Pulse');
    const select = within(row).getByLabelText('When there is no data');
    expect(select).toHaveValue('exclude');
    expect(
      within(row).getByText(/drops out and the others are rescaled.*This is how every score already works/s),
    ).toBeInTheDocument();
    await userEvent.selectOptions(select, 'zero');
    expect(within(row).getByText(/counts as nothing, and still counts towards the total/)).toBeInTheDocument();
  });
});

describe('RubricEditor: publishing (FD-2)', () => {
  it('will not publish before a preview, and says so', async () => {
    renderEditor();
    const publish = await screen.findByRole('button', { name: 'Publish' });
    expect(publish).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByText('Preview the change before publishing.')).toBeInTheDocument();
  });

  it('allows it once a preview has run', async () => {
    renderEditor();
    await userEvent.click(await screen.findByRole('button', { name: 'Preview changes' }));
    await screen.findByRole('dialog');
    const publish = within(screen.getByRole('dialog')).getByRole('button', { name: 'Publish' });
    expect(publish).not.toHaveAttribute('aria-disabled');
  });

  it('refuses again after an edit that followed the preview', async () => {
    renderEditor();
    await userEvent.click(await screen.findByRole('button', { name: 'Preview changes' }));
    await screen.findByRole('dialog');
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close' }));

    const row = await rowFor('AI Pulse');
    await userEvent.type(within(row).getByLabelText('Weight'), '1');
    expect(screen.getByRole('button', { name: 'Publish' })).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByText('Preview the change before publishing.')).toBeInTheDocument();
  });

  it('will not preview an empty scorecard', async () => {
    renderEditor();
    await userEvent.click(await screen.findByRole('switch', { name: 'Customer Touch' }));
    await userEvent.click(screen.getByRole('switch', { name: 'AI Pulse' }));
    expect(screen.getByRole('button', { name: 'Preview changes' })).toHaveAttribute('aria-disabled', 'true');
    expect(screen.getByText('Turn on at least one component before publishing.')).toBeInTheDocument();
  });

  it("shows the server's own refusal verbatim rather than inventing one", async () => {
    renderEditor({ refuseComponents: 'A scorecard needs at least one component.' });
    await userEvent.click(await screen.findByRole('button', { name: 'Preview changes' }));
    expect(await screen.findByText('A scorecard needs at least one component.')).toBeInTheDocument();
  });
});

describe('RubricEditor: bands (FD-5)', () => {
  it('offers two number fields rather than a slider', async () => {
    renderEditor();
    expect(await screen.findByLabelText('Good starts at')).toHaveValue(7);
    expect(screen.getByLabelText('Average starts at')).toHaveValue(4);
  });

  it('refuses an inverted pair inline', async () => {
    renderEditor();
    const good = await screen.findByLabelText('Good starts at');
    await userEvent.clear(good);
    await userEvent.type(good, '3');
    expect(screen.getByText('Good must be above average.')).toBeInTheDocument();
  });

  it('refuses equal cutoffs, which would make a score both', async () => {
    renderEditor();
    const good = await screen.findByLabelText('Good starts at');
    await userEvent.clear(good);
    await userEvent.type(good, '4');
    expect(screen.getByText('Good must be above average.')).toBeInTheDocument();
  });

  it('will not preview while the bands are impossible', async () => {
    renderEditor();
    const good = await screen.findByLabelText('Good starts at');
    await userEvent.clear(good);
    await userEvent.type(good, '3');
    expect(screen.getByRole('button', { name: 'Preview changes' })).toHaveAttribute('aria-disabled', 'true');
  });
});

describe('RubricEditor: without the capability', () => {
  it('shows the scorecard and says it is read-only', async () => {
    renderEditor({ role: 'csm' });
    expect(await screen.findByText(/You can see how this scorecard works, but not change it/)).toBeInTheDocument();
  });

  it('offers no Preview and no Publish', async () => {
    renderEditor({ role: 'csm' });
    await screen.findByText('Customer Touch');
    expect(screen.queryByRole('button', { name: 'Preview changes' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Publish' })).not.toBeInTheDocument();
  });

  it('leaves every control disabled rather than hiding what is measured', async () => {
    // A CSM has to be able to see why a customer scores what it does.
    renderEditor({ role: 'csm' });
    expect(await screen.findByRole('switch', { name: 'Customer Touch' })).toBeDisabled();
    expect(screen.getByLabelText('Good starts at')).toBeDisabled();
    const row = await rowFor('Customer Touch');
    expect(within(row).getByLabelText('Weight')).toBeDisabled();
    expect(within(row).getByLabelText('Days to zero')).toBeDisabled();
  });
});
