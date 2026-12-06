// One spoken session with Alfred over `ws/voice/` (API contract, `voice`):
// the socket, the microphone and the player, as one hook.
import { useCallback, useEffect, useReducer, useRef } from 'react';
import { WS_BASE_URL } from '../../lib/socket';
import { useAppSelector } from '../../hooks';
import { canListen, createPlayer, startMic, type Mic, type Player } from './audioIO';
import { START, ended, reduce, type ServerMessage, type Session } from './session';

export const NO_MIC = 'Alfred could not use the microphone. You can type below.';
export const VOICE_OFF = 'Voice is not switched on for this workspace.';
export const SIGNED_OUT = 'Sign in again to talk to Alfred.';
export const LOST = 'The connection to Alfred was lost.';

type Action = { kind: 'message'; message: ServerMessage } | { kind: 'ended'; error: string } | { kind: 'mic'; note: string };

export interface VoiceState extends Session {
  /** Why there is no microphone, when there is none. */
  micNote: string;
}

function step(state: VoiceState, action: Action): VoiceState {
  if (action.kind === 'message') return { ...state, ...reduce(state, action.message) };
  if (action.kind === 'ended') return { ...state, ...ended(state, action.error) };
  return { ...state, micNote: action.note };
}

const CLOSE_REASONS: Record<number, string> = { 4003: SIGNED_OUT, 4004: VOICE_OFF };

export interface Voice {
  state: VoiceState;
  /** Typed words, where speaking is not possible. */
  say: (text: string) => void;
  /** The Confirm button: the second Yes, pressed. */
  confirm: () => void;
  stop: () => void;
}

/** Open a session for as long as the component is mounted. `about`: the
 *  task or item it was opened from (`task:41`, `bundle:12`), so Alfred starts
 *  on it. */
export function useVoice(about = ''): Voice {
  const token = useAppSelector((root) => root.auth.accessToken);
  const [state, dispatch] = useReducer(step, { ...START, micNote: '' });
  const socketRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!token) {
      dispatch({ kind: 'ended', error: SIGNED_OUT });
      return;
    }
    let mic: Mic | null = null;
    let over = false;
    let failed = false;
    const player: Player | null = createPlayer();
    const from = about ? `&about=${encodeURIComponent(about)}` : '';
    const socket = new WebSocket(`${WS_BASE_URL}/ws/voice/?token=${encodeURIComponent(token)}${from}`);
    socket.binaryType = 'arraybuffer';
    socketRef.current = socket;

    socket.onmessage = (event) => {
      if (typeof event.data !== 'string') {
        player?.play(event.data as ArrayBuffer);
        return;
      }
      let message: ServerMessage;
      try {
        message = JSON.parse(event.data) as ServerMessage;
      } catch {
        return;
      }
      if (message.type === 'interrupted') player?.flush();
      if (message.type === 'error') failed = true;
      dispatch({ kind: 'message', message });
      if (message.type === 'ready' && mic === null && !over) {
        if (!canListen()) {
          dispatch({ kind: 'mic', note: NO_MIC });
          return;
        }
        startMic((frame) => {
          if (socket.readyState === WebSocket.OPEN) socket.send(frame);
        }).then(
          (started) => {
            if (over) started.stop();
            else mic = started;
          },
          () => dispatch({ kind: 'mic', note: NO_MIC }),
        );
      }
    };
    socket.onclose = (event) => {
      if (over || failed) return;
      dispatch({ kind: 'ended', error: CLOSE_REASONS[event.code] ?? (event.wasClean ? '' : LOST) });
    };

    return () => {
      over = true;
      mic?.stop();
      player?.close();
      socket.onmessage = null;
      socket.onclose = null;
      socket.close();
      socketRef.current = null;
    };
  }, [token, about]);

  const send = useCallback((payload: object) => {
    const socket = socketRef.current;
    if (socket && socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(payload));
  }, []);

  const say = useCallback(
    (text: string) => {
      const words = text.trim();
      if (words) send({ type: 'text', text: words });
    },
    [send],
  );
  const pending = state.pending?.ref ?? null;
  const confirm = useCallback(() => {
    if (pending) send({ type: 'confirm', ref: pending });
  }, [send, pending]);
  const stop = useCallback(() => {
    send({ type: 'stop' });
    dispatch({ kind: 'ended', error: '' });
  }, [send]);

  return { state, say, confirm, stop };
}
