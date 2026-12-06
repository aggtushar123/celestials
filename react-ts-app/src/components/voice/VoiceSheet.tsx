import { useVoice } from '../../features/voice/useVoice';
import { VOICE } from '../../features/voice/voiceText';
import { BUTTON, PRIMARY, Sheet } from '../ui';
import { VoiceView } from './VoiceView';

/** A spoken session with Alfred, for as long as the sheet is open: opening
 *  it opens the session (and asks for the microphone), closing it ends it.
 *  Confirm is the second Yes that anything sent outside needs, as a press;
 *  saying "confirm" does the same. */
export function VoiceSheet({ onClose, about }: { onClose: () => void; about?: string }) {
  const { state, say, confirm, stop } = useVoice(about);
  const over = state.phase === 'ended';
  const close = () => {
    stop();
    onClose();
  };
  return (
    <Sheet
      title={VOICE.TITLE}
      description={VOICE.INTRO}
      onClose={close}
      footer={
        <>
          <button type="button" onClick={close} className={BUTTON}>
            {VOICE.END}
          </button>
          {state.pending && !over ? (
            <button type="button" onClick={confirm} className={PRIMARY}>
              {VOICE.CONFIRM}
            </button>
          ) : null}
        </>
      }
    >
      <VoiceView state={state} onSay={say} />
    </Sheet>
  );
}
