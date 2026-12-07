export type Session = { authenticated: boolean; csrf_token: string }
export type Page = { number: number; pages: number; count: number }
export type Summary = { queued: number; completed: number; held: number; target: number }
export type Work = {
  id: string
  channel: 'call' | 'linkedin'
  company_id: string
  company: string
  buyer: string
  role: string
  offer: string
  evidence: string
  due_at: string
  local_zone: string | null
  email_sent_at: string | null
  state: 'ready' | 'pending' | 'started' | 'held' | 'done'
  state_label: string
  reason: string
  start_key: string
  outcome_key: string
  outcomes: { value: string; label: string }[]
  outcome: string
}
export type Touch = { id: string; company_id: string; company: string; contact: string; kind: string; occurred_at: string }
export type TodayData = {
  at: string
  selected: string
  summary: Summary
  work: Work[]
  replies: Touch[]
  page: Page | null
}
export type WorkUpdate = { work: Work; summary: Summary; notice: string }

export type CompanySummary = {
  id: string; name: string; domain: string; country: string; offer: string | null; readiness: string
}
export type PipelineData = { companies: CompanySummary[]; page: Page; term: string }
export type CompanyData = CompanySummary & {
  routing: string
  roster: { id: string; name: string; rank: number; role: string; ended_at: string | null; verified_at: string }[]
  screens: {
    id: string; reason: string; version: string; current: boolean; observed_at: string
    excerpt: string; url: string; source: string; source_key: string
    offers: { code: string; label: string; status: string; checks: { code: string; label: string; status: string }[] }[]
  }[]
  events: Touch[]
}
export type OperationsData = {
  coverage: { feed: string; observed_at: string }[]
  uncertain: ExternalAction[]
  paused: ExternalAction[]
  offer_totals: { label: string; count: number }[]
}
export type ExternalAction = { id: string; company: string; operation: string; state_label: string }
