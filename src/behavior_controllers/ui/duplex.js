// Keep both directions on the same 24 kHz clock, independent of rendering.
class DuplexAudio extends AudioWorkletProcessor {
  constructor() {
    super();
    this.packet = new Float32Array(480);
    this.used = 0;
    this.queue = [];
    this.offset = 0;
    this.pending = 0;
    this.port.onmessage = ({data}) => {
      if (data === 'flush') {
        this.queue = [];
        this.offset = this.pending = 0;
      } else {
        const samples = new Float32Array(data);
        this.pending += samples.length;
        if (this.pending > sampleRate * 4) return this.port.postMessage('overflow');
        this.queue.push(samples);
      }
    };
  }

  process(inputs, outputs) {
    const mic = inputs[0][0];
    const speaker = outputs[0][0];
    for (let i = 0; i < speaker.length; i++) {
      this.packet[this.used++] = Math.max(-1, Math.min(1, mic?.[i] ?? 0));
      if (this.used === this.packet.length) {
        this.port.postMessage(this.packet);
        this.used = 0;
      }
      if (this.pending) {
        speaker[i] = this.queue[0][this.offset++];
        this.pending--;
        if (this.offset === this.queue[0].length) {
          this.queue.shift();
          this.offset = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor('duplex-audio', DuplexAudio);
