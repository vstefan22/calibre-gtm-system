import { mutationOptions, queryOptions, useMutation, useQueryClient } from '@tanstack/react-query'
import type { QueryClient } from '@tanstack/react-query'
import { workspaceKey } from '../../app/queryClient'
import { ApiError, messageFor, request } from '../../shared/http'
import { companyQuery } from '../company/queries'
import { operationsQuery } from '../operations/queries'
import type { OutcomePayload, StartPayload, TodayData, Work, WorkAction, WorkUpdate } from './types'
import { useWorkUi } from './workUi'

const todayKey = [...workspaceKey, 'today'] as const

export const todayQuery = (search: string) => queryOptions({
  queryKey: [...todayKey, search],
  queryFn: ({ signal }) => request<TodayData>('/api/today/' + search, { signal }),
})

export function workMutation(client: QueryClient, work: Pick<Work, 'id' | 'company_id'>) {
  return mutationOptions({
    mutationFn: ({ kind, ...data }: WorkAction) =>
      request<WorkUpdate, StartPayload | OutcomePayload>(
        '/api/work/' + work.id + '/' + kind + '/', { method: 'POST', data },
      ),
    async onSettled(result, error, action) {
      try {
        // Queue totals and filtered membership come from a fresh read, never a row response.
        await client.invalidateQueries({ queryKey: todayKey })
        if (action.kind === 'outcome') {
          await Promise.all([
            client.invalidateQueries({ queryKey: companyQuery(work.company_id).queryKey }),
            client.invalidateQueries({ queryKey: operationsQuery.queryKey }),
          ])
        }
      } finally {
        const notice = error instanceof ApiError && error.status < 500
          ? { severity: 'error' as const, message: messageFor(error, 'The action was rejected.') }
          : error ? { severity: 'warning' as const, message: 'Could not confirm the action. Check the current task before trying again.' }
          : result?.work.state === 'done' ? { severity: 'success' as const, message: 'Outcome saved.' } : null
        useWorkUi.getState().finish(work.id, notice)
      }
    },
  })
}

export function useWorkAction(work: Work) {
  const mutation = useMutation(workMutation(useQueryClient(), work))
  return (action: WorkAction) => {
    if (useWorkUi.getState().begin(work.id)) mutation.mutate(action)
  }
}
