import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Check, CircleStop, Clock3, Download, FileText, Headphones, Keyboard, Mic, Radio, RefreshCw, Volume2, Video, VideoOff } from 'lucide-react'
import { PixelArt } from './PixelArt'
import { Back, Modal } from './ui'
import { CameraPreview, useInterviewCamera } from './InterviewCamera'
import { interviewerName, spokenLine, useInterviewVoices } from './interviewVoice'
import { downloadText, questions, reviewAnswer, type Answer, type Report, type Workspace } from './resume'

import { catalog, createSession, fromServer, getSession, reportFor, restore, submitTurn, type Catalog } from './interviewApi'
import { RecordedAnswer, DeliveryNotes } from './RecordedAnswer'
import { useInterviewAudio } from './interviewAudio'
import { createSpeechInput, joinAnswer, recognition, type VoiceInput } from './speechInput'

function stopSpeech() { window.speechSynthesis?.cancel() }
export type Run = { role: string; started: number; prompts: { question: string; quote: string; id?: string; location?: string }[]; answers: Answer[]; draft: string; voiceURI?: string; sessionId?: string; planJob?: string; voiceAlias?: string; maxTakeSeconds?: number; take?: string; takeReady?: boolean; dismissedTake?: string; typedPrefix?: string }

type Camera = ReturnType<typeof useInterviewCamera>
type SetupProps = { ws: Workspace; back: () => void; begin: (r: Run) => void }
type RoomProps = { ws: Workspace; run: Run; setRun: (r: Run) => void; finish: (r: Report) => void }

export function InterviewSession({ ws, run, back, begin, setRun, finish }: SetupProps & Omit<RoomProps, 'run'> & { run: Run | null }) {
  const camera = useInterviewCamera()
  const { voices, ready } = useInterviewVoices()
  if (!run) return <Setup ws={ws} back={back} begin={begin} camera={camera} voices={voices}/>
  if (run.sessionId) return <ServerRoom key={run.sessionId} ws={ws} run={run} setRun={setRun} finish={finish} back={back} camera={camera}/>
  const voice = voices.find(item => item.voiceURI === run.voiceURI) ?? voices[0]
  return <Interview ws={ws} run={run} setRun={setRun} finish={finish} camera={camera} voice={voice} voiceReady={ready}/>
}

function ServerRoom({ ws, run, setRun, finish, back, camera }: RoomProps & { back: () => void; camera: Camera }) {
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const current = useRef({ run, setRun, finish })
  current.current = { run, setRun, finish }
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    restore(current.current.run, controller.signal).then(session => {
      if (controller.signal.aborted) return
      if (session.state === 'finished') { current.current.finish(reportFor(session)); return }
      current.current.setRun(fromServer(session, current.current.run)); setReady(true)
    }).catch(e => { if (!controller.signal.aborted) setError(e.message || 'Could not restore your interview.') })
    return () => controller.abort()
  }, [run.sessionId, attempt])
  if (!ready) return <main id="main-content" className="shell inner-page"><Back onClick={back}/>
    <h1>{error ? 'Interview unavailable' : 'Preparing your interview…'}</h1>
    <p role="status">{error || 'Building a question plan from your saved resume.'}</p>
    {error && <button className="button" onClick={() => setAttempt(a => a + 1)}>Reconnect</button>}</main>
  return <Interview ws={ws} run={run} setRun={setRun} finish={finish} camera={camera} voiceReady/>
}

function Setup({ ws, back, begin, camera, voices }: SetupProps & { camera: Camera; voices: SpeechSynthesisVoice[] }) {
  const [plan, setPlan] = useState<'free' | 'paid'>('free')
  const [role, setRole] = useState('')
  const [mic, setMic] = useState('')
  const [sound, setSound] = useState('')
  const [voiceURI, setVoiceURI] = useState('')
  const voice = voices.find(item => item.voiceURI === voiceURI) ?? voices[0]
  const server = !!ws.resume.mode
  const [available, setAvailable] = useState<Catalog>()
  const [voiceAlias, setAlias] = useState('')
  const [problem, setProblem] = useState('')
  const [catalogAttempt, setCatalogAttempt] = useState(0)
  const [starting, setStarting] = useState(false)
  const creating = useRef<AbortController | null>(null)
  const requestKey = useRef({ identity: '', key: '' })
  const audio = useInterviewAudio()
  const name = server ? (available?.voices.find(v => v.id === voiceAlias)?.label.split(' ')[0] || 'your interviewer') : interviewerName(voice)
  useEffect(() => {
    if (!server) return
    const controller = new AbortController()
    setProblem('')
    catalog(controller.signal).then(data => {
      if (!controller.signal.aborted) { setAvailable(data); setAlias(data.default) }
    }).catch(() => { if (!controller.signal.aborted) setProblem('Could not load the interviewer voices.') })
    return () => { controller.abort(); creating.current?.abort() }
  }, [server, catalogAttempt])
  async function startInterview() {
    stopSpeech(); audio.stop()
    if (!server) { begin({ role: role.trim(), voiceURI: voice?.voiceURI, started: Date.now(), prompts: questions(ws.resume, role.trim()), answers: [], draft: '' }); return }
    if (creating.current || !voiceAlias || plan !== 'free') return
    const controller = new AbortController()
    creating.current = controller; setStarting(true); setProblem('')
    const identity = JSON.stringify([ws.resume.id, role.trim(), voiceAlias])
    if (requestKey.current.identity !== identity) requestKey.current = { identity, key: crypto.randomUUID() }
    try {
      const ticket = await createSession(ws.resume.id, voiceAlias, role.trim(), requestKey.current.key, controller.signal)
      if (!controller.signal.aborted) begin({ sessionId: ticket.resource_id, planJob: ticket.job_id, role, voiceAlias, started: 0, prompts: [], answers: [], draft: '' })
    } catch (e) { if (!controller.signal.aborted) setProblem(e instanceof Error ? e.message : 'Could not start the interview.') }
    finally { if (!controller.signal.aborted) setStarting(false); creating.current = null }
  }
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false; stopSpeech() } }, [])
  async function checkMic() {
    setMic('Checking microphone…')
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw new Error()
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      stream.getTracks().forEach(t => t.stop())
      if (alive.current) setMic((server ? !!window.AudioWorkletNode : recognition()) ? 'Microphone ready.' : 'Microphone ready. Use typed answers in this browser.')
    } catch { if (alive.current) setMic('Microphone unavailable. Allow it in browser settings or type your answers.') }
  }
  function checkSound() {
    if (server) {
      void audio.play({ path: '/resumes/' + ws.resume.id + '/voices/' + voiceAlias + '/preview', preview: true,
        local: ws.resume.mode === 'local', alias: voiceAlias, text: 'Tell me how you tested the approach you chose for your project.' })
      return
    }
    if (!window.speechSynthesis) { setSound('Spoken prompts are unavailable. Each question also appears on screen.'); return }
    stopSpeech()
    const line = spokenLine('Hello, I’m ' + name + '. Let’s talk about your experience.', voice)
    line.onend = () => setSound('Sound test finished.')
    line.onerror = event => {
      if (event.error !== 'interrupted' && event.error !== 'canceled') setSound('Couldn’t play the voice. Check your audio output or try another voice.')
    }
    setSound('Playing a test phrase…'); window.speechSynthesis.speak(line)
  }
  return <main id="main-content" className="shell inner-page interview-setup"><Back onClick={back}/>
    <header className="page-intro"><div><div className="eyebrow"><Mic size={15}/>AI voice interview</div><h1>Set up your interview.</h1><p>Choose your interviewer’s voice and check your devices before the first question.</p></div></header>
    <div className="setup-grid"><section className="setup-stack">
      <div className="surface setup-card"><h2>Choose your session</h2><div className="plans" role="group" aria-label="Session plan">
      {(['free','paid'] as const).map(p => <button key={p} aria-pressed={plan === p} className={'plan ' + (plan === p ? 'chosen' : '')} onClick={() => setPlan(p)}>
        <span className="row spread"><span className="meta">{p === 'free' ? 'Free practice' : 'Paid interview'}</span><span className="radio-dot">{plan === p && <i/>}</span></span>
        <strong>{p === 'free' ? 'Free' : '₹49'}</strong><span>{p === 'free' ? '3 questions + feedback' : 'Per interview · coming soon'}</span></button>)}</div>
      {plan === 'paid' && <p role="status" className="inline-notice">Checkout will be available when payments launch. Choose Free to practice today.</p>}</div>
      <div className="surface setup-card"><h2>System check</h2><div className="device"><span className="device-icon"><Mic size={20}/></span><div><strong>Microphone</strong><p>{mic || 'Check your mic for spoken answers.'}</p></div><button className="button small" disabled={mic.startsWith('Checking')} onClick={checkMic}>Check mic</button></div>
      <div className="device"><span className="device-icon"><Headphones size={20}/></span><div><strong>Speakers or headphones</strong><p role="status">{audio.status || sound || (ws.resume.mode === 'local' ? 'Local mode previews an installed device voice.' : 'Listen to your selected interviewer.')}</p></div><button className="button small" disabled={server && !voiceAlias} onClick={checkSound}>Test sound</button></div>
      <div className="device"><span className="device-icon"><Video size={20}/></span><div><strong>Camera <span className="optional">(optional)</span></strong><p role="status">{camera.error || (camera.stream ? 'Your self-view will stay on when the interview starts.' : 'Check your framing with a private video preview.')}</p></div>
      <button className="button small" disabled={camera.pending} aria-pressed={!!camera.stream} onClick={camera.stream ? camera.stop : camera.start}>{camera.pending ? 'Opening camera…' : camera.stream ? 'Turn camera off' : 'Check camera'}</button></div>
      {camera.stream && <CameraPreview stream={camera.stream}/>}</div>
      <div className="surface setup-card"><label className="field">Target role <span className="muted">(optional)</span><input value={role} onChange={e => setRole(e.target.value)} maxLength={80} placeholder="e.g. Product designer"/></label></div>
    </section><aside className="surface coach"><PixelArt type="buddy"/><h2>Meet {name}.</h2><p>Your practice interviewer</p>
      <label className="voice-picker">Interviewer voice
        {server ? <select value={voiceAlias} disabled={!available || starting} onChange={e => { audio.stop(); setAlias(e.target.value) }}>
          {!available && <option value="">Loading voices…</option>}
          {available?.voices.map(v => <option key={v.id} value={v.id}>{v.label}</option>)}</select> : <select value={voice?.voiceURI ?? ''} disabled={!voices.length} onChange={e => { stopSpeech(); setSound(''); setVoiceURI(e.target.value) }}>
          {!voices.length && <option value="">Browser default</option>}
          {voices.map(item => <option key={item.voiceURI} value={item.voiceURI}>{item.name}</option>)}
        </select>}
      </label>
      <ul><li><FileText size={17}/><span>Questions based on <b>{ws.resume.name}</b></span></li><li><Keyboard size={17}/>Speak or type your answers</li><li><Check size={17}/>Get a transcript and feedback</li></ul>
      {problem && <p className="inline-notice" role="alert">{problem} {!available && <button className="text-button" onClick={() => setCatalogAttempt(a => a + 1)}>Reload voices</button>}</p>}
      <button className="button dark" disabled={plan !== 'free' || starting || (server && !voiceAlias)} onClick={startInterview}>{starting ? 'Starting…' : plan === 'free' ? 'Start free interview' : 'Payment coming soon'}</button>
      <small>{ws.resume.mode === 'local' ? 'Local practice uses device audio when available.' : ws.resume.mode ? 'Sarvam plans the questions, transcribes recordings and reviews your answers. Azure speaks the questions.' : 'Questions use local practice rules.'} Your browser may send audio to its speech service for live transcription.</small></aside></div></main>
}

function Interview({ ws, run, setRun, finish, camera, voice, voiceReady }: RoomProps & { camera: Camera; voice?: SpeechSynthesisVoice; voiceReady: boolean }) {
  const [tab, setTab] = useState('Transcript')
  const scrollPane = useRef<HTMLDivElement>(null)
  const answerBox = useRef<HTMLTextAreaElement>(null)
  const followLatest = useRef(true)
  const [listening, setListening] = useState(false)
  const [speaking, setSpeaking] = useState(false)
  const [notice, setNotice] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [now, setNow] = useState(Date.now)
  const rec = useRef<VoiceInput | null>(null)
  const latest = useRef(run)
  latest.current = run
  const audio = useInterviewAudio()
  const [saving, setSaving] = useState(false)
  const [captureBusy, setCaptureBusy] = useState(false)
  const pending = useRef<AbortController | null>(null)
  const submission = useRef({ identity: '', key: '' })
  useEffect(() => () => pending.current?.abort(), [])
  const name = run.sessionId ? (run.voiceAlias || 'Interviewer').replace(/^./, c => c.toUpperCase()) : interviewerName(voice)
  const i = run.answers.length
  const prompt = run.prompts[i]
  useLayoutEffect(() => {
    const pane = scrollPane.current
    if (tab === 'Transcript' && followLatest.current && pane) pane.scrollTop = pane.scrollHeight
  }, [tab, i, run.draft, camera.stream])
  useLayoutEffect(() => {
    const box = answerBox.current
    if (box && (listening || captureBusy)) box.scrollTop = box.scrollHeight
  }, [run.draft, listening, captureBusy])
  function stopMic() {
    const active = rec.current
    if (active) {
      active.onresult = null; active.onend = null; active.onerror = null
      active.abort(); rec.current = null
    }
    setListening(false)
  }
  function readQuestion() {
    if (run.sessionId) {
      stopMic()
      void audio.play({ path: '/questions/' + prompt.id + '/audio', local: ws.resume.mode === 'local',
        alias: run.voiceAlias!, text: prompt.question })
      return
    }
    if (!window.speechSynthesis) { setNotice('Voice output is unavailable. Read the question on screen.'); return }
    stopMic(); stopSpeech()
    const utterance = spokenLine(prompt.question, voice)
    utterance.onstart = () => setSpeaking(true)
    utterance.onend = () => setSpeaking(false)
    utterance.onerror = () => setSpeaking(false)
    window.speechSynthesis.speak(utterance)
  }
  useEffect(() => {
    if (!voiceReady) return
    if (!rec.current && !latest.current.draft.trim() && !latest.current.take) readQuestion()
    return () => { audio.stop(); stopSpeech(); stopMic() }
  }, [i, voiceReady])
  useEffect(() => {
    const interval = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(interval)
  }, [])
  function toggleMic() {
    if (listening) { rec.current?.stop(); return }
    audio.stop(); stopSpeech(); setSpeaking(false); setNotice('')
    const base = latest.current.draft.trim()
    const r = createSpeechInput(words => {
      const next = { ...latest.current, draft: joinAnswer(base, words) }
      latest.current = next; setRun(next)
    })
    if (!r) { setNotice('Speech input is unavailable in this browser. Type your answer below.'); return }
    r.onerror = e => {
      setNotice(e.error === 'not-allowed' ? 'Microphone permission was denied. Allow access or type below.' : 'Speech input paused. You can retry or finish by typing.')
      setListening(false)
    }
    r.onend = () => { setListening(false); rec.current = null }
    rec.current = r
    try { r.start(); setListening(true) } catch { stopMic(); setNotice('Couldn’t start the microphone. Type your answer or try again.') }
  }
  async function save(end: boolean) {
    if (pending.current) return
    audio.stop(); stopSpeech(); stopMic()
    const active = latest.current
    if (active.sessionId) {
      const controller = new AbortController()
      pending.current = controller; setSaving(true); setNotice('')
      const identity = JSON.stringify([prompt.id, active.draft.trim(), active.take, end])
      if (identity !== submission.current.identity) submission.current = { identity, key: crypto.randomUUID() }
      try {
        const session = await submitTurn(active, end, submission.current.key, controller.signal)
        if (controller.signal.aborted) return
        if (session.state === 'finished') finish(reportFor(session))
        else { setRun(fromServer(session, active)); setConfirm(false) }
      } catch (e) {
        if (controller.signal.aborted) return
        setConfirm(false)
        // Reconcile a committed turn after a lost response or submission in another tab.
        try {
          const session = await getSession(active.sessionId, controller.signal)
          if (controller.signal.aborted) return
          if (session.state === 'finished') { finish(reportFor(session)); return }
          const restored = fromServer(session, active)
          setRun(restored)
          if (restored.answers.length !== active.answers.length) { setNotice('Restored the current question.'); return }
        } catch { /* Keep the draft available for retry. */ }
        if (!controller.signal.aborted) setNotice(e instanceof Error ? e.message : 'Could not save. Retry your answer.')
      } finally { pending.current = null; if (!controller.signal.aborted) setSaving(false) }
      return
    }
    const answers = active.draft.trim() ? [...active.answers, { ...prompt, text: active.draft.trim() }] : active.answers
    if (end || answers.length === run.prompts.length) finish({ date: new Date().toISOString(), role: run.role, total: run.prompts.length, answers })
    else { setRun({ ...run, answers, draft: '' }); setNotice('') }
  }
  const seconds = Math.max(0, Math.floor((now - run.started)/1000))
  const elapsed = [Math.floor(seconds/60), seconds%60].map(v => String(v).padStart(2, '0')).join(':')
  return <main id="main-content" className="shell room"><div className="row spread wrap room-bar"><span className="row"><span className="eyebrow"><Radio size={16}/>Practice session</span><span className="clock"><Clock3 size={14}/>{elapsed}</span></span><button className="button small" disabled={saving || captureBusy} onClick={() => { audio.stop(); stopSpeech(); stopMic(); setConfirm(true) }}><CircleStop size={15}/>End interview</button></div>
    <div className="room-grid"><section className="surface question-room"><div className="question-body"><div className="row spread wrap"><span className="meta">Question {i+1} of {run.prompts.length}</span><span className="status-tag" aria-live="polite">{listening ? 'Listening' : speaking || audio.speaking ? name + ' is speaking' : 'Your turn'}</span></div>
      <div className="question-center"><PixelArt type="buddy"/><h1>{prompt.question}</h1></div></div>
      <div className="answer-box"><div className="row spread wrap"><label htmlFor="answer"><b>Your answer</b></label><button className="text-button" disabled={listening || saving || captureBusy} onClick={readQuestion}><Volume2 size={15}/>Repeat question</button></div>
      <textarea ref={answerBox} id="answer" value={run.draft} readOnly={listening || saving || captureBusy} maxLength={12000} onChange={e => setRun({ ...run, draft: e.target.value, typedPrefix: undefined })} rows={4} placeholder="Speak using the microphone, or type your answer here…"/>
      {run.sessionId && <RecordedAnswer key={prompt.id} run={run} setRun={setRun} local={ws.resume.mode === 'local'} saving={saving} onBusy={setCaptureBusy} stopPlayback={() => { audio.stop(); stopSpeech() }}/>}
      {audio.status && <p role="status" className="muted">{audio.status}</p>}
      {notice && <p role="status" className="inline-notice">{notice}</p>}
      {camera.error && <p role="status" className="inline-notice">{camera.error}</p>}
      <div className="row spread wrap"><div className="row wrap">{!run.sessionId && <button className={'button small ' + (listening ? 'lavender' : '')} disabled={saving} onClick={toggleMic}><Mic size={16}/>{listening ? 'Stop listening' : 'Speak'}</button>}
      <button className="button small" disabled={camera.pending} aria-pressed={!!camera.stream} onClick={camera.stream ? camera.stop : camera.start}>{camera.stream ? <VideoOff size={16}/> : <Video size={16}/>} {camera.pending ? 'Opening camera…' : camera.stream ? 'Hide camera' : 'Camera'}</button></div><button className="button dark" disabled={saving || captureBusy || !run.draft.trim() || (!!run.take && !run.takeReady)} onClick={() => save(false)}>{i + 1 === run.prompts.length ? 'Finish interview' : 'Next question'}</button></div></div></section>
      <aside className="room-side">
        <div className="room-reference">
          <div className="surface source-quote">
            <span className="eyebrow">From your resume</span>
            <blockquote>“{prompt.quote}”</blockquote>{prompt.location && <small>{prompt.location}</small>}
          </div>
          <div className="surface transcript">
            <div className="segments">{['Transcript', 'Resume'].map(t =>
              <button key={t} className={tab === t ? 'on' : ''} aria-pressed={tab === t}
                onClick={() => { followLatest.current = true; setTab(t) }}>{t}</button>
            )}</div>
            <div key={tab} ref={scrollPane} className="transcript-content" tabIndex={0} role="region" aria-label={tab}
              onScroll={e => {
                const pane = e.currentTarget
                followLatest.current = pane.scrollHeight - pane.clientHeight - pane.scrollTop < 8
              }}>
              {tab === 'Resume' ? <p className="pre">{ws.resume.text}</p> :
                [...run.answers, { ...prompt, text: run.draft }].map((a, n) =>
                  <div className="exchange" key={n}>
                    <span className="eyebrow">{name}</span><p>{a.question}</p>
                    {a.text && <><span className="eyebrow">You</span><p>{a.text}</p></>}
                  </div>
                )}
            </div>
          </div>
        </div>
        {camera.stream && <CameraPreview stream={camera.stream}/>}
      </aside></div>
      {confirm && <Modal title="Finish this interview?" close={() => setConfirm(false)}><p>Your completed answers and the current draft will appear in your feedback.</p><div className="modal-actions"><button className="button" onClick={() => setConfirm(false)}>Keep practicing</button><button className="button dark" disabled={saving} onClick={() => save(true)}>Finish and review</button></div></Modal>}
      </main>
}

export function Feedback({ report, back, retry }: { report: Report; back: () => void; retry: () => void }) {
  const exportReport = () => downloadText('interview-feedback.txt', 'Interview practice feedback\n\n' + report.answers.map((a, n) => {
    const feedback = reviewAnswer(a.text)
    return [n+1 + '. ' + a.question, 'Your answer: ' + a.text, feedback.strength, feedback.next].join('\n')
  }).join('\n\n'))
  return <main id="main-content" className="shell inner-page"><Back onClick={back}/><header className="page-intro"><div><div className="eyebrow"><Mic size={15}/>Interview feedback</div><h1>That’s a wrap.</h1><p>{report.answers.length} of {report.total} questions answered · Local practice feedback{report.role ? ' · ' + report.role : ''}</p></div><PixelArt type="buddy"/></header>
    {report.answers.length === 0 ? <div className="surface setup-card"><h2>No answers to review yet</h2><p>Complete a question to receive feedback on your answer.</p></div> : report.answers.map((a, n) => {
      const feedback = reviewAnswer(a.text)
      return <article className="surface feedback-card" key={n}><div className="eyebrow">Question {n+1}</div><h2>{a.question}</h2><details><summary>Your answer</summary><p>{a.text}</p></details><DeliveryNotes delivery={a.delivery}/><div className="feedback-pair"><section><h3>What worked</h3><p>{feedback.strength}</p></section><section><h3>Try next time</h3><p>{feedback.next}</p></section></div></article>
    })}<div className="row wrap feedback-actions"><button className="button yellow" onClick={retry}><RefreshCw size={16}/>Practice again</button>{!!report.answers.length && <button className="button" onClick={exportReport}><Download size={16}/>Download feedback</button>}</div></main>
}

