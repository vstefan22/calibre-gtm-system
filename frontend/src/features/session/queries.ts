import { queryOptions, useMutation } from '@tanstack/react-query'
import { queryClient, sessionKey, workspaceKey } from '../../app/queryClient'
import { request } from '../../shared/http'
import { useWorkUi } from '../today/workUi'
import type { Credentials, Session } from './types'

const path = '/api/session/'
export const sessionQuery = queryOptions({
  queryKey: sessionKey,
  queryFn: ({ signal }) => request<Session>(path, { signal }),
  staleTime: Infinity,
})

function replaceSession(session: Session) {
  queryClient.removeQueries({ queryKey: workspaceKey })
  useWorkUi.getState().dismiss()
  queryClient.setQueryData(sessionKey, session)
}

export function useSignIn() {
  return useMutation({
    mutationFn: (credentials: Credentials) => request<Session, Credentials>(path, { method: 'POST', data: credentials }),
    onSuccess: replaceSession,
  })
}

export function useSignOut() {
  return useMutation({
    mutationFn: () => request<Session>(path, { method: 'DELETE' }),
    onSuccess: replaceSession,
  })
}
