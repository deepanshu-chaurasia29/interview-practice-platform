import { useEffect, useRef, useState } from 'react'
import { waitForJob } from './reviewApi'
import { type Ticket } from './resumeApi'

type Playback = { path: string; preview?: boolean; local: boolean; alias: string; text: string }

async function playAzure(input: Playback, signal: AbortSignal, started: () => void) {
  let response = await fetch('/api/v1' + input.path, { signal, cache: 'no-store', method: input.preview ? 'POST' : 'GET' })
  if (!response.ok) throw new Error('Azure audio is unavailable. You can continue with the written question.')
  if (response.headers.get('content-type')?.includes('application/json')) {
    const ticket: Ticket & { state: string; url: string } = await response.json()
    if (ticket.state !== 'succeeded') await waitForJob(ticket, signal)
    response = await fetch(ticket.url, { signal, cache: 'no-store' })
  }
  if (!response.ok || !response.headers.get('content-type')?.includes('audio/wav')) throw new Error('Interviewer audio is unavailable. You can continue by typing.')
  const url = URL.createObjectURL(await response.blob())
  const audio = new Audio(url)
  try {
    await new Promise<void>((resolve, reject) => {
      if (signal.aborted) { resolve(); return }
      signal.addEventListener('abort', () => { audio.pause(); resolve() }, { once: true })
      audio.onplaying = started
      audio.onended = () => resolve()
      audio.onerror = () => reject(new Error('Unable to play this clip. Check your audio output.'))
      audio.play().catch(() => reject(new Error('Playback was blocked. Press Test sound or Repeat question to listen.')))
    })
  } finally { audio.pause(); URL.revokeObjectURL(url) }
}

async function playLocal(input: Playback, signal: AbortSignal, started: () => void) {
  const synth = window.speechSynthesis
  const voices = synth?.getVoices().filter(v => v.localService && /^en\b/i.test(v.lang)) || []
  const preferred = input.alias === 'adam' ? /\b(david|mark|alex|daniel|george)\b/i : /\b(zira|samantha|hazel|heera|jenny)\b/i
  const voice = voices.find(v => preferred.test(v.name)) || voices[0]
  if (!voice) throw new Error('No local English voice is available. The question is available as text.')
  const utterance = new SpeechSynthesisUtterance(input.text)
  utterance.voice = voice
  utterance.lang = voice.lang
  await new Promise<void>((resolve, reject) => {
    if (signal.aborted) { resolve(); return }
    signal.addEventListener('abort', () => { synth.cancel(); resolve() }, { once: true })
    utterance.onstart = started
    utterance.onend = () => resolve()
    utterance.onerror = () => reject(new Error('Device playback is unavailable. Continue by typing or repeat the question.'))
    synth.speak(utterance)
  })
}

export function useInterviewAudio() {
  const controller = useRef<AbortController | null>(null)
  const [status, setStatus] = useState('')
  const [speaking, setSpeaking] = useState(false)
  useEffect(() => () => controller.current?.abort(), [])
  function stop() {
    controller.current?.abort(); controller.current = null
    setSpeaking(false); setStatus('')
  }
  async function play(input: Playback) {
    stop()
    const active = new AbortController()
    controller.current = active
    setStatus(input.local ? 'Preparing device voice…' : 'Preparing interviewer audio…')
    const started = () => {
      if (!active.signal.aborted) { setSpeaking(true); setStatus(input.local ? 'Playing local device voice.' : 'Playing Azure voice.') }
    }
    try {
      await (input.local ? playLocal : playAzure)(input, active.signal, started)
      if (!active.signal.aborted) setStatus(input.preview ? 'Sound test finished.' : '')
    } catch (e) {
      if (!active.signal.aborted) setStatus(e instanceof Error ? e.message : 'Audio is unavailable.')
    } finally {
      if (!active.signal.aborted) { controller.current = null; setSpeaking(false) }
    }
  }
  return { play, stop, status, speaking }
}
