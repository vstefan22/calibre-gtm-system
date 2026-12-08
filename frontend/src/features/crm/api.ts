import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import type { MutateOptions } from '@tanstack/react-query'
import { useRef } from 'react'
import { workspaceKey } from '../../app/queryClient'
import { ApiError, request } from '../../shared/http'
import type { CampaignCounts, Catalog, List } from './types'

const crmKey = [...workspaceKey, 'crm'] as const
const url = '/api/crm/'
type Write = { path: string; data: { key?: string } & Record<string, unknown> }

export function crmQuery<T>(path: string) {
  return queryOptions({
    queryKey: [...crmKey, path],
    queryFn: ({ signal }) => request<T>(url + path, { signal }),
  })
}

export function crmList<T>(path: string, search: string) {
  return crmQuery<List<T>>(path + '/' + search)
}

export const catalogQuery = crmQuery<Catalog>('catalog/')
export const campaignsQuery = crmQuery<CampaignCounts[]>('campaigns/')

export function useCrmWrite<T = Record<string, unknown>>() {
  const client = useQueryClient()
  const pending = useRef(false)
  const uncertain = useRef<{fingerprint: string; key: string} | null>(null)
  const write = useMutation<T, Error, Write>({
    mutationFn: ({ path, data }) => request<T, object>(url + path, { method: 'POST', data }),
    onSuccess: (_result, {path,data}) => {
      if (data.apply === false || (path === 'ai-review/' && data.apply !== true)) return
      void client.invalidateQueries({ queryKey: crmKey })
      if (path.includes('/action/') || path === 'apollo/personalization/') {
        void client.invalidateQueries({ queryKey: [...workspaceKey, 'today'] })
        void client.invalidateQueries({ queryKey: [...workspaceKey, 'operations'] })
      }
    },
    onSettled: (_result, error, {path,data}) => {
      pending.current = false
      if (error && (!(error instanceof ApiError) || error.status >= 500) && data.key) {
        const {key, ...fields} = data
        uncertain.current = {key, fingerprint: JSON.stringify([path, fields])}
      } else {
        uncertain.current = null
      }
    },
  })
  function mutate(input: Write, options?: MutateOptions<T, Error, Write>) {
    if (pending.current) return
    pending.current = true
    const {key, ...fields} = input.data
    const old = uncertain.current
    const reuse = key && old?.fingerprint === JSON.stringify([input.path, fields]) ? old.key : key
    write.mutate({path:input.path, data:reuse ? {...fields,key:reuse} : fields}, options)
  }
  return {...write, mutate}
}
