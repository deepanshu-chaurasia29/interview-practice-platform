import { useEffect, useState } from 'react'

// The Web Speech API exposes names and locales, but no gender metadata.
// Prefer these named English voices when the browser offers them.
const featured = ['Heera', 'Neerja', 'Aria', 'Jenny', 'Samantha', 'Ava', 'Hazel', 'Susan', 'Zira', 'Veena', 'Karen', 'Moira', 'Serena', 'Sonia', 'Victoria']
const featuredName = new RegExp('\\b(' + featured.join('|') + ')\\b', 'i')

function rank(voice: SpeechSynthesisVoice) {
  const known = featuredName.exec(voice.name)?.[1]
  if (known) return featured.findIndex(name => name.toLowerCase() === known.toLowerCase())
  if (/\bfemale\b/i.test(voice.name)) return featured.length
  return featured.length + (voice.default ? 1 : 2)
}

function availableVoices() {
  const voices = window.speechSynthesis?.getVoices?.() ?? []
  return voices.filter(v => /^en(?:[-_]|$)/i.test(v.lang))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name))
}

export function useInterviewVoices() {
  const [voices, setVoices] = useState(availableVoices)
  const [waited, setWaited] = useState(false)
  useEffect(() => {
    const synth = window.speechSynthesis
    const refresh = () => setVoices(availableVoices())
    synth?.addEventListener?.('voiceschanged', refresh)
    refresh()
    // Some engines speak with a default voice without ever listing a voice.
    const timeout = window.setTimeout(() => { refresh(); setWaited(true) }, 1200)
    return () => {
      window.clearTimeout(timeout)
      synth?.removeEventListener?.('voiceschanged', refresh)
    }
  }, [])
  return { voices, ready: voices.length > 0 || waited }
}

export function interviewerName(voice?: SpeechSynthesisVoice) {
  return voice?.name.match(featuredName)?.[1] ?? 'Bit'
}

export function spokenLine(text: string, voice?: SpeechSynthesisVoice) {
  const line = new SpeechSynthesisUtterance(text)
  if (voice) line.voice = voice
  line.lang = voice?.lang || 'en-US'
  line.rate = 0.97
  return line
}

