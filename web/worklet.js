// AudioWorklet: mono Float32 input -> 16 kHz PCM16LE for the relay.
// Linear interpolation keeps a fractional read position across 128-frame
// render quanta so the resampler does not drift or click at buffer edges.
class GhostgotchiMicProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.position = 0;
    this.pending = new Float32Array(0);
  }

  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input || input.length === 0) {
      return true;
    }

    const merged = new Float32Array(this.pending.length + input.length);
    merged.set(this.pending, 0);
    merged.set(input, this.pending.length);

    const samples = [];
    while (this.position + 1 < merged.length) {
      const index = Math.floor(this.position);
      const fraction = this.position - index;
      const value = merged[index] * (1 - fraction) + merged[index + 1] * fraction;
      const clamped = Math.max(-1, Math.min(1, value));
      samples.push(clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff);
      this.position += this.ratio;
    }

    const consumed = Math.floor(this.position);
    if (consumed >= merged.length) {
      // The next render quantum begins at absolute sample merged.length.
      // Keep the fractional/overflow offset relative to that future sample.
      this.position -= merged.length;
      this.pending = new Float32Array(0);
    } else if (consumed > 0) {
      this.pending = merged.slice(consumed);
      this.position -= consumed;
    } else {
      this.pending = merged;
    }

    if (samples.length > 0) {
      const pcm = new Int16Array(samples.length);
      for (let i = 0; i < samples.length; i += 1) {
        pcm[i] = samples[i];
      }
      this.port.postMessage(pcm, [pcm.buffer]);
    }
    return true;
  }
}

registerProcessor("ghostgotchi-mic", GhostgotchiMicProcessor);
