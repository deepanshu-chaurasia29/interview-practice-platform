import { api, progress, type Ticket } from './resumeApi'
import type { Edit } from './resume'

export type Target = { role: string; description: string }
export type Finding = { block_id: string; quote: string; issue: string; tones: string[]; fix: string; heat: number; location: string; section: string }
export type Suggestion = { block_id: string; before: string; after: string; reason: string; location: string; section: string }
export type Criterion = { rating: number | null; reason: string; points: number | null; weight: number; basis_ids: string[] }
export type Score = { score: number; earned: number; possible: number; version: string; criteria: Record<string, Criterion>;
  citations?: Record<string, string>; job_supplied: boolean }
export type Review<T> = { id: string; resume_id: string; revision: number; decisions: Record<string, Edit>; preview: string; result: T }
export type Improvement = Score & { edits: Suggestion[]; questions_for_candidate: string[] }
export const noTarget: Target = { role: '', description: '' }

export async function waitForJob(ticket: Ticket, signal: AbortSignal) {
  while (true) {
    const job = await progress(ticket, signal)
    if (job.state === 'succeeded') return
    if (job.state === 'failed') throw new Error('Processing stopped (' + (job.error || 'unknown error') + '). You can retry.')
    await new Promise(resolve => setTimeout(resolve, 450))
  }
}

export async function requestReview<T>(resume: string, kind: 'roast' | 'improve', target: Target,
                                       signal: AbortSignal, mode = 'review'): Promise<Review<T>> {
  const ticket = await api<Ticket>('/resumes/' + resume + '/reviews', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() },
    body: JSON.stringify({ kind, mode, target_role: target.role, job_description: target.description }), signal,
  })
  await waitForJob(ticket, signal)
  return api<Review<T>>('/reviews/' + ticket.resource_id, { signal })
}

export async function saveDecision(review: Review<Improvement>, item: Suggestion, edit: Edit | undefined, signal: AbortSignal) {
  await api('/reviews/' + review.id + '/decisions', { method: 'PATCH', signal,
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ expected_revision: review.revision,
      block_id: item.block_id, before: item.before, status: edit?.status || 'undo', text: edit?.text || '' }) })
  return api<Review<Improvement>>('/reviews/' + review.id, { signal })
}

export async function applyDraft(review: Review<Improvement>, signal: AbortSignal) {
  const ticket = await api<Ticket>('/reviews/' + review.id + '/apply', { method: 'POST', signal,
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': crypto.randomUUID() },
    body: JSON.stringify({ expected_revision: review.revision }) })
  await waitForJob(ticket, signal)
  return ticket
}

export async function exportText(id: string, signal: AbortSignal) {
  const response = await fetch('/api/v1/resumes/' + id + '/export?format=txt', { signal, cache: 'no-store' })
  if (!response.ok || !response.headers.get('content-type')?.includes('text/plain')) throw new Error('Download failed. Reopen the review and try again.')
  return response.text()
}
