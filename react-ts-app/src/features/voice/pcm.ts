// Audio as the voice socket carries it (backend services/voice): 16-bit
// mono PCM, 16 kHz up from the microphone and 24 kHz down from Alfred.

export const INPUT_RATE = 16000;
export const OUTPUT_RATE = 24000;

/** Browser samples (-1..1) at `fromRate`, as 16 kHz 16-bit PCM. Each output
 *  sample is the mean of the input samples it covers, so speech above the
 *  new rate's range does not fold back in as noise. */
export function toPcm16(samples: Float32Array, fromRate: number, toRate = INPUT_RATE): ArrayBuffer {
  const ratio = fromRate / toRate;
  const length = ratio <= 1 ? samples.length : Math.floor(samples.length / ratio);
  const out = new DataView(new ArrayBuffer(length * 2));
  for (let i = 0; i < length; i++) {
    let value: number;
    if (ratio <= 1) value = samples[i];
    else {
      const start = Math.floor(i * ratio);
      const end = Math.min(samples.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
      let sum = 0;
      for (let j = start; j < end; j++) sum += samples[j];
      value = sum / (end - start);
    }
    const clipped = Math.max(-1, Math.min(1, value));
    out.setInt16(i * 2, clipped < 0 ? clipped * 0x8000 : clipped * 0x7fff, true);
  }
  return out.buffer;
}

/** 16-bit PCM from the socket as samples a browser plays. An odd trailing byte is dropped. */
export function fromPcm16(data: ArrayBuffer): Float32Array<ArrayBuffer> {
  const view = new DataView(data);
  const out = new Float32Array(Math.floor(data.byteLength / 2));
  for (let i = 0; i < out.length; i++) out[i] = view.getInt16(i * 2, true) / 0x8000;
  return out;
}
