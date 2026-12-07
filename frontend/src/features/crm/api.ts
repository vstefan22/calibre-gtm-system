import { queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import { workspaceKey } from '../../app/queryClient'
import { request } from '../../shared/http'
import type { List } from './types'

const crmKey = [...workspaceKey, 'crm'] as const
const url = '/api/crm/'

export function crmQuery<T>(path: string) {
  return queryOptions({
    queryKey: [...crmKey, path],
    queryFn: ({ signal }) => request<T>(url + path, { signal }),
  })
}

export function crmList<T>(path: string, search: string) {
  return crmQuery<List<T>>(path + '/' + search)
}

export function useCrmWrite<T = Record<string, unknown>>() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ path, data }: { path: string; data: object }) => request<T, object>(url + path, { method: 'POST', data }),
    onSuccess: () => { void client.invalidateQueries({ queryKey: workspaceKey }) },
  })
}
