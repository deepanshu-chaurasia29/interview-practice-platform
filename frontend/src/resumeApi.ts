export type Processing = { mode: 'local' | 'sarvam'; ocr: boolean }
export type Ticket = { resource_id: string; job_id: string }
type Block = { id: string; text: string; location: string; continuation: boolean }
type Fact = { id: string; block_id: string; kind: string; exact_quote: string }
export type Scan = { id: string; name: string; size: number; mode: Processing['mode']; state: string;
  blocks?: Block[]; profile?: Fact[]; message?: string; error?: string }

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch('/api/v1' + path, { cache: 'no-store', ...options })
  if (!response.headers.get('content-type')?.includes('application/json'))
    throw new Error('Start the Prepbit backend and worker, then reconnect to the studio.')
  const data = await response.json()
  if (!response.ok) throw new Error(data.message || 'The resume service is unavailable. Please try again.')
  return data
}

let connecting: Promise<Processing> | undefined
export function connect() {
  connecting ??= api<Processing>('/workspaces', { method: 'POST' }).finally(() => { connecting = undefined })
  return connecting
}

export async function submit(source: File | { text: string; filename: string }, mode: Processing['mode'],
                             key: string, parent?: string): Promise<Ticket> {
  const headers: Record<string, string> = { 'Idempotency-Key': key, 'X-Scan-Mode': mode }
  let body: FormData | string
  if (source instanceof File) {
    if (source.size > 5 * 1024 * 1024) throw new Error('Choose a resume up to 5 MB, or paste its text.')
    body = new FormData()
    body.append('file', source)
  } else {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(source)
  }
  const path = parent ? '/resumes/' + parent + '/corrections' : '/resumes'
  return api<Ticket>(path, { method: 'POST', headers, body })
}

export async function progress(ticket: Ticket, signal: AbortSignal) {
  return api<{ state: string; stage: string; error?: string }>('/jobs/' + ticket.job_id, { signal })
}
export function result(ticket: Ticket, signal: AbortSignal) {
  return api<Scan>('/resumes/' + ticket.resource_id, { signal })
}

export function scanText(scan: Scan) {
  return (scan.blocks || []).map((b, i) => (i && !b.continuation ? '\n' : '') + b.text).join('')
}

export function reviewedResume(scan: Scan) {
  const blocks = new Map(scan.blocks?.map(b => [b.id, b]))
  return { id: scan.id, name: scan.name, size: scan.size, text: scanText(scan), mode: scan.mode,
    evidence: (scan.profile || []).map(f => ({ id: f.id, quote: f.exact_quote, location: blocks.get(f.block_id)!.location })) }
}
