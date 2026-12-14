import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, Check, FileText, FlaskConical, LoaderCircle, LockKeyhole, Upload, X } from 'lucide-react'
import { PixelArt } from './PixelArt'
import { Modal } from './ui'
import { sampleResume, type Practice, type Resume } from './resume'
import { connect, progress, result, reviewedResume, scanText, submit, type Processing, type Ticket } from './resumeApi'

type ActiveScan = Ticket & { practice: Practice | null }
const scanKey = 'prepbit.scan.v1'
function restoreScan(): ActiveScan | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(scanKey) || 'null')
    return saved && typeof saved.job_id === 'string' && typeof saved.resource_id === 'string' ? saved : null
  } catch { return null }
}

export const paths: { id: Practice; name: string; description: string }[] = [
  { id: 'roast', name: 'Roast my resume', description: 'Get an honest critique, with a fix for every weak spot.' },
  { id: 'improve', name: 'Improve my resume', description: 'Sharpen your bullets and review each suggested edit.' },
  { id: 'interview', name: 'AI voice interview', description: 'Practice out loud with questions drawn from your resume.' },
]

type Props = { resume?: Resume; onResume: (r: Resume | null) => void; start: (p: Practice, r?: Resume) => void }
export function Studio({ resume, onResume, start }: Props) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [pending, setPending] = useState<Practice | null>(null)
  const [paste, setPaste] = useState(false)
  const [draft, setDraft] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [processing, setProcessing] = useState<Processing | null>(null)
  const [connectionError, setConnectionError] = useState('')
  const [ticket, setTicket] = useState<ActiveScan | null>(restoreScan)
  const [failedScan, setFailedScan] = useState<ActiveScan | null>(null)
  const [parent, setParent] = useState<string>()
  const [stage, setStage] = useState('')
  const [retry, setRetry] = useState(0)
  const sequence = useRef(0)
  const request = useRef<{ source: File | string; filename?: string; parent?: string; key: string } | null>(null)

  function remember(value: ActiveScan | null) {
    setTicket(value)
    try {
      if (value) sessionStorage.setItem(scanKey, JSON.stringify(value))
      else sessionStorage.removeItem(scanKey)
    } catch { /* The current tab can still finish the scan. */ }
  }
  const close = () => {
    sequence.current++
    remember(null); setFailedScan(null); setBusy(false); setPending(null); setPaste(false); setError('')
    setDraft(''); setName(''); setParent(undefined); setStage(''); request.current = null
  }
  useEffect(() => {
    let mounted = true
    connect().then(cfg => {
      if (mounted) { setProcessing(cfg); setConnectionError('') }
    }).catch(() => { if (mounted) setConnectionError('Start the Prepbit backend and worker to scan a resume.') })
    return () => { mounted = false }
  }, [retry])

  useEffect(() => {
    if (!ticket || !processing) return
    const controller = new AbortController()
    const { signal } = controller
    let timer: ReturnType<typeof setTimeout>
    setBusy(true); setError('')
    async function poll(active: ActiveScan) {
      try {
        const job = await progress(active, signal)
        if (signal.aborted) return
        setStage(job.stage)
        if (job.state === 'queued' || job.state === 'running') {
          timer = setTimeout(() => void poll(active), 700)
          return
        }
        if (job.state === 'failed') {
          if (processing?.mode === 'sarvam') {
            remember(null); setBusy(false); setFailedScan(active)
            const invalid = ['invalid_chat_result', 'unverified_resume_evidence'].includes(job.error || '')
            setError(invalid ? 'Sarvam returned a result that could not be verified against your resume.'
              : 'The AI scan could not finish (' + (job.error || 'processing error') + ').')
            return
          }
          setParent(active.resource_id); remember(null); setPaste(true); setBusy(false)
          setPending(active.practice)
          setError('The scan failed (' + (job.error || 'processing error') + '). Paste your resume to try again.')
          return
        }
        const scan = await result(active, signal)
        if (signal.aborted) return
        if (scan.state === 'needs_text') {
          setParent(scan.id); setDraft(scanText(scan)); setName(scan.name); setPaste(true)
          setError(scan.message || 'Paste your complete resume to continue.')
          setPending(active.practice); setBusy(false); remember(null)
          return
        }
        if (scan.state !== 'ready') throw new Error('The scan result is unavailable.')
        const r = reviewedResume(scan)
        onResume(r)
        close()
        if (active.practice) start(active.practice, r)
      } catch (err) {
        if (signal.aborted) return
        setError(err instanceof Error ? err.message : 'Connection lost. Reconnect to your scan.')
        setBusy(false)
      }
    }
    void poll(ticket)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [ticket, processing, retry])

  async function send(source: File | string, filename?: string, parentId?: string, practice = pending) {
    if (!processing || busy || ticket) return
    const token = ++sequence.current
    if (request.current?.source !== source || request.current.parent !== parentId || request.current.filename !== filename)
      request.current = { source, filename, parent: parentId, key: crypto.randomUUID() }
    setBusy(true); setError(''); setStage('Submitting your resume…')
    try {
      const payload = typeof source === 'string' ? { text: source, filename: filename || 'Pasted resume.txt' } : source
      const accepted = await submit(payload, processing.mode, request.current.key, parentId)
      if (token === sequence.current) {
        remember({ ...accepted, practice }); setPaste(false); setPending(null)
      }
    } catch (err) {
      if (token !== sequence.current) return
      setError(err instanceof Error ? err.message : 'The resume could not be submitted.')
      if (source instanceof File) setName(source.name)
      setPaste(true); setBusy(false)
    }
  }
  function retryScan() {
    const previous = request.current
    if (!previous || !failedScan || processing?.mode !== 'sarvam' || busy || ticket) return
    // The old idempotency key identifies a completed, failed job.
    request.current = null
    setFailedScan(null)
    void send(previous.source, previous.filename, previous.parent, failedScan.practice)
  }
  const read = (file?: File) => { if (file) void send(file) }
  const sample = () => { const r = sampleResume(); void send(r.text, r.name) }
  function choose(path: Practice) {
    if (resume) start(path)
    else { setPending(path); setError('') }
  }
  const disclosure = processing?.mode === 'local'
    ? 'Local mode reads and stores your resume on this computer. Scanned pages may need pasted text.'
    : processing ? 'Sarvam Chat receives resume text with detected emails, phone numbers and links masked.'
      + (processing.ocr ? ' Sarvam OCR also receives pages that need text recognition, including any visible contact details.' : '')
      : 'Connecting to the resume service…'
  return <main id="main-content" className="studio shell">
    <section className="hero">
      <div className="eyebrow"><span className="mini-checker" />Interview prep studio</div>
      <h1>Get interview<br/><span className="marker">ready.</span></h1>
      <p>Upload your resume for an honest roast, sharper writing, and a voice interview based on your experience.</p>
    </section>
    <section className="upload-panel surface" aria-labelledby="upload-heading">
      <div className="section-heading"><h2 id="upload-heading">Your resume</h2>
      <button className="text-button" disabled={busy || !!ticket || !processing} onClick={sample}><FlaskConical size={16}/>Try a sample resume</button></div>
      <p className="scan-notice"><LockKeyhole size={14}/>{connectionError || disclosure}
        {connectionError && <button className="text-button" onClick={() => setRetry(v => v + 1)}>Reconnect</button>}</p>
      <div className={'dropzone ' + (dragging ? 'over' : '') + (resume ? ' has-file' : '')}
        onDragOver={e => { e.preventDefault(); setDragging(true) }} onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false) }}
        onDrop={e => { e.preventDefault(); setDragging(false); void read(e.dataTransfer.files[0]) }}>
        <span className="upload-icon">{busy ? <LoaderCircle className="spin"/> : resume ? <FileText/> : <Upload/>}</span>
        <div className="drop-text" aria-live="polite"><strong>{busy ? stage || 'Reading your resume…' : resume ? resume.name : 'Drag & drop your resume here'}</strong>
        <span className="meta">{resume ? <><Check size={13}/>Ready to practice · {Math.max(1, Math.round(resume.size / 1024))} KB</> : 'PDF, DOCX or TXT · up to 5 MB'}</span></div>
        <div className="file-controls"><button className="button yellow" disabled={busy || !!ticket || !processing} onClick={() => input.current?.click()}>{resume ? 'Replace file' : 'Browse files'}<Upload size={16}/></button>
        {resume && !busy && !ticket && <button className="icon-button" aria-label="Remove resume" onClick={() => onResume(null)}><X size={16}/></button>}</div>
      </div>
      {ticket && error && <div className="inline-notice" role="alert">{error} <button className="text-button" onClick={() => setRetry(v => v + 1)}>Reconnect to scan</button> <button className="text-button" onClick={close}>Dismiss</button></div>}
      {!ticket && !busy && <button className="text-button scan-paste" disabled={!processing} onClick={() => { setPaste(true); setError('') }}>Paste resume text</button>}
      {resume?.evidence && !busy && !ticket && <details className="scan-summary"><summary>{resume.mode === 'local' ? 'Local evidence scan' : 'AI evidence scan'} · {resume.evidence.length} cited passages</summary>
        <ul>{resume.evidence.map(f => <li key={f.id}><small>{f.location}</small> {f.quote}</li>)}</ul></details>}
    </section>
    <input type="file" accept=".pdf,.docx,.txt" ref={input} hidden aria-label="Choose a resume file" onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; void read(file) }}/>
    <section className="practice-section" aria-labelledby="practice-heading">
      <div className="section-heading"><h2 id="practice-heading">Choose your practice</h2></div>
      <div className="practice-grid">{paths.map(path => <button className={'practice-card ' + path.id} key={path.id} disabled={busy || !!ticket || (!resume && !processing)} onClick={() => choose(path.id)}>
        <span className="card-top"><PixelArt type={path.id}/><span className="open-arrow"><ArrowUpRight size={18}/></span></span>
        <strong>{path.name}</strong><span className="card-desc">{path.description}</span>
      </button>)}</div>
    </section>
    <footer className="studio-footer"><LockKeyhole size={14}/>Your practice history is saved in this browser.</footer>
    {failedScan && <Modal title="AI scan failed" close={close}>
      <p className="error" role="alert">{error}</p>
      <p>{request.current ? 'Retrying sends the same resume to Sarvam for a new scan.'
        : 'Choose your original file again to start a new scan.'}</p>
      <div className="modal-actions">
        {request.current && <button className="button yellow" onClick={retryScan}>Retry AI scan</button>}
        <button className="button" onClick={close}>Back to upload</button>
      </div>
    </Modal>}
    {(pending || paste) && <Modal title={paste ? 'Paste your resume text' : 'Add your resume'} close={close}>
      <p className="muted">{disclosure}</p>
      {error && <p className="error" role="alert">{error}</p>}
      <p>{paste ? 'Include the sections you want to use for practice.' : 'Choose a resume to continue to ' + paths.find(p => p.id === pending)!.name.toLowerCase() + '.'}</p>
      {paste ? <><label className="field">Resume text<textarea autoFocus rows={8} value={draft} onChange={e => setDraft(e.target.value)} placeholder="Paste your experience, projects and skills…"/></label>
      <button className="button yellow" disabled={busy || !processing || draft.trim().length < 25} onClick={() => void send(draft, name, parent)}>Use this text</button></> :
      <><div className="modal-actions"><button className="button yellow" disabled={busy || !!ticket || !processing} onClick={() => input.current?.click()}><Upload size={16}/>{busy ? 'Reading…' : 'Browse files'}</button>
      <button className="button" disabled={busy || !!ticket || !processing} onClick={sample}>Use sample resume</button></div>
      <button className="text-button" disabled={busy} onClick={() => setPaste(true)}>Paste resume text</button></>}
    </Modal>}
  </main>
}

