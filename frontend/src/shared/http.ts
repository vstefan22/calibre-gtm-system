import { queryClient, sessionKey } from '../app/queryClient'
import type { Session } from '../features/session/types'

function errorMessage(payload: unknown, status: number) {
  if (payload && typeof payload === 'object') {
    if ('notice' in payload && typeof payload.notice === 'string') return payload.notice
    if ('detail' in payload && typeof payload.detail === 'string') return payload.detail
    const fields = Object.values(payload).flat().filter((value): value is string => typeof value === 'string')
    if (fields.length) return fields.join(' ')
  }
  return status === 403 ? 'Session or CSRF check failed. Reload the page and try again.' : 'The request could not be completed.'
}

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly payload: unknown) {
    super(errorMessage(payload, status))
  }
}

export function messageFor(error: unknown, fallback: string) {
  return error instanceof ApiError ? error.message : fallback
}

type Options<Body> =
  | { method?: 'GET'; signal?: AbortSignal }
  | { method: 'DELETE' }
  | { method: 'POST'; data: Body }

export async function request<Response, Body = never>(path: string, options: Options<Body> = {}): Promise<Response> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  const write = options.method === 'POST' || options.method === 'DELETE'
  if (write) {
    const csrf = queryClient.getQueryData<Session>(sessionKey)?.csrf_token
    if (csrf) headers['X-CSRFToken'] = csrf
  }
  const multipart = options.method === 'POST' && options.data instanceof FormData
  if (options.method === 'POST' && !multipart) headers['Content-Type'] = 'application/json'
  const response = await fetch(path, {
    credentials: 'same-origin', headers,
    method: options.method,
    signal: 'signal' in options ? options.signal : undefined,
    body: options.method === 'POST' ? (multipart ? options.data as FormData : JSON.stringify(options.data)) : undefined,
  })
  const payload = response.headers.get('Content-Type')?.includes('application/json') ? await response.json() : null
  if (!response.ok) {
    if (response.status === 403 && payload?.detail === 'Authentication credentials were not provided.') {
      void queryClient.invalidateQueries({ queryKey: sessionKey })
    }
    throw new ApiError(response.status, payload)
  }
  return payload as Response
}
