import { useEffect, useMemo, useRef, useState } from 'react'
import { Check, Copy, Download, FileText, Flame, Pencil, Undo2 } from 'lucide-react'
import { PixelArt } from './PixelArt'
import { Back } from './ui'
import { downloadText, revisedText, roastNotes, suggestions, type Edit, type Workspace } from './resume'

import { applyDraft, exportText, noTarget, requestReview, saveDecision, type Finding, type Improvement, type Score, type Target } from './reviewApi'
import { Scorecard, useReview, Waiting } from './ReviewSupport'
import { result as loadScan, reviewedResume } from './resumeApi'
import type { Resume } from './resume'

type Props = { ws: Workspace; update: (ws: Workspace) => void; back: () => void }
const levels = ['Mild', 'Spicy', 'Scorched']
export function Roast({ ws, update, back, improve }: Props & { improve: () => void }) {
  const review = useReview<{ findings: Finding[] }>(ws.resume, 'roast')
  const notes = useMemo(() => ws.resume.mode ? (review.data?.result.findings || []).map(f => ({
    section: f.section + ' · ' + f.location, line: f.quote, index: f.block_id, burns: f.tones, fix: f.fix, heat: f.heat,
  })) : roastNotes(ws.resume), [ws.resume, review.data])
  const score = notes.length ? Math.round(notes.reduce((n, v) => n + v.heat, 0) / (notes.length * 3) * 10) : 0
  const [copyStatus, setCopyStatus] = useState('')
  async function copy() {
    const feedback = notes.map(n => n.section + '\n“' + n.line + '”\n' + n.burns[ws.spice] + '\n' + n.fix).join('\n\n')
    try { await navigator.clipboard.writeText(feedback); setCopyStatus('Copied') }
    catch { downloadText('resume-roast.txt', feedback); setCopyStatus('Downloaded') }
  }
  if (ws.resume.mode && !review.data) return <Waiting back={back} error={review.error} retry={review.retry}/>
  return <main id="main-content" className="shell inner-page"><Back onClick={back}/>
    <header className="page-intro"><div><div className="eyebrow"><Flame size={15}/>Resume roast</div><h1>The roast is served.</h1><p>{ws.resume.mode === 'sarvam' ? 'Sarvam AI critique' : 'Local practice critique'} · Each observation cites your resume.</p></div><PixelArt type="roast"/></header>
    <div className="tools-bar"><span className="file-label"><FileText size={16}/>{ws.resume.name}</span><div className="seg-wrap"><span className="meta">Spice level</span><div className="segments">{levels.map((l, i) => <button aria-pressed={i === ws.spice} className={i === ws.spice ? 'on coral' : ''} key={l} onClick={() => { update({ ...ws, spice: i }); setCopyStatus('') }}>{l}</button>)}</div></div></div>
    <div className="meter-box surface"><div><span className="eyebrow">Burn meter</span><div className="meter-row"><span className="meter">{Array.from({ length: 10 }, (_, i) => <i key={i} className={i < score ? 'lit' : ''}/>)}</span><b>{score}/10</b></div></div><h2>{score >= 7 ? 'Give your claims some evidence.' : score >= 4 ? 'Good material. Make the impact clearer.' : 'Your details are doing the talking.'}</h2></div>
    <div className="roast-grid">{notes.map(n => <article key={n.index} className="surface note"><h3>{n.section}</h3><blockquote>“{n.line}”</blockquote><h4>{n.burns[ws.spice]}</h4><p><Check size={17}/><span><b>The fix. </b>{n.fix}</span></p></article>)}</div>
    {!notes.length && <p>Add experience or project details to your resume to get line-by-line feedback.</p>}
    <div className="action-bar surface"><div><h2>Ready to rewrite?</h2><p>Review edits alongside your resume.</p></div><div className="row wrap"><button className="button" onClick={copy}><Copy size={16}/>{copyStatus || 'Copy feedback'}</button><button className="button dark" onClick={improve}>Improve my resume</button></div></div>
  </main>
}
export function Improve({ ws, update, back, useDraft }: Props & { useDraft: (resume: Resume) => void }) {
  const target = ws.reviewTarget || noTarget
  const [targetForm, setTargetForm] = useState<Target>(target)
  const review = useReview<Improvement>(ws.resume, 'improve', target)
  const items = useMemo(() => ws.resume.mode ? (review.data?.result.edits || []).map(e => ({
    index: e.block_id, section: e.section, line: e.before, after: e.after, reason: e.reason, location: e.location,
  })) : suggestions(ws.resume).map(e => ({ ...e, index: String(e.index), reason: '', location: '' })), [review.data, ws.resume])
  const controller = useRef<AbortController | null>(null)
  const [working, setWorking] = useState('')
  const [notice, setNotice] = useState('')
  const [rescored, setRescored] = useState<Score>()
  useEffect(() => () => controller.current?.abort(), [])
  async function action(label: string, run: (signal: AbortSignal) => Promise<void>) {
    if (controller.current) return
    const active = new AbortController()
    controller.current = active
    setWorking(label); setNotice('')
    try { await run(active.signal) }
    catch (e) { if (!active.signal.aborted) setNotice(e instanceof Error ? e.message : 'Please retry this action.') }
    finally { controller.current = null; if (!active.signal.aborted) setWorking('') }
  }
  const [filter, setFilter] = useState('All')
  const [original, setOriginal] = useState(false)
  const [drafts, setDrafts] = useState<Record<string, string>>({})
  const [editing, setEditing] = useState<string | null>(null)
  const result = review.data?.preview ?? revisedText(ws)
  const byBlock: Record<string, Edit> = review.data?.decisions ?? ws.edits
  const decisions = Object.values(byBlock)
  const acceptedText = new Set(decisions.filter(d => d.status === 'accepted').map(d => d.text))
  function decide(index: string, edit?: Edit) {
    if (review.data) {
      const current = review.data
      const item = current.result.edits.find(e => e.block_id === index)!
      void action('Saving decision…', async signal => {
        const saved = await saveDecision(current, item, edit, signal)
        review.setData(saved); setEditing(null); setRescored(undefined)
        setDrafts(values => { const next = { ...values }; delete next[index]; return next })
        if (edit?.status === 'accepted') setOriginal(false)
      })
      return
    }
    const edits = { ...ws.edits }
    if (edit) edits[Number(index)] = edit
    else delete edits[Number(index)]
    update({ ...ws, edits }); setEditing(null)
    if (edit?.status === 'accepted') setOriginal(false)
  }
  function download() {
    const filename = ws.resume.name.replace(/\.[^.]+$/, '') + (original ? '-original' : '-revised') + '.txt'
    if (!review.data) return downloadText(filename, original ? ws.resume.text : result)
    const current = review.data
    void action('Preparing download…', async signal => {
      const id = original ? ws.resume.id : (await applyDraft(current, signal)).resource_id
      downloadText(filename, await exportText(id, signal))
    })
  }
  function scoreDraft() {
    if (!review.data) return
    const current = review.data
    void action('Scoring saved draft…', async signal => {
      const draft = await applyDraft(current, signal)
      const assessment = await requestReview<Improvement>(draft.resource_id, 'improve', target, signal, 'score_only')
      setRescored(assessment.result)
    })
  }
  if (ws.resume.mode && !review.data) return <Waiting back={back} error={review.error} retry={review.retry}/>
  return <main id="main-content" className="shell inner-page"><Back onClick={back}/>
    <header className="page-intro"><div><div className="eyebrow"><Pencil size={15}/>Resume workshop</div><h1>Improve your resume.</h1><p>Review each line, keep the edits you like, and download your draft.</p></div><PixelArt type="improve"/></header>
    {review.data && <><Scorecard title={ws.resume.mode === 'local' ? 'Local ATS estimate' : 'AI ATS estimate'} score={review.data.result}/>
      <details className="surface job-target"><summary>Tailor to a job description</summary>
        <label className="field">Target role (optional)<input value={targetForm.role} maxLength={160} onChange={e => setTargetForm({ ...targetForm, role: e.target.value })}/></label>
        <label className="field">Job description (optional)<textarea value={targetForm.description} maxLength={4000} rows={4} onChange={e => setTargetForm({ ...targetForm, description: e.target.value })}/></label>
        <button className="button small" disabled={!!working || (targetForm.role === target.role && targetForm.description === target.description)} onClick={() => {
          setFilter('All'); setDrafts({}); setEditing(null); setRescored(undefined); setNotice(''); update({ ...ws, reviewTarget: targetForm })
        }}>Update review</button></details>
      {!!review.data.result.questions_for_candidate.length && <section className="surface scorecard"><h2>Details to clarify</h2>
        <ul>{review.data.result.questions_for_candidate.map(q => <li key={q}>{q}</li>)}</ul></section>}
      {rescored && <Scorecard title="Saved draft ATS estimate" score={rescored}/>}</>}
    {working && <p role="status">{working}</p>}
    {notice && <div className="inline-notice" role="alert">{notice} <button className="text-button" onClick={() => { setNotice(''); setDrafts({}); setRescored(undefined); review.retry() }}>Reload review</button></div>}
    <div className="workshop"><section><h2>Suggested rewrites</h2><p className="muted">{decisions.length} of {items.length} reviewed · {decisions.filter(e => e.status === 'accepted').length} accepted</p>
    <progress aria-label="Review progress" max={Math.max(items.length, 1)} value={decisions.length}/>
    <div className="filters">{['All', ...new Set(items.map(i => i.section))].map(s => <button key={s} className={s === filter ? 'selected' : ''} aria-pressed={s === filter} onClick={() => setFilter(s)}>{s}</button>)}</div>
    {!items.length && <p>No supported rewrites were found. Your full resume is available to download.</p>}
    {items.filter(item => filter === 'All' || item.section === filter).map(item => {
      const decision = byBlock[item.index]
      const draft = drafts[item.index] ?? decision?.text ?? item.after
      const manual = item.line === item.after
      return <article className="surface rewrite" key={item.index}><div className="row spread"><h3>{item.section}{item.location && <small> · {item.location}</small>}</h3>{decision && <span className="status-tag">{decision.status}</span>}</div>
        <div className="before-after"><div><span className="eyebrow">Original</span><p>{item.line}</p></div>
        <div><span className="eyebrow">{manual && !decision ? 'Your draft' : 'Suggested'}</span>{editing === item.index ? <textarea aria-label="Revised line" rows={4} autoFocus value={draft} onChange={e => setDrafts({ ...drafts, [item.index]: e.target.value })}/> : <p>{draft}</p>}</div></div>
        <p className="muted">{item.reason || (manual ? 'Add a detail only you know, such as a decision, the audience, or what changed.' : 'This edit tightens the wording while keeping your original claim.')}</p>
        <div className="row spread wrap">{decision ? <button className="text-button" disabled={!!working} onClick={() => decide(item.index)}><Undo2 size={15}/>Undo decision</button> : <>
        <button className="text-button" disabled={!!working} onClick={() => setEditing(editing === item.index ? null : item.index)}><Pencil size={14}/>{editing === item.index ? 'Preview' : 'Edit wording'}</button>
        <div className="row"><button className="button small" disabled={!!working} onClick={() => decide(item.index, { status: 'skipped', text: item.line })}>Skip</button>
        <button className="button dark small" disabled={!!working || !draft.trim() || draft.trim() === item.line} onClick={() => decide(item.index, { status: 'accepted', text: draft.trim() })}>Accept</button></div></>}</div>
      </article>
    })}</section><aside className="preview surface"><div className="preview-head"><div className="row spread wrap"><h2>Resume preview</h2><div className="segments">{['Original', 'Revised'].map(label => {
      const isOriginal = label === 'Original'
      return <button key={label} className={original === isOriginal ? 'on' : ''} aria-pressed={original === isOriginal} onClick={() => setOriginal(isOriginal)}>{label}</button>
    })}</div></div><span className="file-label"><FileText size={14}/>{ws.resume.name}</span></div>
    <div className="paper-wrap" tabIndex={0} role="region" aria-label="Scrollable resume preview"><div className="resume-paper">{(original ? ws.resume.text : result).split('\n').map((line, i) => <div key={i} className={i === 0 ? 'resume-title' : !original && acceptedText.has(line) ? 'accepted-line' : ''}>{line || '\u00a0'}</div>)}</div></div>
    <div className="preview-foot"><button className="button yellow" disabled={!!working} onClick={download}><Download size={16}/>Download {original ? 'original' : 'revised'} text</button>
    {review.data && decisions.some(d => d.status === 'accepted') && <>
      <button className="button" disabled={!!working} onClick={scoreDraft}>Score saved draft</button>
      <button className="text-button" disabled={!!working} onClick={() => {
        const current = review.data!
        void action('Opening saved draft…', async signal => {
          const ticket = await applyDraft(current, signal)
          const scan = await loadScan(ticket, signal)
          if (scan.state !== 'ready') throw new Error(scan.message || 'The saved draft needs more resume text.')
          useDraft(reviewedResume(scan))
        })
      }}>Use saved draft in Studio</button></>}</div>
    </aside></div></main>
}

