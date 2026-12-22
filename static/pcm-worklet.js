class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.targetRate = 16000;
    this.chunkSamples = 1600; // 100ms at 16kHz
    this.outputBuffer = new Int16Array(this.chunkSamples);
    this.outputIndex = 0;
    this.ratio = sampleRate / this.targetRate;
    this.phase = 0;
    this.acc = 0;
    this.accCount = 0;
    this.rmsSum = 0;
    this.rmsCount = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0] || input[0].length === 0) {
      return true;
    }

    const channel = input[0];
    for (let i = 0; i < channel.length; i++) {
      const sample = channel[i];
      this.acc += sample;
      this.accCount += 1;
      this.phase += 1;

      if (this.phase >= this.ratio) {
        this.phase -= this.ratio;
        const avg = this.accCount > 0 ? this.acc / this.accCount : sample;
        this.acc = 0;
        this.accCount = 0;

        const clamped = Math.max(-1, Math.min(1, avg));
        const int16 = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
        this.outputBuffer[this.outputIndex++] = int16;

        this.rmsSum += clamped * clamped;
        this.rmsCount += 1;

        if (this.outputIndex >= this.chunkSamples) {
          const copy = new Int16Array(this.outputBuffer);
          const rms = this.rmsCount > 0 ? Math.sqrt(this.rmsSum / this.rmsCount) : 0;
          this.port.postMessage({ pcm: copy.buffer, rms }, [copy.buffer]);
          this.outputIndex = 0;
          this.rmsSum = 0;
          this.rmsCount = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor("pcm-capture-processor", PcmCaptureProcessor);
