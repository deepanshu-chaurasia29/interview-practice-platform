import { useEffect, useRef, useState } from 'react'
import { Mic, Square } from 'lucide-react'
import { captureAnswer } from './answerRecorder'
import { joinAnswer, liveTranscript, recognition } from './speechInput'
import { api, type Ticket } from './resumeApi'
import { waitForJob } from './reviewApi'
import type { Delivery } from './resume'
import type { Run } from './Interview'

type Result = Delivery & { transcript: string }
type Props = { run: Run; local: boolean; saving: boolean; setRun: (run: Run) => void;
  onBusy: (busy: boolean) => void; stopPlayback: () => void }

export function DeliveryNotes({ delivery }: { delivery?: Delivery | null }) {
  if (!delivery || delivery.timing === 'unmeasured') return <p className="muted">Speech delivery unmeasured.</p>
  return <details className="speech-notes"><summary>Possible speech patterns</summary>
    <p>These examples come from the original recording. Word recognition can miss fillers and pauses.</p>
    {delivery.events.length ? <ul>{delivery.events.map((e, i) => <li key={i}>
      <b>{e.start.toFixed(2)}–{e.end.toFixed(2)}s</b> · {e.kind === 'gap' ? (e.end - e.start >= 2 ? 'Possible long pause' : 'Possible pause') : e.kind === 'phrase' ? 'Contextual phrase' : 'Possible filler'} · {e.text}
    </li>)}</ul> : <p>No candidates found in the timed words.</p>}</details>
}

export function RecordedAnswer({ run, local, saving, setRun, onBusy, stopPlayback }: Props) {
  const [phase, setPhase] = useState('idle')
  const [message, setMessage] = useState('')
  const [liveUnavailable, setLiveUnavailable] = useState(false)
  const [result, setResult] = useState<Result>()
  const [preview, setPreview] = useState('')
  const player = useRef<HTMLAudioElement>(null)
  const [attempt, setAttempt] = useState(0)
  const current = useRef(run)
  current.current = run
  const active = useRef<AbortController | null>(null)
  const finishCapture = useRef<(() => void) | undefined>(undefined)
  const retryFile = useRef<{ blob: Blob; key: string } | undefined>(undefined)
  const busy = ['opening','recording','finishing','sending','processing'].includes(phase) || (!!run.take && !run.takeReady && phase === 'idle')
  useEffect(() => { onBusy(busy); return () => onBusy(false) }, [busy, onBusy])
  useEffect(() => () => active.current?.abort(), [])
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview) }, [preview])
  useEffect(() => {
    if (!run.take) { setResult(undefined); return }
    const controller = new AbortController()
    const id = run.take
    if (!current.current.takeReady) setPhase('processing')
    async function retrieve() {
      await waitForJob({ job_id:id, resource_id:id }, controller.signal)
      const data = await api<{result: Result}>('/takes/' + id, { signal:controller.signal })
      if (controller.signal.aborted || current.current.take !== id) return
      const saved = current.current
      if (!local && !data.result.transcript.trim()) {
        setPhase('failed')
        setMessage('No transcript received. Record again or choose “Use typed answer”.')
        setRun({ ...saved, takeReady: false })
        return
      }
      // Only replace the provisional recognition. A restored, edited answer belongs to the candidate.
      const useServerText = !saved.takeReady && (saved.typedPrefix !== undefined || !saved.draft.trim())
      const draft = useServerText && data.result.transcript.trim()
        ? joinAnswer(saved.typedPrefix ?? '', data.result.transcript) : saved.draft
      setResult(data.result); setPhase('idle')
      setMessage(draft.trim() ? 'Review your answer above before submitting. Check names and technical terms.'
        : 'No transcript was available. Record again or type your answer above.')
      setRun({ ...saved, takeReady:true, typedPrefix:undefined, draft })
    }
    retrieve().catch(e => { if (!controller.signal.aborted) {
      setPhase('failed'); setMessage(e instanceof Error ? e.message : 'Transcription unavailable.')
    } })
    return () => controller.abort()
  }, [run.take, attempt])

  async function record(retry = false) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    player.current?.pause()
    stopPlayback(); setMessage('')
    try {
      if (!retry) {
        retryFile.current = undefined; setPhase('opening'); setLiveUnavailable(false)
        let finishTranscript: (() => Promise<void>) | undefined
        const blob = await captureAnswer(run.maxTakeSeconds!, controller.signal, (stop, track) => {
          const previous = current.current
          const prefix = previous.take ? '' : previous.draft
          const recording = { ...previous, take:undefined, takeReady:false, dismissedTake:previous.take ?? previous.dismissedTake,
            typedPrefix:prefix, draft:prefix }
          current.current = recording
          setRun(recording); setPreview(''); setPhase('recording')
          finishTranscript = liveTranscript(track, controller.signal, words => {
            if (controller.signal.aborted) return
            const next = { ...current.current, draft:joinAnswer(prefix, words) }
            current.current = next
            setRun(next)
          }, () => setLiveUnavailable(true))
          finishCapture.current = () => { void finishTranscript?.(); stop() }
        })
        controller.signal.throwIfAborted()
        setPhase('finishing')
        await finishTranscript?.()
        controller.signal.throwIfAborted()
        retryFile.current = {blob, key:crypto.randomUUID()}
        setPreview(URL.createObjectURL(blob))
      }
      const file = retryFile.current!
      setPhase('sending')
      const question = run.prompts[run.answers.length].id
      const ticket = await api<Ticket>('/questions/' + question + '/takes', { method:'POST', signal:controller.signal,
        headers:{ 'Content-Type':'audio/wav', 'Idempotency-Key':file.key }, body:file.blob })
      if (!controller.signal.aborted) {
        retryFile.current = undefined; setPhase('processing')
        setRun({ ...current.current, take:ticket.resource_id, takeReady:false })
      }
    } catch (e) {
      if (!controller.signal.aborted) {
        setPhase('failed')
        setMessage(e instanceof DOMException && e.name === 'NotAllowedError' ? 'Microphone permission denied. You can type your answer.'
          : e instanceof Error ? e.message : 'Recording unavailable. Type your answer or try again.')
      }
    } finally {
      controller.abort()
      active.current = null
      finishCapture.current = undefined
    }
  }

  function typeInstead() {
    active.current?.abort(); retryFile.current = undefined; setPreview(''); setMessage(''); setPhase('idle')
    setRun({ ...current.current, dismissedTake:current.current.take ?? current.current.dismissedTake,
      take:undefined, takeReady:false, typedPrefix:undefined })
  }
  return <section className="spoken-answer" aria-label="Recorded answer">
    <div className="row wrap">
      <button className="button small" disabled={saving || (busy && phase !== 'recording')}
        onClick={() => phase === 'recording' ? finishCapture.current?.() : void record()}>
        {phase === 'recording' ? <Square size={15}/> : <Mic size={16}/>}
        {phase === 'recording' ? 'Stop recording' : run.take ? 'Record again' : 'Record answer'}</button>
      {(run.take || phase !== 'idle') && <button className="text-button" disabled={saving} onClick={typeInstead}>Use typed answer</button>}
      {retryFile.current && phase === 'failed' && <button className="text-button" onClick={() => void record(true)}>Retry upload</button>}
      {run.take && phase === 'failed' && <button className="text-button" onClick={() => setAttempt(n => n + 1)}>Check transcript</button>}
    </div>
    <small role="status">{phase === 'recording' ? (liveUnavailable ? 'Still recording. Live transcription is unavailable.' : 'Listening… Your words appear above.') : phase === 'opening' ? 'Opening microphone…'
      : phase === 'finishing' ? 'Finishing transcript…' : phase === 'sending' ? 'Uploading recording…'
      : phase === 'processing' ? 'Processing your recording…' : message ||
      (recognition() ? 'Live transcription uses your browser’s speech service. ' : 'Live transcription is unavailable in this browser. ') +
      (local ? 'You can edit your answer after recording.' : 'Sarvam transcribes the recording when you stop.')}</small>
    {preview && !busy && <audio ref={player} controls src={preview} onPlay={stopPlayback} aria-label="Your recording"/>}
    {result && !busy && <><DeliveryNotes delivery={result}/>
      {result.transcript && run.draft !== result.transcript && <details><summary>Original transcript</summary><p>{result.transcript}</p>
        <button className="text-button" onClick={() => setRun({...current.current, draft:result.transcript})}>Use original transcript</button></details>}</>}
  </section>
}
