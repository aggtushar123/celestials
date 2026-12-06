import { describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { START, reduce, type ServerMessage } from '../../features/voice/session';
import type { VoiceState } from '../../features/voice/useVoice';
import { VoiceView } from './VoiceView';

const DRAFT = { to: 'Ann Lee', subject: 'Our plan for your tickets', body: 'Hi Ann,\n\nWe hear you.' };
const state = (messages: ServerMessage[], micNote = ''): VoiceState => ({ ...messages.reduce(reduce, START), micNote });
const done = (name: string, result: object): ServerMessage => ({ type: 'tool', name, state: 'done', result });

describe('VoiceView', () => {
  it('says it is connecting, then listening', () => {
    const { rerender } = render(<VoiceView state={state([])} onSay={() => undefined} />);
    expect(screen.getByRole('status')).toHaveTextContent('Connecting');
    rerender(<VoiceView state={state([{ type: 'ready' }])} onSay={() => undefined} />);
    expect(screen.getByRole('status')).toHaveTextContent('Listening');
  });

  it('draws the conversation with who said each line', () => {
    render(
      <VoiceView
        state={state([
          { type: 'ready' },
          { type: 'transcript', role: 'user', text: 'What needs me today?' },
          { type: 'transcript', role: 'alfred', text: 'Three things.' },
        ])}
        onSay={() => undefined}
      />,
    );
    const lines = within(screen.getByRole('list', { name: 'Conversation with Alfred' })).getAllByText(/./, { selector: 'p' });
    expect(lines.map((line) => line.textContent)).toEqual(['You: What needs me today?', 'Alfred: Three things.']);
  });

  it('shows the brief with the urgent item marked', () => {
    render(
      <VoiceView
        state={state([
          done('whats_waiting', {
            waiting: 5,
            items: [
              { ref: 'bundle:1', title: 'Uber: health is falling', customer: 'Uber', priority: 'high' },
              { ref: 'suggestion:2', title: 'Acme needs a reply', customer: null, priority: 'normal' },
            ],
          }),
        ])}
        onSay={() => undefined}
      />,
    );
    const brief = screen.getByRole('region', { name: 'Waiting on you' });
    expect(within(brief).getAllByRole('listitem').map((row) => row.textContent)).toEqual(['Uber: health is fallingUberHigh priority', 'Acme needs a reply']);
  });

  it('shows what Alfred found and the draft he wrote', () => {
    render(
      <VoiceView
        state={state([
          done('answer', { ref: 'bundle:1', customer: 'Uber', ran: { diagnosis: 'Open tickets are up.', findings: ['Replies have slowed.'] } }),
          done('answer', { ref: 'bundle:1', ran: { drafted: DRAFT } }),
        ])}
        onSay={() => undefined}
      />,
    );
    const finding = screen.getByRole('region', { name: 'What Alfred found' });
    expect(finding).toHaveTextContent('Open tickets are up.');
    expect(within(finding).getByRole('listitem')).toHaveTextContent('Replies have slowed.');
    const draft = screen.getByRole('region', { name: 'Draft' });
    expect(draft).toHaveTextContent('To: Ann Lee');
    expect(draft).toHaveTextContent('Our plan for your tickets');
    expect(draft).toHaveTextContent('We hear you.');
  });

  it('says nothing has been sent while a send waits for its second Yes', () => {
    render(<VoiceView state={state([done('answer', { needs_confirmation: true, ref: 'bundle:1', draft: DRAFT })])} onSay={() => undefined} />);
    expect(screen.getByText('Nothing has been sent. Say "confirm" or press Confirm.')).toBeInTheDocument();
  });

  it('sends typed words and clears the box', async () => {
    const onSay = vi.fn();
    render(<VoiceView state={state([{ type: 'ready' }], 'Alfred could not use the microphone. You can type below.')} onSay={onSay} />);
    expect(screen.getByText('Alfred could not use the microphone. You can type below.')).toBeInTheDocument();
    const box = screen.getByLabelText('Type to Alfred');
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
    await userEvent.type(box, 'What needs me today?{Enter}');
    expect(onSay).toHaveBeenCalledWith('What needs me today?');
    expect(box).toHaveValue('');
  });

  it('shows why a session ended and takes no more words', () => {
    render(<VoiceView state={state([{ type: 'error', detail: 'This voice session reached its time limit.' }])} onSay={() => undefined} />);
    expect(screen.getByText('This voice session reached its time limit.')).toBeInTheDocument();
    expect(screen.queryByLabelText('Type to Alfred')).not.toBeInTheDocument();
  });
});
