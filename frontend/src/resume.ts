export type Resume = { id: string; name: string; text: string; size: number; mode?: 'local' | 'sarvam';
  evidence?: { id: string; quote: string; location: string }[] }
export type Practice = 'roast' | 'improve' | 'interview'
export type Delivery = { timing: 'candidates' | 'unmeasured'; reason: string | null;
  events: { kind: 'filler' | 'gap' | 'phrase'; start: number; end: number; text: string }[] }
export type Answer = { question: string; quote: string; text: string; delivery?: Delivery | null }
export type Report = { sessionId?: string; date: string; role: string; answers: Answer[]; total: number }
export type Edit = { status: 'accepted' | 'skipped'; text: string }
export type Workspace = { resume: Resume; edits: Record<number, Edit>; spice: number; report?: Report;
  reviewTarget?: { role: string; description: string } }
export type HistoryItem = { id: string; practice: Practice; workspace: Workspace; time: string }

const sample = `Alex Rivera
Product Designer
alex@example.com

Profile
Product designer with experience in research and interaction design. Passionate about making complex tools easier to use.

Experience
Product Designer · Northline Studio
Responsible for designing an onboarding flow for a team scheduling app.
Worked with engineers and a product manager in order to ship weekly improvements.
Conducted 12 usability interviews and reduced onboarding drop-off by 18%.

Projects
Wayfinder · Mobile navigation concept
Helped to create a clickable Figma prototype for commuters finding accessible routes.
Tested two navigation patterns with 8 commuters and documented their feedback.

Skills
Figma, user research, prototyping, accessibility, design systems

Education
BA in Interaction Design, 2022`

export function createResume(name: string, text: string, size: number): Resume {
  const clean = text.replace(/\r\n?/g, '\n').replace(/\u0000/g, '').trim()
  if (clean.length < 25 || !/\p{L}/u.test(clean)) throw new Error('Add at least 25 characters of readable resume text.')
  if (clean.length > 180000) throw new Error('This file contains too much text. Paste the sections you want to practise below.')
  return { id: crypto.randomUUID(), name, text: clean, size }
}
export const sampleResume = () => createResume('Alex-Rivera-sample.txt', sample, new Blob([sample]).size)

const headings = /^(?:(?:professional|career|profile) summary|summary|profile|objective|(?:work |professional |relevant )?experience|employment(?: history)?|education|(?:technical |core )?skills|(?:selected |personal |academic )?projects|achievements|certifications|publications|activities)\s*:?$/i
export function linesOf(resume: Resume) {
  let section = 'Profile'
  return resume.text.split('\n').map((raw, index) => {
    const line = raw.trim()
    if (headings.test(line)) section = line.replace(/:$/, '').toLowerCase().replace(/^./, c => c.toUpperCase())
    return { line, index, section, heading: headings.test(line) }
  })
}
const edits: [RegExp, string][] = [
  [/\b(?:was |were )?responsible for designing\b/gi, 'designed'],
  [/\b(?:was |were )?responsible for developing\b/gi, 'developed'],
  [/\b(?:was |were )?responsible for managing\b/gi, 'managed'],
  [/\b(?:was |were )?responsible for building\b/gi, 'built'],
  [/\b(?:was |were )?responsible for creating\b/gi, 'created'],
  [/\b(?:was |were )?responsible for leading\b/gi, 'led'],
  [/\b(?:was |were )?responsible for testing\b/gi, 'tested'],
  [/\b(?:was |were )?responsible for maintaining\b/gi, 'maintained'],
  [/\b(?:worked|collaborated) together with\b/gi, 'collaborated with'],
  [/\bhelped to\b/gi, 'helped'], [/\bin order to\b/gi, 'to'],
  [/\butilized\b/gi, 'used'], [/\butilizing\b/gi, 'using'],
  [/\ba number of\b/gi, 'several'], [/\bon a daily basis\b/gi, 'daily'],
  [/\bwith the use of\b/gi, 'using'], [/\bas well as\b/gi, 'and'],
]
export function rewrite(input: string) {
  let result = input
  for (const [pattern, replacement] of edits) result = result.replace(pattern, replacement)
  return result.replace(/^(\s*[•*–-]?\s*)(\p{Ll})/u, (_, prefix: string, first: string) => prefix + first.toUpperCase())
}
function excerpts(resume: Resume) {
  const lines = linesOf(resume).filter(row => !row.heading && row.line.length >= 24 && !/@|https?:\/\/|www\./i.test(row.line))
  return lines.length ? lines : linesOf(resume).filter(row => !row.heading && row.line && !/@|https?:\/\/|www\./i.test(row.line))
}
export function suggestions(resume: Resume) {
  return excerpts(resume).map(row => ({ ...row, after: rewrite(row.line) }))
    .sort((a, b) => Number(b.after !== b.line) - Number(a.after !== a.line)).slice(0, 8)
}
export function revisedText(ws: Workspace) {
  return ws.resume.text.split('\n').map((line, i) => ws.edits[i]?.status === 'accepted' ? ws.edits[i].text : line).join('\n')
}
const quantity = /\b\d+(?:[.,]\d+)?\s*(?:%|users?|clients?|hours?|teams?|interviews?|tests?|projects?|days?|people|weeks?|minutes?|customers?|commuters?)|\b(?:doubled|halved)\b/i
const outcomes = /\b(reduced|improved|increased|saved|result(?:ed)?|enabled|prevented|achieved|grew|cut|decreased|learned|led to)\b/i
const ownership = /\bI\s+(?:\w+\s+){0,2}(?:built|designed|chose|decided|led|created|measured|implemented|wrote|tested|interviewed|changed|developed|fixed|proposed|analysed|analyzed|used|compared|organized|managed)\b/i
function observation(line: string, section: string) {
  if (/responsible for|helped to|duties included|worked on/i.test(line)) return {
    burns: ['Your contribution could be more specific.', 'This reads like the job description got the byline.', '“I was there” is doing a lot of heavy lifting here.'],
    fix: 'Name the part you owned. Start with the action you took, then explain what changed.', heat: 3 }
  if (/skills/i.test(section)) return {
    burns: ['A practical example would give this list context.', 'A toolbox is nice. Show us something you built.', 'This skills list brought the entire toolbox and forgot the project.'],
    fix: 'Pick a skill that matters for your target role and show where you applied it in a project bullet.', heat: 2 }
  if (line.length > 185) return {
    burns: ['There are several ideas competing for attention.', 'This bullet is attempting a full career autobiography.', 'Someone give this sentence a lunch break.'],
    fix: 'Split it at the change of topic. Lead with the outcome and keep one supporting action per bullet.', heat: 2 }
  if (quantity.test(line) && outcomes.test(line)) return {
    burns: ['This pairs an action with a measurable outcome.', 'A result with receipts. This one survives the roast.', 'Actual evidence? The roast department has lost a customer.'],
    fix: 'Keep this detail. Be ready to explain the baseline and how you measured the change.', heat: 0 }
  if (/passionate|hardworking|motivated|team player|detail.oriented/i.test(line)) return {
    burns: ['Replace a personal quality with an example.', 'A recruiter has met this exact adjective before.', 'This sentence could swap resumes without anyone noticing.'],
    fix: 'Choose one claim and support it with a specific piece of work, a decision or an outcome.', heat: 3 }
  if (quantity.test(line)) return {
    burns: ['The number gives useful scale.', 'You brought the numbers. Where’s the ending?', 'The stat showed up to the interview alone.'],
    fix: 'Explain what the number helped you learn, deliver or improve.', heat: 1 }
  return { burns: ['Give this detail a little more context.', 'The setup is here. The payoff is still offstage.', 'This line left the best part in the drafts.'],
    fix: 'Add one concrete detail a reader can picture, such as the audience, a constraint or the result.', heat: 2 }
}
export function roastNotes(resume: Resume) {
  const rows = excerpts(resume)
  const firstOfSection = rows.filter((row, i) => rows.findIndex(r => r.section === row.section) === i)
  return [...firstOfSection, ...rows.filter(row => !firstOfSection.includes(row))].slice(0, 5)
    .map(row => ({ ...row, ...observation(row.line, row.section) }))
}
export function questions(resume: Resume, role: string) {
  const raw = excerpts(resume)
  const ranked = [...raw.filter(r => /experience|projects/i.test(r.section)), ...raw.filter(r => !/experience|projects/i.test(r.section))]
  const clip = (s: string, n: number) => s.length > n ? s.slice(0, n).replace(/\s+\S*$/, '') + '…' : s
  const prompts = [
    (ref: string) => 'Your resume says “' + ref + '”. What did you personally contribute?',
    (ref: string) => 'Thinking about “' + ref + '”, what was the hardest decision and which alternatives did you consider?',
    (ref: string) => 'Looking back at “' + ref + '”, how did you know your approach worked' + (role ? ', and how would you apply that lesson as a ' + role : '') + '?',
  ]
  return prompts.map((prompt, i) => {
    const quote = ranked.length ? ranked[i % ranked.length].line : 'the experience described in your resume'
    return { question: prompt(clip(quote.replace(/^[•*-]\s*/, '').replace(/[.!;:]$/, ''), 100)), quote }
  })
}
export function reviewAnswer(text: string) {
  const words = text.trim().split(/\s+/).filter(Boolean).length
  if (!words) return { strength: '', next: 'Try this question again with a concrete example from your resume.' }
  return {
    strength: ownership.test(text) ? 'You named an action you took personally.' : quantity.test(text) ? 'You included a concrete measure of scale.' : outcomes.test(text) ? 'You described a result or lesson.' : 'You gave a starting point for the follow-up conversation.',
    next: !ownership.test(text) ? 'Name one decision you made yourself and explain why you made it.' : !outcomes.test(text) ? 'Close with the result and how you verified it.' : !quantity.test(text) ? 'Where possible, add a measure of scale or a specific before-and-after example.' : 'Prepare for a follow-up about alternatives and what you would do differently.',
  }
}
export function downloadText(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

