import { useEffect, useState } from 'react'
import { ArrowUpRight, History, LayoutGrid, Trash2 } from 'lucide-react'
import { Brand, Modal } from './ui'
import { PixelArt } from './PixelArt'
import { Studio, paths } from './Studio'
import { Improve, Roast } from './Reviews'
import { Feedback, InterviewSession, type Run } from './Interview'
import { FinalFeedback } from './FinalFeedback'
import { SavedHistory, type Entry } from './SavedHistory'
import { api, reviewedResume, type Scan } from './resumeApi'
import type { HistoryItem, Practice, Report, Resume, Workspace } from './resume'

type Page = 'studio' | 'roast' | 'improve' | 'setup' | 'room' | 'feedback'
type Active = { ws: Workspace | null; run: Run | null }
const sessionKey = 'prepbit.session.v1'
const historyKey = 'prepbit.history.v1'
function loadActive(): Active {
  try {
    const saved = JSON.parse(sessionStorage.getItem(sessionKey) || 'null')
    if (saved?.ws?.resume && typeof saved.ws.resume.text === 'string') return saved
  } catch { /* A fresh workspace is available when storage is restricted. */ }
  return { ws: null, run: null }
}
function loadHistory(): HistoryItem[] {
  try {
    const rows = JSON.parse(localStorage.getItem(historyKey) || '[]')
    return Array.isArray(rows) ? rows.filter(r => r?.workspace?.resume?.text && paths.some(p => p.id === r.practice)).slice(0, 8) : []
  } catch { return [] }
}
function currentPage(): Page {
  const hash = location.hash.slice(1).split('/')[0]
  return ['roast', 'improve', 'setup', 'room', 'feedback'].includes(hash) ? hash as Page : 'studio'
}
function initialWorkspace(resume: Resume): Workspace { return { resume, edits: {}, spice: 1 } }
function title(practice: Practice) { return paths.find(p => p.id === practice)!.name }
export function App() {
  const [active, setActive] = useState(loadActive)
  const [page, setPage] = useState<Page>(currentPage)
  const [reportId, setReportId] = useState(() => location.hash.match(/^#feedback\/([a-f0-9]{32})$/)?.[1])
  const [history, setHistory] = useState(loadHistory)
  const [showHistory, setShowHistory] = useState(false)
  const [clear, setClear] = useState(false)
  const [storageIssue, setStorageIssue] = useState(false)
  const { ws, run } = active
  const view = page === 'feedback' && reportId ? 'feedback' : !ws || (page === 'feedback' && !ws.report) || (page === 'room' && !run) ? 'studio' : page
  useEffect(() => {
    const changed = () => { setReportId(location.hash.match(/^#feedback\/([a-f0-9]{32})$/)?.[1]); setPage(currentPage()); setShowHistory(false) }
    window.addEventListener('hashchange', changed)
    return () => window.removeEventListener('hashchange', changed)
  }, [])
  useEffect(() => {
    try { sessionStorage.setItem(sessionKey, JSON.stringify(active)) }
    catch { setStorageIssue(true) }
  }, [active])
  useEffect(() => {
    try { localStorage.setItem(historyKey, JSON.stringify(history)) }
    catch { setStorageIssue(true) }
  }, [history])
  useEffect(() => {
    window.scrollTo(0, 0)
    const pageTitle = { studio: 'Practice studio', roast: 'Resume roast', improve: 'Resume workshop', setup: 'Interview setup', room: 'Practice interview', feedback: 'Interview feedback' }
    document.title = pageTitle[view] + ' · Prepbit'
  }, [view])
  function go(to: Page, id?: string) {
    const hash = id ? to + '/' + id : to
    if (location.hash.slice(1) !== hash) location.hash = hash
    setReportId(id)
    setPage(to)
    setShowHistory(false)
  }
  const back = () => go('studio')
  function remember(practice: Practice, workspace: Workspace) {
    if (workspace.resume.mode) return
    const id = workspace.resume.id + '/' + practice + (practice === 'interview' ? '/' + workspace.report?.date : '')
    setHistory(list => [{ id, practice, workspace, time: new Date().toISOString() }, ...list.filter(item => item.id !== id)].slice(0, 8))
  }
  function start(practice: Practice, resume?: Resume) {
    const selected = resume ? initialWorkspace(resume) : ws
    if (!selected) return
    setActive({ ws: selected, run: null })
    if (practice !== 'interview') remember(practice, selected)
    go(practice === 'interview' ? 'setup' : practice)
  }
  function update(next: Workspace) {
    setActive({ ...active, ws: next })
    if (view === 'roast' || view === 'improve') remember(view, next)
  }
  function finish(report: Report) {
    if (!ws) return
    if (report.sessionId) { setActive({ws,run:null}); go('feedback',report.sessionId); return }
    const next = { ...ws, report }
    setActive({ ws: next, run: null }); remember('interview', next); go('feedback')
  }
  function openHistory(item: HistoryItem) {
    setActive({ ws: item.workspace, run: null })
    go(item.practice === 'interview' ? 'feedback' : item.practice)
  }
  async function workspaceFor(id: string) {
    const scan = await api<Scan>('/resumes/'+id)
    if (!scan.blocks?.length) throw new Error('This resume has no available text yet.')
    return initialWorkspace(reviewedResume(scan))
  }
  async function openSaved(entry: Entry) {
    if (entry.kind === 'interview' && entry.finished) { go('feedback',entry.id); return }
    const workspace = await workspaceFor(entry.resume_id)
    if (entry.kind === 'interview') {
      setActive({ws:workspace, run:{ sessionId:entry.id,planJob:entry.job_id,role:entry.role || '',started:0,
        answers:[],draft:'',prompts:[] }}); go('room'); return
    }
    if (entry.kind === 'improve') workspace.reviewTarget = {role:entry.role || '',description:entry.description || ''}
    setActive({ws:workspace,run:null}); go(entry.kind === 'resume' ? 'studio' : entry.kind)
  }
  return <><a className="skip-link" href="#main-content" onClick={e => { e.preventDefault(); const main = document.querySelector('main'); main?.setAttribute('tabindex','-1'); main?.focus() }}>Skip to content</a>
    <header className="site-header"><div className={'header-inner' + (view === 'room' ? ' room-width' : view === 'setup' ? ' setup-width' : '')}>
      {view === 'room' ? <Brand/> : <button className="brand-button" aria-label="Prepbit home" onClick={back}><Brand/></button>}
      {view !== 'room' && <nav aria-label="Main navigation"><button className={'nav-button ' + (view === 'studio' && !showHistory ? 'active' : '')} aria-current={view === 'studio' ? 'page' : undefined} onClick={back}><LayoutGrid size={16}/>Practice studio</button>
      <button className={'nav-button ' + (showHistory ? 'active' : '')} onClick={() => { setClear(false); setShowHistory(true) }}><History size={17}/>History</button></nav>}
    </div></header>
    {storageIssue && <div className="shell inline-notice" role="status">Browser storage is unavailable or full. You can keep practicing and download your work before closing the tab.</div>}
    {view === 'studio' && <Studio resume={ws?.resume} onResume={r => setActive({ ws: r ? initialWorkspace(r) : null, run: null })} start={start}/>}
    {view === 'roast' && ws && <Roast ws={ws} update={update} back={back} improve={() => start('improve')}/>}
    {view === 'improve' && ws && <Improve key={ws.resume.id} ws={ws} update={update} back={back}
      useDraft={resume => { setActive({ ws: initialWorkspace(resume), run: null }); back() }}/>}
    {(view === 'setup' || view === 'room') && ws && <InterviewSession ws={ws} run={view === 'room' ? run : null} back={back}
      begin={r => { setActive({ ws, run: r }); go('room') }} setRun={r => setActive({ ws, run: r })} finish={finish}/>}
    {view === 'feedback' && (reportId ? <FinalFeedback key={reportId} id={reportId} back={back} practice={async rid=>{
      setActive({ws:await workspaceFor(rid),run:null}); go('setup')
    }}/> : ws?.report && <Feedback report={ws.report} back={back} retry={() => start('interview')}/>)}
    {showHistory && <Modal title="Practice history" close={() => setShowHistory(false)}>
      <SavedHistory open={openSaved} removed={(deleted, interviewIds)=>{
        if (deleted.length) setHistory(list=>list.filter(h=>!deleted.includes(h.workspace.resume.id)))
        if ((ws && deleted.includes(ws.resume.id)) || (run?.sessionId && interviewIds.includes(run.sessionId)) || (reportId && interviewIds.includes(reportId))) {
          setActive({ws:ws && !deleted.includes(ws.resume.id) ? ws : null,run:null}); back()
        }
      }}/>
      {history.length > 0 && <h3>Previously saved in this browser</h3>}
      {history.length ? <><div className="history-list">{history.map(item => <button key={item.id} onClick={() => openHistory(item)}>
        <PixelArt type={item.practice}/><div><strong>{title(item.practice)}</strong><small>{item.workspace.resume.name}</small><small>{new Date(item.time).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}</small></div><ArrowUpRight size={18}/></button>)}</div>
        {clear ? <div className="inline-notice"><p>Remove these older entries from browser storage?</p><div className="row"><button className="button small" onClick={() => setClear(false)}>Keep entries</button><button className="button small dark" onClick={() => { setHistory([]); setClear(false) }}>Clear browser entries</button></div></div> :
        <button className="text-button" onClick={() => setClear(true)}><Trash2 size={15}/>Clear browser entries</button>}</> :
      null}
    </Modal>}
  </>
}

