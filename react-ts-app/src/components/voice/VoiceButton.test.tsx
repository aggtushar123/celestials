import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { makeRulesStore } from '../../pages/rules/testPages';
import { VoiceButton } from './VoiceButton';

// The journey (e2e-style, with the socket and the audio devices faked): the
// button appears where voice is on; opening it opens a session; what Alfred
// says and finds is drawn; a send waits for Confirm; End closes the session.

const status = vi.hoisted(() => ({ enabled: true, fails: false }));
const played = vi.hoisted(() => ({ frames: 0, flushed: 0 }));

vi.mock('../../features/voice/voiceApi', () => ({
  fetchVoiceStatus: () =>
    status.fails
      ? Promise.reject(new Error('down'))
      : Promise.resolve({ enabled: status.enabled, path: '/ws/voice/', input_rate: 16000, output_rate: 24000, max_seconds: 600 }),
}));

vi.mock('../../features/voice/audioIO', () => ({
  canListen: () => false,
  startMic: () => Promise.reject(new Error('no microphone in tests')),
  createPlayer: () => ({
    play: () => {
      played.frames += 1;
    },
    flush: () => {
      played.flushed += 1;
    },
    close: () => undefined,
  }),
}));

class FakeSocket {
  static instances: FakeSocket[] = [];
  static OPEN = 1;
  readyState = 1;
  binaryType = '';
  sent: string[] = [];
  closed = false;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: { code: number; wasClean: boolean }) => void) | null = null;
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeSocket.instances.push(this);
  }
  send(data: string) {
    this.sent.push(data);
  }
  close() {
    this.closed = true;
  }
  /** The server says something. */
  push(message: object | ArrayBuffer) {
    act(() => this.onmessage?.({ data: message instanceof ArrayBuffer ? message : JSON.stringify(message) }));
  }
}

const DRAFT = { to: 'Ann Lee', subject: 'Our plan for your tickets', body: 'Hi Ann,\n\nWe hear you.' };

function renderButton() {
  return render(
    <Provider store={makeRulesStore()}>
      <VoiceButton />
    </Provider>,
  );
}

async function openSession() {
  renderButton();
  await userEvent.click(await screen.findByRole('button', { name: 'Talk to Alfred' }));
  const [socket] = FakeSocket.instances;
  return { socket, sheet: screen.getByRole('dialog', { name: 'Talk to Alfred' }) };
}

describe('Talk to Alfred', () => {
  beforeEach(() => {
    status.enabled = true;
    status.fails = false;
    played.frames = 0;
    played.flushed = 0;
    FakeSocket.instances = [];
    vi.stubGlobal('WebSocket', FakeSocket);
  });
  afterEach(() => vi.unstubAllGlobals());

  it('offers no microphone where voice is off, or when the answer fails', async () => {
    status.enabled = false;
    const { unmount } = renderButton();
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Talk to Alfred' })).not.toBeInTheDocument());
    unmount();
    status.fails = true;
    renderButton();
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Talk to Alfred' })).not.toBeInTheDocument());
    expect(FakeSocket.instances).toEqual([]);
  });

  it('opens a session with the signed-in token only when asked', async () => {
    renderButton();
    await screen.findByRole('button', { name: 'Talk to Alfred' });
    expect(FakeSocket.instances).toEqual([]);
    await userEvent.click(screen.getByRole('button', { name: 'Talk to Alfred' }));
    expect(FakeSocket.instances).toHaveLength(1);
    expect(FakeSocket.instances[0].url).toMatch(/\/ws\/voice\/\?token=.+/);
    expect(screen.getByRole('status')).toHaveTextContent('Connecting');
  });

  it('as a chat box tool it is the microphone alone, named for a screen reader, and opens the same session', async () => {
    render(
      <Provider store={makeRulesStore()}>
        <VoiceButton variant="tool" />
      </Provider>,
    );
    const tool = await screen.findByRole('button', { name: 'Talk to Alfred' });
    expect(tool).toHaveAttribute('title', 'Talk to Alfred');
    expect(tool).not.toHaveTextContent('Talk to Alfred');
    await userEvent.click(tool);
    expect(FakeSocket.instances).toHaveLength(1);
    expect(screen.getByRole('status')).toHaveTextContent('Connecting');
  });

  it('opened from a task, the session is told which one', async () => {
    render(
      <Provider store={makeRulesStore()}>
        <VoiceButton about="task:41" />
      </Provider>,
    );
    await userEvent.click(await screen.findByRole('button', { name: 'Talk to Alfred' }));
    expect(FakeSocket.instances[0].url).toMatch(/\/ws\/voice\/\?token=.+&about=task%3A41$/);
  });

  it('draws the brief Alfred speaks, plays his voice, and says when there is no microphone', async () => {
    const { socket, sheet } = await openSession();
    socket.push({ type: 'ready' });
    expect(within(sheet).getByText('Alfred could not use the microphone. You can type below.')).toBeInTheDocument();
    socket.push(new ArrayBuffer(480));
    socket.push({ type: 'transcript', role: 'alfred', text: 'Three things.' });
    socket.push({ type: 'tool', name: 'whats_waiting', state: 'running' });
    expect(screen.getByRole('status')).toHaveTextContent('Checking what is waiting');
    socket.push({
      type: 'tool',
      name: 'whats_waiting',
      state: 'done',
      result: { waiting: 3, items: [{ ref: 'bundle:1', title: 'Uber: health is falling', customer: 'Uber', priority: 'high' }] },
    });
    expect(played.frames).toBe(1);
    expect(within(sheet).getByText('Three things.')).toBeInTheDocument();
    expect(within(sheet).getByRole('region', { name: 'Waiting on you' })).toHaveTextContent('Uber: health is falling');
    socket.push({ type: 'interrupted' });
    expect(played.flushed).toBe(1);
    expect(screen.getByRole('status')).toHaveTextContent('Listening');
  });

  it('sends typed words, and Confirm only while a send is waiting', async () => {
    const { socket, sheet } = await openSession();
    socket.push({ type: 'ready' });
    await userEvent.type(within(sheet).getByLabelText('Type to Alfred'), 'Yes, send it{Enter}');
    expect(JSON.parse(socket.sent[0])).toEqual({ type: 'text', text: 'Yes, send it' });
    expect(within(sheet).queryByRole('button', { name: 'Confirm' })).not.toBeInTheDocument();
    socket.push({ type: 'tool', name: 'answer', state: 'done', result: { needs_confirmation: true, ref: 'bundle:1', will: 'Send an email', draft: DRAFT } });
    expect(within(sheet).getByRole('region', { name: 'Draft' })).toHaveTextContent('To: Ann Lee');
    await userEvent.click(within(sheet).getByRole('button', { name: 'Confirm' }));
    expect(JSON.parse(socket.sent[1])).toEqual({ type: 'confirm', ref: 'bundle:1' });
    socket.push({ type: 'tool', name: 'confirm', state: 'done', result: { confirmed: true, ran: { sent_to: 'Ann Lee' } } });
    expect(within(sheet).queryByRole('button', { name: 'Confirm' })).not.toBeInTheDocument();
    expect(within(sheet).queryByRole('region', { name: 'Draft' })).not.toBeInTheDocument();
  });

  it('shows why the server ended the session', async () => {
    const { socket, sheet } = await openSession();
    socket.push({ type: 'error', detail: 'The workspace has no AI credits left for voice this month.' });
    expect(within(sheet).getByText('The workspace has no AI credits left for voice this month.')).toBeInTheDocument();
    expect(within(sheet).queryByLabelText('Type to Alfred')).not.toBeInTheDocument();
  });

  it('ends the session and closes the socket on End', async () => {
    const { socket, sheet } = await openSession();
    socket.push({ type: 'ready' });
    await userEvent.click(within(sheet).getByRole('button', { name: 'End' }));
    expect(JSON.parse(socket.sent[0])).toEqual({ type: 'stop' });
    expect(socket.closed).toBe(true);
    expect(screen.queryByRole('dialog', { name: 'Talk to Alfred' })).not.toBeInTheDocument();
  });
});
