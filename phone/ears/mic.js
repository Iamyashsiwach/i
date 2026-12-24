// Turns whatever rate the microphone runs at into frames of 512 samples at 16 kHz, which the models expect.
const STEP = 16000 / sampleRate, TAPS = 64;
// Drops what is too high for the new rate before thinning out, or it comes back as noise over the consonants.
const cut = 0.92 * Math.min(1, STEP);
const FILTER = Float32Array.from({ length: TAPS }, (_, i) => {
  const x = i - (TAPS - 1) / 2;
  return Math.sin(Math.PI * cut * x) / (Math.PI * x) * Math.sin(Math.PI * (i + 0.5) / TAPS) ** 2;
});

registerProcessor("mic", class extends AudioWorkletProcessor {
  past = new Float32Array(TAPS);
  at = 0;  // where the oldest sample in `past` is
  due = 0;
  frame = new Float32Array(512);
  filled = 0;

  process([[sound]]) {
    for (const x of sound ?? []) {
      this.past[this.at] = x;
      this.at = (this.at + 1) % TAPS;
      for (this.due += STEP; this.due >= 1; this.due--) {
        let sum = 0;
        for (let i = 0; i < TAPS; i++) sum += FILTER[i] * this.past[(this.at + i) % TAPS];
        this.frame[this.filled++] = sum;
        if (this.filled < 512) continue;
        this.port.postMessage(this.frame);
        this.filled = 0;
      }
    }
    return true;
  }
});
