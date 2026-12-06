import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider, useSelector } from 'react-redux';
import { configureStore } from '@reduxjs/toolkit';
import authReducer from '../../features/auth/authSlice';
import connectorsReducer, { type Connector } from '../../features/connectors/connectorsSlice';
import { WORKSPACE_TOOLS, pushState } from '../../features/connectors/connectionsText';
import { WorkspaceToolRow } from './WorkspaceToolRow';

/**
 * Instant updates on the Jira row (live health, delivery 4): the source
 * calls Alfred when an issue changes. Turning it on shows where Jira calls
 * and the secret, once; the secret never reaches the store.
 */

afterEach(() => vi.unstubAllGlobals());

const JIRA = {
  id: 6, provider: 'jira', provider_display: 'Jira Software', name: 'Jira', is_enabled: true,
  department: 'engineering', department_display: 'Engineering', customers: [], accounts: [], is_organisation_wide: true,
  ticket_count: 4, conversation_count: 0, call_count: 0, last_record_at: null, created_at: '2026-10-01T00:00:00Z',
  has_credentials: true, config: {}, status: 'connected', error: '', last_synced_at: '2026-11-28T09:30:00Z', last_sync_note: '',
  setup: { key: 'jira', label: 'Jira', uses_oauth: false, help: '', fields: [] },
  push: { supported: true, enabled: false, last_push_at: null },
} as unknown as Connector;

const SETUP = {
  url: 'https://app.example.com/api/v1/connectors/6/push/',
  token: 'one-time-push-secret',
  push: { supported: true, enabled: true, last_push_at: null },
};

function stubPush() {
  const calls: { url: string; method: string }[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const method = (init?.method ?? 'GET').toUpperCase();
      calls.push({ url: String(input), method });
      if (method === 'DELETE') return Promise.resolve(new Response(null, { status: 204 }));
      return Promise.resolve(new Response(JSON.stringify(SETUP), { status: 201, headers: { 'Content-Type': 'application/json' } }));
    }),
  );
  return calls;
}

function renderRow(connector: Connector) {
  const store = configureStore({
    reducer: { auth: authReducer, connectors: connectorsReducer },
    preloadedState: { connectors: { ...connectorsReducer(undefined, { type: 'init' }), items: [connector] } },
  });
  const tool = WORKSPACE_TOOLS.find((t) => t.id === 'jira')!;
  // Reads the store as the page does, so the row follows what a thunk changes.
  const Row = () => {
    const items = useSelector((state: ReturnType<typeof store.getState>) => state.connectors.items);
    return <WorkspaceToolRow tool={tool} connectors={items} onDisconnect={vi.fn()} onDisable={vi.fn()} />;
  };
  render(
    <Provider store={store}>
      <ul>
        <Row />
      </ul>
    </Provider>,
  );
  return store;
}

const openPanel = async () => {
  await userEvent.click(screen.getByRole('button', { name: 'More for Jira (workspace)' }));
  await userEvent.click(screen.getByRole('menuitem', { name: 'Instant updates' }));
};

describe('The Jira row: instant updates', () => {
  it('offers it for a connected source that supports it, and only then', async () => {
    renderRow(JIRA);
    await userEvent.click(screen.getByRole('button', { name: 'More for Jira (workspace)' }));
    expect(screen.getByRole('menuitem', { name: 'Instant updates' })).toBeInTheDocument();
  });

  it('is absent on an older backend and for a source that cannot push', async () => {
    renderRow({ ...JIRA, push: undefined } as Connector);
    await userEvent.click(screen.getByRole('button', { name: 'More for Jira (workspace)' }));
    expect(screen.queryByRole('menuitem', { name: 'Instant updates' })).toBeNull();
  });

  it('says so in the row once it is on', () => {
    renderRow({ ...JIRA, push: { supported: true, enabled: true, last_push_at: null } } as Connector);
    expect(screen.getByText(/instant updates on/)).toBeInTheDocument();
  });

  it('turning it on shows where Jira calls and the secret, once, and keeps the secret out of the store', async () => {
    const calls = stubPush();
    const store = renderRow(JIRA);
    await openPanel();
    expect(screen.getByText(/Jira can tell Alfred the moment an issue changes/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));

    expect(await screen.findByLabelText('Webhook address')).toHaveTextContent(SETUP.url);
    expect(screen.getByLabelText('Webhook secret')).toHaveTextContent(SETUP.token);
    expect(screen.getByText(/Create a WebHook/)).toBeInTheDocument();
    expect(calls).toEqual([{ url: expect.stringContaining('/connectors/6/push-secret/'), method: 'POST' }]);
    expect(store.getState().connectors.items[0].push).toEqual(SETUP.push);
    expect(JSON.stringify(store.getState())).not.toContain(SETUP.token);

    await userEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByLabelText('Webhook secret')).toBeNull();
  });

  it('already on: says when Jira last called, and can replace the secret or turn it off', async () => {
    const calls = stubPush();
    const store = renderRow({ ...JIRA, push: { supported: true, enabled: true, last_push_at: '2026-11-29T08:00:00Z' } } as Connector);
    await openPanel();
    expect(screen.getByText(/Last update from Jira/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Replace secret' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Turn off' }));
    expect(calls).toEqual([{ url: expect.stringContaining('/connectors/6/push-secret/'), method: 'DELETE' }]);
    expect(store.getState().connectors.items[0].push?.enabled).toBe(false);
  });

  it('shows a refusal and stays put', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(new Response(JSON.stringify({ detail: 'Connect this source first.' }), { status: 400, headers: { 'Content-Type': 'application/json' } }))),
    );
    renderRow(JIRA);
    await openPanel();
    await userEvent.click(screen.getByRole('button', { name: 'Turn on' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Connect this source first.');
    expect(screen.queryByLabelText('Webhook secret')).toBeNull();
  });
});

describe('connectionsText: when the source last called', () => {
  it('reads as a sentence, with or without a call yet', () => {
    const day = (iso: string) => `day ${iso}`;
    expect(pushState(null, day)).toBe('On. Nothing received from Jira yet.');
    expect(pushState('2026-11-29T08:00:00Z', day)).toBe('On. Last update from Jira day 2026-11-29.');
  });
});
