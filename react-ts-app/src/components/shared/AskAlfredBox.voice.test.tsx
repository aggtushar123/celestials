import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { AskAlfredBox } from './AskAlfredBox';

const status = vi.hoisted(() => ({ enabled: true }));

vi.mock('../../features/voice/voiceApi', () => ({
  fetchVoiceStatus: () => Promise.resolve({ enabled: status.enabled, path: '/ws/voice/', input_rate: 16000, output_rate: 24000, max_seconds: 600 }),
}));

describe("AskAlfredBox's microphone", () => {
  it('is Talk to Alfred where voice is switched on', async () => {
    status.enabled = true;
    render(<AskAlfredBox onSend={() => undefined} />);
    expect(await screen.findByRole('button', { name: 'Talk to Alfred' })).toBeInTheDocument();
  });

  it('is not shown where voice is off: never a microphone that cannot work', async () => {
    status.enabled = false;
    render(<AskAlfredBox onSend={() => undefined} />);
    await screen.findByRole('button', { name: 'Send' });
    expect(screen.queryByRole('button', { name: 'Talk to Alfred' })).not.toBeInTheDocument();
    expect(screen.queryByTitle('Voice command')).not.toBeInTheDocument();
  });
});
