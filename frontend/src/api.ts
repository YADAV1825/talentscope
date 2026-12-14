/** Only public projections reach React. Private provider payloads stay on the server. */
export type Plan = { titles: string[]; location: string; days: number; target: number }
export type Pause = {
  pause_id: string
  kind: 'clarification' | 'approval'
  questions: string[]
  plan: Plan | null
  max_days: number
  country: string | null
}
export type Run = {
  id: string
  request: string
  created: string
  status: 'created' | 'running' | 'awaiting_clarification' | 'awaiting_approval' | 'completed' | 'failed'
  pause: Pause | null
  error: string | null
  events: { stage: string; count: number | null }[]
}
export type Metric = { name: string; count: number; percent: number; evidence_id: string }
export type Evidence = {
  id: string
  metric: string
  value: number | null
  posting_ids: string[]
  sample_size: number
  denominator: number
  method: string
}
export type Brief = {
  source: string
  role: string
  location: string
  generated: string
  summary: { sentences: string[] }
  insights: { text: string; confidence: string; support: number; evidence_id: string }[]
  outlook: { label: string; reason: string; provisional: boolean }
  demand: {
    relevant: number
    recent_7d: number
    dated: number
    employer_count: number
    employers: Metric[]
  }
  compensation: {
    currency: string
    eligible: number
    disclosed: number
    disclosure_pct: number | null
    median: number | null
    p25: number | null
    p75: number | null
  }
  skills: Metric[]
  recommendation: { title: string; band: [number, number] | null; skills: string[]; action: string }
  notes: {
    request: string
    plan: Plan
    exchanges: { question: string; answer: string }[]
    attempts: {
      query: { title: string; days: number; radius: number; location: string }
      change: string
      retrieved: number
      relevant_total: number
    }[]
    raw: number
    invalid: number
    duplicates: number
    irrelevant: number
    analysed: number
    unanalysed: number
    assumptions: string[]
    warnings: string[]
  }
  evidence: {
    registry: Record<string, Evidence>
    skill_mentions: Record<string, string[]>
    postings: {
      id: string
      source: string
      title: string
      employer: string | null
      location: string
      created: string | null
      url: string | null
      salary_min: number | null
      salary_max: number | null
      period: string
      currency: string
    }[]
  }
}
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export const authMode = import.meta.env.VITE_AUTH_MODE || 'guest'
const base = (import.meta.env.VITE_API_BASE || '').replace(/\/$/, '')
export type Api = <T>(path: string, options?: { body?: object; signal?: AbortSignal }) => Promise<T>

// Guest access survives a refresh. This random capability never appears in a URL.
function guest() {
  const stored = localStorage.getItem('ts.guest')
  if (stored) return stored
  const key = Array.from(crypto.getRandomValues(new Uint8Array(32)), (n) =>
    n.toString(16).padStart(2, '0'),
  ).join('')
  localStorage.setItem('ts.guest', key)
  return key
}

export function client(getToken?: () => Promise<string | null>): Api {
  return async <T>(path: string, { body, signal }: { body?: object; signal?: AbortSignal } = {}) => {
    const headers = new Headers()
    if (getToken) {
      const token = await getToken()
      if (!token) throw Error('Sign in again to access your analyses.')
      headers.set('Authorization', `Bearer ${token}`)
      // Never send X-Guest-Token alongside Bearer: backend rejects mixed credentials with 401.
    } else headers.set('X-Guest-Token', guest())
    if (body) headers.set('Content-Type', 'application/json')
    const response = await fetch(`${base}/api${path}`, {
      headers,
      signal,
      method: body ? 'POST' : 'GET',
      body: body ? JSON.stringify(body) : undefined,
    })
    if (!response.ok) {
      const info = await response.json().catch(() => null)
      throw new ApiError(
        response.status,
        typeof info?.detail === 'string'
          ? info.detail
          : 'Unable to reach TalentScope. Try again shortly.',
      )
    }
    return (path.endsWith('markdown') ? await response.text() : await response.json()) as T
  }
}

export function save(text: string, extension: 'json' | 'md') {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(
    new Blob([text], { type: extension === 'json' ? 'application/json' : 'text/markdown' }),
  )
  link.download = `brief.${extension}`
  link.click()
  // Defer blob revocation until the browser finishes initiating the download.
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
