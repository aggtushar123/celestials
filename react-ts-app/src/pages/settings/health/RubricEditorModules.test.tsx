import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import authReducer from '../../../features/auth/authSlice';
import healthReducer, { initialHealthState } from '../../../features/health/healthSlice';
import { JIRA_TICKETS, MODULE_CATALOGUE } from '../../../features/health/moduleFixtures';
import type { CatalogueEntry, ComponentWriteRow, RubricDetail } from '../../../features/health/rubricTypes';
import { capabilitiesForRole } from '../../../test/capabilities';
import { RubricEditor } from './RubricEditor';

/**
 * The Modules section of the scorecard editor (live health, delivery 3):
 * connector modules behind a switch, the workspace's own added and removed,
 * one weight total with the components, and one save. Rows arrive through
 * the real fetch, as in RubricEditor.test.tsx.
 */

const CATALOGUE: CatalogueEntry[] = [
  {
    key: 'ai_pulse', label: 'AI Pulse', description: 'What it measures.', applies_to: ['organization'],
    default_weight: '2.0', default_enabled: true, available: true, unavailable_reason: '', settings: [],
  },
];

const RUBRIC: RubricDetail = {
  id: 7,
  name: 'Alfred default',
  applies_to: 'organization',
  segment: null,
  priority: 0,
  is_default: true,
  is_archived: false,
  status: 'published',
  latest_version: { number: 1, published_at: '2026-10-27T09:00:00Z', published_by: 'Alice', note: '' },
  has_unpublished_changes: false,
  bands: { good_min: '7.0', average_min: '4.0' },
  components: [
    { key: 'ai_pulse', label: 'AI Pulse', enabled: true, weight: '2.0', share: 100, when_missing: 'exclude', settings: {}, position: 0 },
  ],
};

const OWN = {
  key: 'signal:c_abc', label: 'Renewal chatter', enabled: true, weight: '2.0', share: 50, when_missing: 'exclude' as const,
  settings: { name: 'Renewal chatter', source: '', kind: 'email', measure: 'count', window_days: 30, bad_at: 0, good_at: 5 },
  position: 1,
};

function renderEditor({ role = 'admin', rubric = RUBRIC, modules = MODULE_CATALOGUE as typeof MODULE_CATALOGUE | null }: {
  role?: 'admin' | 'csm';
  rubric?: RubricDetail;
  modules?: typeof MODULE_CATALOGUE | null;
} = {}) {
  const saved: ComponentWriteRow[][] = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
    const url = String(input);
    const json = (body: unknown) =>
      Promise.resolve(new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    if (url.includes('/health/catalogue/')) return json({ components: CATALOGUE, modules });
    if (url.includes('/components/')) {
      saved.push((JSON.parse(String(init?.body)) as { components: ComponentWriteRow[] }).components);
      return json(rubric);
    }
    if (url.includes('/preview/')) {
      return json({
        scored: 1, overridden_excluded: 0, unscorable: 0,
        distribution: { before: { good: 1, average: 0, poor: 0 }, after: { good: 0, average: 1, poor: 0 } },
        moved: { up: 0, down: 1, unchanged: 0 }, movers: [], movers_hidden: 0,
      });
    }
    if (url.includes('/versions/')) return json({ count: 0, results: [] });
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
  return saved;
}

const modulesList = () => screen.findByRole('list', { name: 'Modules' });
const rowOf = async (text: string) => (await within(await modulesList()).findByText(text)).closest('li') as HTMLElement;
const share = async (label: string) => (await screen.findByLabelText(`${label} share`)).textContent;

afterEach(() => vi.restoreAllMocks());

describe('RubricEditor: connector modules', () => {
  it('lists the ones this workspace can use, off, and says what to connect for the rest', async () => {
    renderEditor();
    expect(await screen.findByRole('switch', { name: 'Jira: tickets opened' })).not.toBeChecked();
    expect(screen.getByText('Tickets opened in Jira in the last 30 days. Fewer is healthier.')).toBeInTheDocument();
    expect(screen.queryByText('Zendesk: tickets opened')).not.toBeInTheDocument();
    expect(screen.getByText('More modules come with Zendesk and Slack. Connect one in Settings › Connections.')).toBeInTheDocument();
  });

  it('switched on, shares the weight total with the components and reads its definition back', async () => {
    renderEditor();
    await userEvent.click(await screen.findByRole('switch', { name: 'Jira: tickets opened' }));
    // AI Pulse 2.0 and the module's default 1.0.
    expect(await share('AI Pulse')).toBe('66.7%');
    expect(await share('Jira: tickets opened')).toBe('33.3%');
    const row = await rowOf('Jira: tickets opened');
    expect(row).toHaveTextContent('Counts tickets from Jira over the last 30 days. 10 scores zero and 0 scores full marks.');
    expect(within(row).getByLabelText('Scores zero at')).toHaveValue('10');
    // Its name, source and measure are the connector's: no fields for them.
    expect(within(row).queryByLabelText('Name')).not.toBeInTheDocument();
    expect(within(row).queryByRole('button', { name: /Remove/ })).not.toBeInTheDocument();
  });

  it('saves it as a component after the catalogue rows, with its thresholds as edited', async () => {
    const saved = renderEditor();
    await userEvent.click(await screen.findByRole('switch', { name: 'Jira: tickets opened' }));
    const row = await rowOf('Jira: tickets opened');
    const zero = within(row).getByLabelText('Scores zero at');
    await userEvent.clear(zero);
    await userEvent.type(zero, '25');
    await userEvent.click(screen.getByRole('button', { name: 'Preview changes' }));
    await screen.findByRole('dialog');
    expect(saved[0]).toEqual([
      { key: 'ai_pulse', weight: '2.0', when_missing: 'exclude', settings: {}, position: 0 },
      {
        key: 'signal:jira_ticket_volume', weight: '1.0', when_missing: 'exclude', position: 1,
        settings: { ...JIRA_TICKETS, bad_at: 25 },
      },
    ]);
  });

  it('keeps one whose connector is gone, switched on, and says what to connect', async () => {
    const zendesk = {
      ...OWN, key: 'signal:zendesk_ticket_volume', label: 'Zendesk: tickets opened',
      settings: { ...JIRA_TICKETS, name: 'Zendesk: tickets opened', source: 'zendesk' },
    };
    renderEditor({ rubric: { ...RUBRIC, components: [...RUBRIC.components, zendesk] } });
    expect(await screen.findByRole('switch', { name: 'Zendesk: tickets opened' })).toBeChecked();
    expect(await rowOf('Zendesk: tickets opened')).toHaveTextContent('Connect Zendesk first.');
  });
});

describe('RubricEditor: a workspace’s own modules', () => {
  it('shows a stored one with every part of its definition', async () => {
    renderEditor({ rubric: { ...RUBRIC, components: [...RUBRIC.components, OWN] } });
    const row = await rowOf('Renewal chatter');
    expect(within(row).getByLabelText('Name')).toHaveValue('Renewal chatter');
    expect(within(row).getByLabelText('Measure')).toHaveValue('count');
    expect(within(row).getByLabelText('Of')).toHaveValue('email');
    expect(within(row).getByLabelText('From')).toHaveValue('');
    expect(within(row).getByLabelText('Scores full marks at')).toHaveValue('5');
    expect(await share('Renewal chatter')).toBe('50.0%');
  });

  it('offers only connected sources', async () => {
    renderEditor({ rubric: { ...RUBRIC, components: [...RUBRIC.components, OWN] } });
    const from = within(await rowOf('Renewal chatter')).getByLabelText('From');
    expect(within(from).getAllByRole('option').map((option) => option.textContent)).toEqual(['Any source', 'Jira']);
  });

  it('adds one, refuses it until it is named, then saves what was chosen', async () => {
    const saved = renderEditor();
    await userEvent.click(await screen.findByRole('button', { name: 'Add a module' }));
    const row = await rowOf('New module');
    expect(within(row).getByRole('alert')).toHaveTextContent('Give the module a name.');
    expect(screen.getByRole('button', { name: 'Preview changes' })).toHaveAttribute('aria-disabled', 'true');

    await userEvent.type(within(row).getByLabelText('Name'), 'Critical tickets');
    await userEvent.selectOptions(within(row).getByLabelText('Measure'), 'flagged');
    expect(within(row).getByRole('alert')).toHaveTextContent('Choose which risk flag to count.');
    await userEvent.selectOptions(within(row).getByLabelText('Risk flag'), 'p1_ticket');
    await userEvent.selectOptions(within(row).getByLabelText('Of'), 'ticket');
    await userEvent.selectOptions(within(row).getByLabelText('From'), 'jira');
    expect(within(row).queryByRole('alert')).not.toBeInTheDocument();
    expect(row).toHaveTextContent('A record with nothing from this source in the last 90 days has no data for this module.');

    await userEvent.click(screen.getByRole('button', { name: 'Preview changes' }));
    await screen.findByRole('dialog');
    const sent = saved[0][1];
    expect(sent.key).toMatch(/^signal:c_[a-z0-9]+$/);
    expect(sent.settings).toEqual({
      name: 'Critical tickets', source: 'jira', kind: 'ticket', measure: 'flagged', flag: 'p1_ticket',
      window_days: 30, bad_at: 10, good_at: 0,
    });
  });

  it('drops the window for days since the last one', async () => {
    renderEditor({ rubric: { ...RUBRIC, components: [...RUBRIC.components, OWN] } });
    const row = await rowOf('Renewal chatter');
    expect(within(row).getByLabelText('Over the last (days)')).toBeInTheDocument();
    await userEvent.selectOptions(within(row).getByLabelText('Measure'), 'days_since_last');
    expect(within(row).queryByLabelText('Over the last (days)')).not.toBeInTheDocument();
  });

  it('removes one, and the shares close up', async () => {
    renderEditor({ rubric: { ...RUBRIC, components: [...RUBRIC.components, OWN] } });
    await userEvent.click(await screen.findByRole('button', { name: 'Remove Renewal chatter' }));
    expect(screen.queryByText('Renewal chatter')).not.toBeInTheDocument();
    expect(await share('AI Pulse')).toBe('100.0%');
  });
});

describe('RubricEditor: modules for someone who cannot edit, and on an older server', () => {
  it('shows a member the modules with no way to add, remove or change one', async () => {
    renderEditor({ role: 'csm', rubric: { ...RUBRIC, components: [...RUBRIC.components, OWN] } });
    const row = await rowOf('Renewal chatter');
    expect(within(row).getByLabelText('Name')).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Add a module' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Remove/ })).not.toBeInTheDocument();
    expect(screen.getByRole('switch', { name: 'Jira: tickets opened' })).toBeDisabled();
  });

  it('has no Modules section when the server sends no module catalogue', async () => {
    renderEditor({ modules: null });
    expect(await screen.findByRole('switch', { name: 'AI Pulse' })).toBeChecked();
    expect(screen.queryByRole('heading', { name: 'Modules' })).not.toBeInTheDocument();
  });
});
