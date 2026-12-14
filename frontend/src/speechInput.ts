interface SpeechResult { [index: number]: { transcript: string } }
export interface VoiceInput {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((event: { results: ArrayLike<SpeechResult> }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start(track?: MediaStreamTrack): void
  stop(): void
  abort(): void
}

export function recognition() {
  const w = window as Window & { SpeechRecognition?: new () => VoiceInput; webkitSpeechRecognition?: new () => VoiceInput }
  return w.SpeechRecognition ?? w.webkitSpeechRecognition
}

export function joinAnswer(prefix: string, words: string) {
  return [prefix.trimEnd(), words.trim()].filter(Boolean).join(' ').slice(0, 12000)
}

export function createSpeechInput(onWords: (words: string) => void) {
  const Recognizer = recognition()
  if (!Recognizer) return
  const input = new Recognizer()
  input.lang = 'en-US'
  input.continuous = true
  input.interimResults = true
  // Each event includes earlier results and a revisable ending. Replace that ending on every update.
  input.onresult = event => {
    const words = Array.from(event.results, result => result[0].transcript.trim()).filter(Boolean).join(' ')
    if (words) onWords(words)
  }
  return input
}

export function liveTranscript(track: MediaStreamTrack, signal: AbortSignal,
                               onWords: (words: string) => void, unavailable: () => void) {
  let input: VoiceInput | undefined
  let previous = ''
  let segment = ''
  let stopping = false
  let timeout: number | undefined
  let resolveEnd: () => void
  const ended = new Promise<void>(resolve => { resolveEnd = resolve })

  function close() {
    window.clearTimeout(timeout)
    signal.removeEventListener('abort', close)
    if (input) {
      input.onresult = input.onend = input.onerror = null
      input.abort()
      input = undefined
    }
    resolveEnd()
  }
  function failed() {
    if (!stopping && !signal.aborted) unavailable()
    close()
  }
  function startSegment() {
    timeout = undefined
    if (!input || stopping || track.readyState === 'ended') { close(); return }
    try { input.start(track) } catch { failed() }
  }
  signal.addEventListener('abort', close, { once: true })
  try {
    input = createSpeechInput(words => {
      segment = words
      onWords(joinAnswer(previous, segment))
    })
    if (input) {
      input.onerror = event => { if (event.error !== 'no-speech') failed() }
      input.onend = () => {
        if (stopping || track.readyState === 'ended') { close(); return }
        // Browsers can finish a recognition session during a pause in a longer recording.
        previous = joinAnswer(previous, segment)
        segment = ''
        timeout = window.setTimeout(startSegment, 250)
      }
      startSegment()
    } else failed()
  } catch { failed() }

  return () => {
    if (input && !stopping) {
      stopping = true
      if (timeout !== undefined) { close(); return ended }
      // Give the recognizer time to finalize the last words even when Stop precedes its final event.
      timeout = window.setTimeout(close, 1500)
      try { input.stop() } catch { close() }
    }
    return ended
  }
}
