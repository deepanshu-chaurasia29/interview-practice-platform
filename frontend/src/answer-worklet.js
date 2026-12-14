class AnswerCapture extends AudioWorkletProcessor {
  constructor({ processorOptions }) {
    super()
    this.remaining = processorOptions.maxFrames
    this.buffer = new Int16Array(4096)
    this.used = 0
    this.done = false
    this.port.onmessage = () => this.finish()
  }
  flush() {
    if (this.used) {
      const samples = this.buffer.slice(0, this.used)
      this.port.postMessage(samples, [samples.buffer])
      this.used = 0
    }
  }
  finish() {
    if (this.done) return
    this.done = true
    this.flush()
    this.port.postMessage('done')
  }
  process(inputs) {
    if (this.done) return false
    const channel = inputs[0]?.[0]
    if (!channel) return true
    for (const value of channel) {
      const sample = Math.max(-1, Math.min(1, value))
      this.buffer[this.used++] = Math.round(sample * (sample < 0 ? 32768 : 32767))
      if (this.used === this.buffer.length) this.flush()
      if (--this.remaining === 0) { this.finish(); break }
    }
    return !this.done
  }
}
registerProcessor('answer-capture', AnswerCapture)
