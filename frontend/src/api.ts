import { useEffect, useState } from 'react'

export const sessionExpired = 'calibre:session-expired'

export class ApiError extends Error {
  constructor(public readonly status: number, public readonly payload: unknown) {
    super(errorMessage(payload, status))
  }
}

function errorMessage(payload: unknown, status: number) {
  if (payload && typeof payload === 'object') {
    if ('notice' in payload && typeof payload.notice === 'string') return payload.notice
    if ('detail' in payload && typeof payload.detail === 'string') return payload.detail
    const fields = Object.values(payload).flat().filter((value): value is string => typeof value === 'string')
    if (fields.length) return fields.join(' ')
  }
  return status === 403 ? 'Session or CSRF check failed. Reload the page and try again.' : 'The request could not be completed.'
}

export async function api<T>(path: string, options: {
  signal?: AbortSignal
  method?: 'POST' | 'DELETE'
  csrf?: string
  data?: object
} = {}): Promise<T> {
  const { signal, method, csrf, data } = options
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (csrf) headers['X-CSRFToken'] = csrf
  if (data) headers['Content-Type'] = 'application/json'
  const response = await fetch(path, {
    credentials: 'same-origin', headers, signal, method, body: data ? JSON.stringify(data) : undefined,
  })
  const payload = response.headers.get('Content-Type')?.includes('application/json') ? await response.json() : null
  if (!response.ok) {
    if (response.status === 403 && payload?.detail === 'Authentication credentials were not provided.') {
      window.dispatchEvent(new Event(sessionExpired))
    }
    throw new ApiError(response.status, payload)
  }
  return payload as T
}

type Resource<T> = { path: string; result?: T; error?: string }

export function useResource<T>(path: string) {
  const [resource, setResource] = useState<Resource<T>>({ path })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    api<T>(path, { signal: controller.signal }).then(
      result => { if (!controller.signal.aborted) setResource({ path, result }) },
      error => {
        if (!controller.signal.aborted) {
          setResource({ path, error: error instanceof ApiError ? error.message : 'Could not load this page. Check the connection and try again.' })
        }
      },
    )
    return () => controller.abort()
  }, [path, attempt])

  return {
    result: resource.path === path ? resource.result : undefined,
    error: resource.path === path ? resource.error : undefined,
    retry() {
      setResource({ path })
      setAttempt(count => count + 1)
    },
    update(fn: (current: T) => T) {
      setResource(current => current.path === path && current.result
        ? { path, result: fn(current.result) } : current)
    },
  }
}
