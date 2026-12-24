// Changes how fast the assistant speaks without changing its pitch (WSOLA): overlapping slices of the voice are laid
// closer together or further apart, each one shifted by a few milliseconds to where the wave continues smoothly.
// It works on the audio as it arrives, so it is the same for every Gemini model.
(function (root) {
  "use strict";

  const FRAME = 720; // 30 ms at 24 kHz: longer than a pitch period, shorter than a syllable
  const HOP = FRAME / 2;
  const SEEK = 200;

  const WINDOW = Float32Array.from({ length: FRAME }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / FRAME));

  class SpeechSpeed {
    constructor(rate = 1) {
      this.rate = 1;
      this.setRate(rate);
      this.reset();
    }

    setRate(rate) {
      this.rate = Math.min(2, Math.max(0.6, Number(rate) || 1));
    }

    reset() {
      this.input = new Float32Array(0);
      this.position = 0; // where the next slice should be taken from, before the small shift
      this.expected = -1; // where the previous slice would have gone on
      this.tail = new Float32Array(HOP); // second half of the last slice, waiting for the next one
    }

    // Returns the audio ready so far; the last few milliseconds stay inside until more arrives or flush() is called.
    process(chunk) {
      if (this.rate === 1 && !this.input.length && this.expected < 0) return chunk;
      const joined = new Float32Array(this.input.length + chunk.length);
      joined.set(this.input);
      joined.set(chunk, this.input.length);
      this.input = joined;

      const slices = [];
      while (this.position + SEEK + FRAME <= this.input.length && (this.expected < 0 || this.expected + HOP <= this.input.length)) {
        const start = this.expected < 0 ? 0 : this.bestStart(Math.round(this.position));
        const out = new Float32Array(HOP);
        for (let i = 0; i < HOP; i++) {
          out[i] = this.expected < 0 ? this.input[start + i] : this.tail[i] + this.input[start + i] * WINDOW[i];
          this.tail[i] = this.input[start + HOP + i] * WINDOW[HOP + i];
        }
        slices.push(out);
        this.expected = start + HOP;
        this.position += HOP * this.rate;
      }
      this.forget();
      return concat(slices);
    }

    // End of a sentence: what is left is played as it is.
    flush() {
      if (this.expected < 0) {
        const rest = this.input;
        this.reset();
        return rest;
      }
      const rest = this.input.slice(this.expected);
      const out = new Float32Array(rest.length);
      for (let i = 0; i < rest.length; i++) out[i] = i < HOP ? this.tail[i] + rest[i] * WINDOW[i] : rest[i];
      this.reset();
      return out;
    }

    // Shift around `middle` where the wave looks most like the natural continuation of the previous slice.
    bestStart(middle) {
      const from = Math.max(0, middle - SEEK);
      const to = Math.min(this.input.length - FRAME, middle + SEEK);
      let best = Math.min(Math.max(middle, from), to);
      let bestScore = -Infinity;
      for (const [step, low, high] of [[8, from, to], [1, null, null]]) {
        const a = low === null ? Math.max(from, best - 8) : low;
        const b = high === null ? Math.min(to, best + 8) : high;
        for (let start = a; start <= b; start += step) {
          let dot = 0;
          let energy = 1e-6;
          for (let i = 0; i < HOP; i += 4) {
            const value = this.input[start + i];
            dot += value * this.input[this.expected + i];
            energy += value * value;
          }
          const score = dot / Math.sqrt(energy);
          if (score > bestScore) {
            bestScore = score;
            best = start;
          }
        }
      }
      return best;
    }

    forget() {
      const drop = Math.floor(Math.min(this.position - SEEK, this.expected)) - 8;
      if (drop < 4800) return;
      this.input = this.input.slice(drop);
      this.position -= drop;
      this.expected -= drop;
    }
  }

  function concat(parts) {
    const out = new Float32Array(parts.reduce((sum, p) => sum + p.length, 0));
    let at = 0;
    for (const part of parts) {
      out.set(part, at);
      at += part.length;
    }
    return out;
  }

  root.SpeechSpeed = SpeechSpeed;
  if (typeof module !== "undefined") module.exports = { SpeechSpeed };
})(typeof window === "undefined" ? globalThis : window);
