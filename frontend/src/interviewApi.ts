import { api, type Ticket } from './resumeApi'
import { waitForJob } from './reviewApi'
import type { Run } from './Interview'
import type { Delivery, Report } from './resume'

export type Voice = { id: string; label: string; locale: string }
export type Catalog = { default: string; voices: Voice[] }
type Turn = { id: string; ordinal: number; intent: string; question: string; quote: string; location: string; answer: string | null;
  latest_take: string | null; delivery: Delivery | null }
export type Session = { id: string; resume_id: string; state: string; started: number; finished: number | null; voice_alias: string;
  turns: Turn[]; count: number; max_take_seconds: number; target_role: string; mode: 'local' | 'sarvam'; error?: string }

export function catalog(signal: AbortSignal) {
  return api<Catalog>('/voices', { signal })
}
export function getSession(id: string, signal: AbortSignal) {
  return api<Session>('/interviews/' + id, { signal })
}
export function createSession(resume: string, voice: string, role: string, key: string, signal: AbortSignal) {
  return api<Ticket>('/interviews', { method: 'POST', signal, headers: {
    'Content-Type': 'application/json', 'Idempotency-Key': key,
  }, body: JSON.stringify({ resume_version_id: resume, voice_alias: voice, target_role: role }) })
}
export async function restore(run: Run, signal: AbortSignal) {
  if (run.planJob) await waitForJob({ job_id: run.planJob, resource_id: run.sessionId! }, signal)
  return api<Session>('/interviews/' + run.sessionId + '/start', { method: 'POST', signal })
}
export function fromServer(session: Session, old: Run): Run {
  const answers = session.turns.filter(t => t.answer !== null).map(t => ({ question: t.question, quote: t.quote, text: t.answer! }))
  const prompts = session.turns.map(t => ({ question: t.question, quote: t.quote, id: t.id, location: t.location }))
  const sameTurn = old.prompts[old.answers.length]?.id === prompts[answers.length]?.id
  return { sessionId: session.id, role: session.target_role, started: session.started * 1000, voiceAlias: session.voice_alias,
    prompts, answers, draft: sameTurn ? old.draft : '', maxTakeSeconds: session.max_take_seconds,
    take: (sameTurn && old.take) || (session.turns[answers.length]?.latest_take !== old.dismissedTake
      ? session.turns[answers.length]?.latest_take || undefined : undefined),
    typedPrefix: sameTurn ? old.typedPrefix : undefined,
    takeReady: sameTurn && old.takeReady, dismissedTake: sameTurn ? old.dismissedTake : undefined }
}
export function reportFor(session: Session): Report {
  return { sessionId: session.id, date: new Date(session.finished! * 1000).toISOString(), role: session.target_role, total: session.count,
    answers: session.turns.filter(t => t.answer !== null).map(t => ({ question: t.question, quote: t.quote, text: t.answer!, delivery: t.delivery })) }
}
export async function submitTurn(run: Run, end: boolean, key: string, signal: AbortSignal) {
  const id = run.prompts[run.answers.length].id!
  const path = end ? '/interviews/' + run.sessionId + '/finish' : '/questions/' + id + '/answer'
  return api<Session>(path, { method: end ? 'POST' : 'PUT', signal,
    headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key },
    body: JSON.stringify({ confirmed_text: run.draft.trim(), take_id: run.takeReady ? run.take : undefined,
      ...(end ? { question_id: id } : { mode: run.takeReady ? 'spoken' : 'typed' }) }) })
}
