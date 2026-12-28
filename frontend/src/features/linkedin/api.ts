import { useMutation, useQueryClient, queryOptions } from '@tanstack/react-query'
import { workspaceKey } from '../../app/queryClient'
import { request } from '../../shared/http'

export type Revision = {
  style?: import('../../shared/WritingStyles').Snapshot | null; instructions?: string|string[]
  id: string; copy: string; angle: string; format: string; number: number
  voice: string; voice_id: string; voice_version: number; date_sensitive: boolean; created_at: string
}
export type Slot = {
  card_status?: keyof typeof import("./cards").labels | null
  id: string | null; day: string; state: string; version: number; reason: string
  approved: boolean; scheduling: string; can_copy: boolean; revision: Revision | null
}
export type Material = {
  generated?: boolean
  id: string; kind: string; title: string; excerpt: string; url: string; provenance: string
  retrieved_on: string | null; access: string; permitted: boolean; author_confirmed: boolean; download: string | null
}
export type Detail = Slot & {
  brief: {reader: string; takeaway: string; tags: string[]; gaps: string[]} | null
  sources: Material[]; assets: Material[]; history: Revision[]; backups: Revision[]
  review: {decision: string; rationale: string; checked_at: string; claims: Array<{
    text: string; start: number; end: number; kind: string; finding: string; source_id: string | null; rationale: string
  }>} | null
  confirmations: Array<{day: string; confirmed_at: string; revision: Revision}>
  feedback: Array<{kind: string; text: string; decision: string; revision_id: string; created_at: string}>
}
export type Week = {
  monday: string; current: string; upcoming: string; cutoff: string; provisional: boolean; cutoff_setting: string | null
  released_at: string | null; slots: Slot[]; ready: number; provider: string; weeks: string[]
  held: Array<{id: string; angle: string; gaps: string[]; revision: Revision | null; reason: string}>
  run: {worker_delayed?: boolean; has_styles?: boolean; provider: string; stage: string; status: string; error: string; voice_version: number
    feedback_used: Array<{id: string; text: string}>; steps: Array<{stage: string; item: string; attempts: number; status: string; error: string
      output?: {usage?: {model?: string}; citations?: Array<{url: string; title: string; searched_on: string}>}}>} | null
}
export type Voice = {
  id: string; label: string; version: string; number: number; default: boolean; reference_url: string
  samples: string[]; preferences: string[]; reference_status: string
  suggestions: Array<{id: string; text: string; revision_id: string}>
}

const key = [...workspaceKey, 'linkedin']
export const editorialQuery = <T>(path: string) => queryOptions({
  queryKey: [...key, path],
  queryFn: ({signal}) => request<T>('/api/linkedin/' + path, {signal}),
})

export function useEditorialWrite() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({path, data}: {path: string; data: object | FormData}) =>
      request<object, object | FormData>('/api/linkedin/' + path, {method: 'POST', data}),
    onSuccess: () => { void client.invalidateQueries({queryKey: key}) },
  })
}
