import type { Page, Touch } from '../../shared/types'

export type Summary = { queued: number; completed: number; held: number; target: number; quota?: {
  calls: ChannelQuota; emails: {sent: number}; linkedin: ChannelQuota
} }
type ChannelQuota = { completed: number; goal: number; due: number }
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
  follow_up_at: string | null
  local_zone: string | null
  state: 'ready' | 'pending' | 'started' | 'held' | 'done' | 'remote_done' | 'removed'
  state_label: string
  reason: string
  start_key: string
  outcome_key: string
  outcomes: { value: string; label: string }[]
  outcome: string
}
export type TodayData = {
  at: string
  selected: string
  summary: Summary
  work: Work[]
  replies: Touch[]
  page: Page | null
}
export type WorkUpdate = { work: Work; summary: Summary; notice: string }


export type StartPayload = { key: string }
export type OutcomePayload = StartPayload & { outcome: string; requested_at: string | null; notes?: string; operator_zone?: string }
export type WorkAction =
  | ({ kind: 'start' } & StartPayload)
  | ({ kind: 'outcome' } & OutcomePayload)
