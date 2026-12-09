import { queryOptions } from '@tanstack/react-query'
import { workspaceKey } from '../../app/queryClient'
import { request } from '../../shared/http'

export type Segment = { id: string; start_ms: number; end_ms: number; text: string; speaker: string | null }
type Media = {
  status: string; decision: string; started_at: string | null; error: string; stage: string
  audio: string | null; segments: Segment[]
  coaching: Partial<{segment_id: string; quote: string; objection: string; improvement: string}>
}
export type Context = {
  company: string; buyer: string; role: string; buyer_zone: string; campaign: string
  evidence: string; evidence_at: string; prepared_at?: string; script_version: string; script: string; experiment_id: string | null
  disclosure: string; opener: string; assigned_opener: string; arm: string; override: string
  recording_policy?: string; activity: { kind: string; at: string }[]
}
export type Attempt = {
  id: string; mode: string; work: string; state: string; line_open: boolean; wrap_up: boolean
  issue: string; answered_at: string | null; ended_at: string | null; destination: string; caller_id: string
  context: Context; receipt: Partial<{value: string; callback_zone: string; opener_capture: string}>
  sync: string; recording: Media | null; follow_up_at: string | null
}
type Desk = {
  enabled: boolean; mode?: string; issue?: string
  pending?: {id: string; work: string; state: string; company: string}[]
  callbacks?: {id: string; company: string; at: string; zone: string}[]
  experiments?: Record<string, string | number>[]
}
type WorkDial = {
  mode: string; context: Context; attempt: Attempt | null; issue?: string; destination: string; caller_id: string
  outcomes?: Record<string, string>
}

export const dialerKey = [...workspaceKey, 'dialer'] as const
const base = '/api/dialer/'

export const deskQuery = queryOptions({
  queryKey: [...dialerKey, 'desk'], queryFn: ({signal}) => request<Desk>(base, {signal}), refetchInterval: 10000,
})

export const workDialQuery = (work: string) => queryOptions({
  queryKey: [...dialerKey, 'work', work], queryFn: ({signal}) => request<WorkDial>(base + 'work/' + work + '/', {signal}),
  enabled: Boolean(work),
})

export const attemptQuery = (id: string) => queryOptions({
  queryKey: [...dialerKey, 'attempt', id], queryFn: ({signal}) => request<Attempt>(base + 'attempts/' + id + '/', {signal}),
  enabled: Boolean(id),
  refetchInterval: query => {
    const attempt = query.state.data
    return attempt && (attempt.line_open || ['queued', 'dispatching', 'uncertain'].includes(attempt.sync) ||
      attempt.recording?.stage) ? 2500 : false
  },
})

export const reserveDial = (work: string, key: string, override: string) =>
  request<{attempt: Attempt; grant?: string}, {key: string; override: string}>(
    base + 'work/' + work + '/', {method: 'POST', data: {key, override}},
  )

export const callAction = (id: string, action: string, data: Record<string, unknown> = {}) =>
  request<Attempt, Record<string, unknown>>(base + 'attempts/' + id + '/' + action + '/', {method: 'POST', data})

export const requestToken = (id: string) =>
  request<{token: string}, Record<string, never>>(base + 'attempts/' + id + '/token/', {method: 'POST', data: {}})
