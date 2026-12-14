import processorUrl from './answer-worklet.js?url'

function waveFile(chunks: Int16Array<ArrayBuffer>[], sampleRate: number) {
  const size = chunks.reduce((n, c) => n + c.byteLength, 0)
  const header = new ArrayBuffer(44)
  const view = new DataView(header)
  const tag = (at: number, text: string) => [...text].forEach((s, i) => view.setUint8(at + i, s.charCodeAt(0)))
  tag(0, 'RIFF'); view.setUint32(4, 36 + size, true); tag(8, 'WAVE'); tag(12, 'fmt ')
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true)
  view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true); view.setUint16(34, 16, true); tag(36, 'data'); view.setUint32(40, size, true)
  return new Blob([header, ...chunks], { type: 'audio/wav' })
}

export async function captureAnswer(seconds: number, signal: AbortSignal, onReady: (stop: () => void, track: MediaStreamTrack) => void) {
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext) throw new Error('Recording is unavailable. Type your answer below.')
  const context = new AudioContext({ sampleRate: 16000 })
  let stream: MediaStream | undefined
  let node: AudioWorkletNode | undefined
  const close = () => {
    stream?.getTracks().forEach(t => t.stop())
    node?.disconnect()
    if (context.state !== 'closed') void context.close().catch(() => {})
  }
  signal.addEventListener('abort', close, { once: true })
  try {
    await context.resume()
    await context.audioWorklet.addModule(processorUrl)
    signal.throwIfAborted()
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true } })
    signal.throwIfAborted()
    const track = stream.getAudioTracks()[0]
    const source = context.createMediaStreamSource(stream)
    node = new AudioWorkletNode(context, 'answer-capture', { channelCount: 1, channelCountMode: 'explicit',
      processorOptions: { maxFrames: Math.min(Math.floor((32 * 1024 ** 2 - 44) / 2), seconds * context.sampleRate) } })
    const captured = node
    return await new Promise<Blob>((resolve, reject) => {
      const chunks: Int16Array<ArrayBuffer>[] = []
      const interrupted = () => reject(new Error('Recording interrupted. Record again or type your answer.'))
      signal.addEventListener('abort', interrupted, { once: true })
      captured.onprocessorerror = interrupted
      track.onended = interrupted
      captured.port.onmessage = e => {
        if (e.data === 'done') {
          if (chunks.length) resolve(waveFile(chunks, context.sampleRate))
          else interrupted()
        } else chunks.push(e.data)
      }
      // The worklet writes no output, so connecting it keeps the graph active without mic monitoring.
      source.connect(captured).connect(context.destination)
      onReady(() => captured.port.postMessage('stop'), track)
    })
  } finally {
    signal.removeEventListener('abort', close)
    close()
  }
}
