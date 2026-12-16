class EnergyVoiceMic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.chunkSize = Math.round(sampleRate / 10);
    this.samples = new Float32Array(this.chunkSize);
    this.length = 0;
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    for (const sample of channel) {
      this.samples[this.length++] = sample;
      if (this.length === this.chunkSize) {
        this.port.postMessage(this.samples, [this.samples.buffer]);
        this.samples = new Float32Array(this.chunkSize);
        this.length = 0;
      }
    }
    return true;
  }
}

registerProcessor('energy-voice-mic', EnergyVoiceMic);
