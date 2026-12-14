import { useEffect, useState } from 'react'
import { Trash2 } from 'lucide-react'
import { api, connect } from './resumeApi'

export type Entry = { kind: 'resume' | 'interview' | 'roast' | 'improve'; id: string; resume_id: string;
  name: string; time: number; finished?: number; job_id?: string; role?: string; description?: string }

export function SavedHistory({ open, removed }: {
  open: (entry: Entry) => Promise<void>; removed: (resumeIds: string[], interviewIds: string[]) => void
}) {
  const [entries, setEntries] = useState<Entry[]>()
  const [error, setError] = useState('')
  const [selected, setSelected] = useState<Entry>()
  const [busy, setBusy] = useState(false)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const ctrl = new AbortController()
    setError('')
    connect().then(()=>api<Entry[]>('/history',{signal:ctrl.signal})).then(list=>{
      if (!ctrl.signal.aborted) setEntries(list)
    }).catch(e=>{ if (!ctrl.signal.aborted) setError(e.message) })
    return ()=>ctrl.abort()
  },[attempt])
  async function remove(entry: Entry) {
    setBusy(true); setError('')
    try {
      const path = entry.kind === 'resume' ? '/resumes/' : '/interviews/'
      const result = await api<{resume_ids?:string[]}>(path+entry.id,{method:'DELETE'})
      const resumeIds = result.resume_ids ?? []
      const interviewIds = entry.kind === 'interview' ? [entry.id] : (entries ?? [])
        .filter(item => item.kind === 'interview' && resumeIds.includes(item.resume_id)).map(item => item.id)
      removed(resumeIds, interviewIds)
      setSelected(undefined); setAttempt(n=>n+1)
    } catch(e) { setError(e instanceof Error ? e.message : 'Could not delete this item.') }
    finally { setBusy(false) }
  }
  const labels = { resume:'Resume', roast:'Resume roast', improve:'Resume workshop', interview:'Interview' }
  return <section className="server-history">
    {error && <p className="inline-notice" role="alert">{error} <button className="text-button" onClick={()=>setAttempt(n=>n+1)}>Reload</button></p>}
    {!entries && !error && <p role="status">Loading saved practice…</p>}
    {entries?.length === 0 && <p>No saved practice in this workspace yet.</p>}
    {entries?.map(entry=><div className="saved-entry" key={entry.id}>
      <button className="text-button" disabled={busy} onClick={async()=>{
        setBusy(true)
        try { await open(entry) } catch(e) { setError(e instanceof Error ? e.message : 'Could not reopen this item.') }
        finally { setBusy(false) }
      }}><strong>{entry.kind==='interview' ? entry.finished ? 'Interview feedback' : 'Resume interview' : labels[entry.kind]}</strong>
      <small>{entry.name}{entry.role && ' · '+entry.role} · {new Date(entry.time*1000).toLocaleDateString()}</small></button>
      {(entry.kind==='resume' || entry.kind==='interview') && <button className="icon-button" disabled={busy}
        aria-label={'Delete '+labels[entry.kind]+' '+entry.name} onClick={()=>setSelected(entry)}><Trash2 size={16}/></button>}
      {selected?.id===entry.id && <div className="inline-notice"><p>{entry.kind==='resume'
        ? 'Delete this resume, all its versions, reviews, interviews and recordings from this workspace?'
        : 'Delete this interview, its recordings and its feedback?'}</p><div className="row">
        <button className="button small" disabled={busy} onClick={()=>setSelected(undefined)}>Keep</button>
        <button className="button small dark" disabled={busy} onClick={()=>remove(entry)}>Confirm deletion</button></div></div>}
    </div>)}
  </section>
}
