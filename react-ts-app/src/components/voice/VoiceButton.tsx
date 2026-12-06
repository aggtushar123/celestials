import { useEffect, useState } from 'react';
import { Mic } from 'lucide-react';
import { fetchVoiceStatus } from '../../features/voice/voiceApi';
import { VOICE } from '../../features/voice/voiceText';
import { BUTTON } from '../ui';
import { VoiceSheet } from './VoiceSheet';

// The chat box's toolbar is compact from sm; on a phone the target is 44px.
const TOOL =
  'inline-flex min-h-11 min-w-11 items-center justify-center rounded-md text-ink-muted transition-colors hover:bg-subtle hover:text-ink focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent sm:min-h-6 sm:min-w-6';

/** "Talk to Alfred": shown only where voice is switched on for the
 *  deployment (`GET /voice/`). Until that answers, and when it fails,
 *  there is no button: a microphone that cannot work is worse than none. */
export function VoiceButton({ variant = 'button', about }: { variant?: 'button' | 'tool'; /** The task or item to start on (`task:41`, `bundle:12`). */ about?: string } = {}) {
  const [enabled, setEnabled] = useState(false);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let stale = false;
    fetchVoiceStatus().then(
      (status) => {
        if (!stale) setEnabled(status.enabled === true);
      },
      () => undefined,
    );
    return () => {
      stale = true;
    };
  }, []);
  if (!enabled) return null;
  return (
    <>
      {variant === 'tool' ? (
        // In a chat box's toolbar: the microphone alone, the size of its neighbours.
        <button type="button" onClick={() => setOpen(true)} aria-label={VOICE.OPEN} title={VOICE.OPEN} className={TOOL}>
          <Mic className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      ) : (
        <button type="button" onClick={() => setOpen(true)} className={BUTTON}>
          <Mic className="h-4 w-4" aria-hidden="true" />
          {VOICE.OPEN}
        </button>
      )}
      {open ? <VoiceSheet onClose={() => setOpen(false)} about={about} /> : null}
    </>
  );
}
