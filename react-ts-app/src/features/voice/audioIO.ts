// The browser's two ends of a spoken session: the microphone as 16 kHz PCM
// frames, and a player that queues Alfred's 24 kHz PCM back to back and can
// drop what is queued the moment the person speaks over him.
import { OUTPUT_RATE, fromPcm16, toPcm16 } from './pcm';

const FRAME = 4096;

export interface Mic {
  stop: () => void;
}

type AudioContextClass = typeof AudioContext;

function contextClass(): AudioContextClass | undefined {
  const scope = window as unknown as { AudioContext?: AudioContextClass; webkitAudioContext?: AudioContextClass };
  return scope.AudioContext ?? scope.webkitAudioContext;
}

export const canListen = () => Boolean(navigator.mediaDevices?.getUserMedia) && contextClass() !== undefined;

/** Start the microphone; `onFrame` gets each frame as 16 kHz PCM. Rejects
 *  when the person refuses the microphone or there is none. */
export async function startMic(onFrame: (frame: ArrayBuffer) => void): Promise<Mic> {
  const Context = contextClass();
  if (!Context || !navigator.mediaDevices?.getUserMedia) throw new Error('no microphone');
  // Echo cancellation matters here: without it Alfred hears himself on a
  // loudspeaker and takes it for the person talking over him.
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const context = new Context();
  const source = context.createMediaStreamSource(stream);
  // ScriptProcessor, not an AudioWorklet: a worklet needs its own module
  // file or a blob URL, and this runs unchanged in Safari on a phone.
  const tap = context.createScriptProcessor(FRAME, 1, 1);
  tap.onaudioprocess = (event) => onFrame(toPcm16(event.inputBuffer.getChannelData(0), context.sampleRate));
  const silent = context.createGain();
  silent.gain.value = 0;
  source.connect(tap);
  tap.connect(silent);
  silent.connect(context.destination);
  return {
    stop: () => {
      tap.onaudioprocess = null;
      source.disconnect();
      tap.disconnect();
      silent.disconnect();
      stream.getTracks().forEach((track) => track.stop());
      void context.close();
    },
  };
}

export interface Player {
  play: (pcm: ArrayBuffer) => void;
  /** Drop everything queued and playing. */
  flush: () => void;
  close: () => void;
}

export function createPlayer(): Player | null {
  const Context = contextClass();
  if (!Context) return null;
  const context = new Context();
  const playing = new Set<AudioBufferSourceNode>();
  let at = 0;
  return {
    play: (pcm) => {
      const samples = fromPcm16(pcm);
      if (samples.length === 0) return;
      // A browser may hold audio until the person has acted on the page.
      if (context.state === 'suspended') void context.resume();
      const buffer = context.createBuffer(1, samples.length, OUTPUT_RATE);
      buffer.copyToChannel(samples, 0);
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      at = Math.max(at, context.currentTime + 0.02);
      source.start(at);
      at += buffer.duration;
      playing.add(source);
      source.onended = () => playing.delete(source);
    },
    flush: () => {
      playing.forEach((source) => {
        source.onended = null;
        try {
          source.stop();
        } catch {
          // Already ended.
        }
      });
      playing.clear();
      at = 0;
    },
    close: () => {
      playing.clear();
      void context.close();
    },
  };
}
