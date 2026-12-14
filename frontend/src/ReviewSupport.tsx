import { useEffect, useState } from 'react'
import { Back } from './ui'
import { noTarget, requestReview, type Review, type Score, type Target } from './reviewApi'
import type { Resume } from './resume'

export function useReview<T>(resume: Resume, kind: 'roast' | 'improve', target: Target = noTarget) {
  const [data, setData] = useState<Review<T>>()
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const { role, description } = target
  useEffect(() => {
    if (!resume.mode) return
    const controller = new AbortController()
    setData(undefined); setError('')
    requestReview<T>(resume.id, kind, { role, description }, controller.signal)
      .then(value => { if (!controller.signal.aborted) setData(value) })
      .catch(err => { if (!controller.signal.aborted) setError(err.message || 'Unable to load the review.') })
    return () => controller.abort()
  }, [resume.id, resume.mode, kind, role, description, attempt])
  return { data, setData, error, retry: () => setAttempt(v => v + 1) }
}

export function Waiting({ back, error, retry }: { back: () => void; error: string; retry: () => void }) {
  return <main className="shell inner-page" id="main-content"><Back onClick={back}/>
    <h1>{error ? 'Review unavailable' : 'Reviewing your resume…'}</h1>
    <p role="status">{error || 'Checking the source passages from your resume scan.'}</p>
    {error && <button className="button" onClick={retry}>Retry review</button>}</main>
}

const labels: Record<string,string> = { parseability: 'Readable text', sections: 'Sections', evidence: 'Evidence of work', clarity: 'Clarity', job_alignment: 'Job alignment' }
export function Scorecard({ score, title }: { score: Score; title: string }) {
  return <section className="surface scorecard"><div className="row spread wrap"><h2>{title}</h2><strong>{score.score}/100</strong></div>
    <p>{score.earned} of {score.possible} applicable points · {score.job_supplied ? 'With job description' : 'Without job description'}</p>
    <details><summary>See the scoring rubric</summary><dl>{Object.entries(score.criteria).map(([key, c]) => <div key={key}>
      <dt>{labels[key]} <b>{c.points === null ? 'Unassessed' : c.points + ' / ' + c.weight}</b></dt>
      <dd>{c.reason}{c.basis_ids.length > 0 && <details><summary>Supporting evidence ({c.basis_ids.length})</summary>
        <ul>{c.basis_ids.map(id => <li key={id}>{score.citations?.[id] || id}</li>)}</ul></details>}</dd>
    </div>)}</dl><small>{score.version} · Resume coaching estimate</small></details></section>
}
