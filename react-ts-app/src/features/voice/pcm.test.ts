import { describe, expect, it } from 'vitest';
import { fromPcm16, toPcm16 } from './pcm';

const ints = (buffer: ArrayBuffer) => Array.from(new Int16Array(buffer));

describe('voice PCM', () => {
  it('writes samples as little-endian 16-bit, clipped to the range', () => {
    const out = toPcm16(new Float32Array([0, 1, -1, 2, -2, 0.5]), 16000);
    expect(ints(out)).toEqual([0, 32767, -32768, 32767, -32768, 16383]);
    expect(new Uint8Array(out).slice(2, 4)).toEqual(new Uint8Array([0xff, 0x7f]));
  });

  it('brings a 48 kHz microphone down to 16 kHz by averaging each three samples', () => {
    const out = toPcm16(new Float32Array([0.3, 0.3, 0.3, -0.6, -0.6, -0.6, 1, 0, -1]), 48000);
    expect(ints(out)).toEqual([Math.trunc(0.3 * 32767), Math.trunc(-0.6 * 32768), 0]);
  });

  it('handles a rate that does not divide evenly, and an empty frame', () => {
    expect(new Int16Array(toPcm16(new Float32Array(441), 44100)).length).toBe(160);
    expect(toPcm16(new Float32Array(0), 48000).byteLength).toBe(0);
  });

  it('reads PCM back as samples and drops an odd trailing byte', () => {
    const bytes = new Uint8Array([0x00, 0x40, 0x00, 0xc0, 0x7f]);
    expect(Array.from(fromPcm16(bytes.buffer))).toEqual([0.5, -0.5]);
  });

  it('round-trips speech-level samples within one step', () => {
    const samples = new Float32Array([0.1, -0.25, 0.75, -0.9]);
    const back = fromPcm16(toPcm16(samples, 16000));
    samples.forEach((sample, index) => expect(Math.abs(back[index] - sample)).toBeLessThan(1 / 16000));
  });
});
