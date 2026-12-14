import { useEffect, useState } from 'react'
import { Download, RefreshCw } from 'lucide-react'
import { Back } from './ui'
import { PixelArt } from './PixelArt'
import { DeliveryNotes } from './RecordedAnswer'
import { api } from './resumeApi'
import { getSession, type Session } from './interviewApi'
import { downloadText, type Delivery } from './resume'

type Finding = { id: string; ordinal: number; question: string; answer: string; source: string; location: string;
  observation: string; next_step: string; answer_quote: string; status: 'limited' | 'supported'; delivery: Delivery | null }
type FinalReport = { session_id: string; answered: number; planned: number; role: string; mode: string;
  turns: Finding[]; strengths: number[]; priorities: number[]; timed: number; spoken: number }
type Envelope = { state: string; error?: string; result: FinalReport | null }

function exportFeedback(report: FinalReport) {
  const lines = ['Interview feedback', report.role, report.answered + ' of ' + report.planned + ' questions answered',
    'Answers with usable word timing: ' + report.timed, '', 'Strengths',
    ...report.strengths.map(i => 'Q' + report.turns[i].ordinal + ' · ' + report.turns[i].observation),
    '', 'Practice priorities', ...report.priorities.map(i => 'Q' + report.turns[i].ordinal + ' · ' + report.turns[i].next_step)]
  for (const t of report.turns) lines.push('', t.ordinal + '. ' + t.question, t.answer, 'Evidence: “' + t.answer_quote + '”',
    t.observation, t.next_step, 'Resume: ' + t.source + ' (' + t.location + ')', t.delivery?.timing === 'candidates'
      ? 'Original recording · possible patterns' : 'Speech delivery unmeasured.',
    ...(t.delivery?.events || []).map(e => e.start.toFixed(2) + '–' + e.end.toFixed(2) + 's · ' + e.kind + ' · ' + e.text))
  downloadText('interview-feedback.txt', lines.join('\n'))
}

export function FinalFeedback({ id, back, practice }: { id: string; back: () => void; practice: (rid: string) => Promise<void> }) {
  const [data, setData] = useState<Envelope>()
  const [session, setSession] = useState<Session>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [posting, setPosting] = useState(false)
  const path = '/interviews/' + id + '/report'
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    setError('')
    async function load() {
      const current = await getSession(id, signal)
      if (signal.aborted) return
      setSession(current)
      while (!signal.aborted) {
        const reply = await api<Envelope>(path, { signal })
        if (signal.aborted) return
        setData(reply)
        if (!['running','queued'].includes(reply.state)) return
        await new Promise(done => setTimeout(done, 500))
      }
    }
    load().catch(e => { if (!signal.aborted) setError(e.message) })
    return () => controller.abort()
  }, [id, attempt, path])
  async function retry() {
    setPosting(true); setError('')
    try { await api(path, { method:'POST' }); setAttempt(n => n + 1) }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not request feedback.') }
    finally { setPosting(false) }
  }
  const report = data?.result
  const answered = report?.answered ?? session?.turns.filter(t => t.answer !== null).length
  return <main className="shell inner-page final-feedback" id="main-content"><Back onClick={back}/>
    <header className="page-intro"><div><div className="eyebrow">Interview feedback</div><h1>{report ? 'Your interview review.' : 'Interview review.'}</h1>
      {session && <p>{answered} of {session.count} questions answered{session.target_role && ' · ' + session.target_role}</p>}</div><PixelArt type="buddy"/></header>
    {error && <p role="alert" className="inline-notice">{error} <button className="text-button" onClick={() => setAttempt(n => n+1)}>Reconnect</button></p>}
    {!report && <section className="surface setup-card" aria-live="polite">
      {data?.state === 'failed' || data?.state === 'unprepared' ? <>
        <h2>{data.state === 'failed' ? 'Feedback unavailable' : 'Generate feedback for this saved interview'}</h2>
        <p>{data.error === 'feedback_request_uncertain' ? 'The previous provider request may have completed. Retrying can use provider allowance.'
          : data.error ? 'Your answers are saved. Processing stopped (' + data.error + ').' : 'The report uses the answers you confirmed.'}</p>
        <button className="button" disabled={posting} onClick={retry}>{data.state === 'failed' ? 'Retry feedback' : 'Generate feedback'}</button></>
      : <p>{error ? 'The report could not be loaded.' : 'Reviewing your confirmed answers…'}</p>}
      {session && <details><summary>Confirmed answers</summary>{session.turns.filter(t=>t.answer !== null).map(t=><p key={t.id}><b>{t.question}</b><br/>{t.answer}</p>)}</details>}
    </section>}
    {report && <>{report.answered ? <>
      <section className="surface setup-card"><h2>What to practice next</h2>
        <p>{report.mode === 'local' ? 'Local practice feedback' : 'AI feedback'} · {report.spoken} recorded · {report.answered-report.spoken} typed · {report.timed} with usable word timing</p>
        <div className="feedback-pair"><section><h3>Strengths</h3>{report.strengths.length ? report.strengths.map(i=><p key={i}><b>Q{report.turns[i].ordinal}</b> · {report.turns[i].observation}</p>) : <p>There was too little evidence to identify a strength.</p>}</section>
        <section><h3>Practice priorities</h3>{report.priorities.map(i=><p key={i}><b>Q{report.turns[i].ordinal}</b> · {report.turns[i].next_step}</p>)}</section></div>
      </section>
      {report.turns.map(t=><article className="surface feedback-card" key={t.id}><div className="eyebrow">Question {t.ordinal}</div><h2>{t.question}</h2>
        <blockquote>“{t.answer_quote}”</blockquote><div className="feedback-pair"><section><h3>{t.status === 'limited' ? 'Evidence to develop' : 'What worked'}</h3><p>{t.observation}</p></section>
        <section><h3>Try next time</h3><p>{t.next_step}</p></section></div>
        <details><summary>Your confirmed answer</summary><p>{t.answer}</p></details>
        <details><summary>Resume evidence</summary><p>{t.source} · {t.location}</p></details><DeliveryNotes delivery={t.delivery}/></article>)}
      </> : <section className="surface setup-card"><h2>No answers to review yet</h2><p>Complete a question in your next interview to receive feedback.</p></section>}
      <div className="row wrap feedback-actions"><button className="button yellow" disabled={posting} onClick={async () => {
        if (!session) return
        setPosting(true)
        try { await practice(session.resume_id) } catch { setError('Could not reopen the resume.') } finally { setPosting(false) }
      }}><RefreshCw size={16}/>Practice again</button>
      {!!report.answered && <button className="button" onClick={()=>exportFeedback(report)}><Download size={16}/>Download feedback</button>}</div></>}
    </main>
}
