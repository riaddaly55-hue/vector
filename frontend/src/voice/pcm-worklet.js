/*
 * Audio worklet: microphone samples -> 16 kHz mono PCM16 frames of 512 samples (32 ms).
 * Runs only while the user has explicitly switched the microphone on (src/voice/capture.ts).
 * Nothing is stored: each frame is posted to the main thread and forgotten.
 */
const OUT_RATE = 16000;
const FRAME = 512;

class VectorPcm16 extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / OUT_RATE; // sampleRate is the AudioWorkletGlobalScope's context rate
    this.acc = 0; // fractional input position for decimation
    this.sum = 0;
    this.count = 0;
    this.buf = new Int16Array(FRAME);
    this.n = 0;
    this.energy = 0;
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      // box-filter decimation: average the input samples that fall into one output sample
      this.sum += ch[i];
      this.count += 1;
      this.acc += 1;
      if (this.acc >= this.ratio) {
        this.acc -= this.ratio;
        const v = Math.max(-1, Math.min(1, this.sum / this.count));
        this.sum = 0;
        this.count = 0;
        this.energy += v * v;
        this.buf[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
        if (this.n === FRAME) {
          const level = Math.min(1, Math.sqrt(this.energy / FRAME) * 4);
          this.port.postMessage({ pcm: this.buf.buffer, level }, [this.buf.buffer]);
          this.buf = new Int16Array(FRAME);
          this.n = 0;
          this.energy = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor("vector-pcm16", VectorPcm16);
