import { MutationObserver, QueryClient, QueryObserver } from '@tanstack/react-query'
import { afterEach, expect, test, vi } from 'vitest'
import { todayQuery, workMutation } from './queries'
import type { TodayData } from './types'
import { useWorkUi } from './workUi'

afterEach(() => {
  vi.unstubAllGlobals()
  useWorkUi.setState({ pending: {}, notice: null })
})

function queue(completed: number): TodayData {
  return {
    at: '2026-12-07T16:00:00Z', selected: 'calls', work: [], replies: [], page: null,
    summary: { queued: 63 - completed, completed, held: 1, target: 50 },
  }
}

function receipt(completed: number) {
  return Response.json({ work: { state: 'done' }, notice: '', summary: queue(completed).summary })
}

test('out-of-order action receipts cannot replace current queue counts', async () => {
  const client = new QueryClient()
  const query = todayQuery('')
  const fetchCurrentQueue = () => Response.json(queue(2))
  let resolveFirst!: (response: Response) => void
  const firstReceipt = new Promise<Response>(resolve => { resolveFirst = resolve })
  const fetch = vi.fn(async (path: string) => {
    if (path === '/api/today/') return fetchCurrentQueue()
    if (path === '/api/work/first/outcome/') return firstReceipt
    return receipt(2)
  })
  vi.stubGlobal('fetch', fetch)

  client.setQueryData(query.queryKey, queue(0))
  const observer = new QueryObserver(client, { ...query, staleTime: Infinity })
  const unsubscribe = observer.subscribe(() => undefined)
  try {
    const first = new MutationObserver(client, workMutation(client, { id: 'first', company_id: 'a' }))
    const second = new MutationObserver(client, workMutation(client, { id: 'second', company_id: 'b' }))
    const early = first.mutate({ kind: 'outcome', key: 'first', outcome: 'no_answer', requested_at: null })
    await second.mutate({ kind: 'outcome', key: 'second', outcome: 'no_answer', requested_at: null })
    resolveFirst(receipt(1))
    await early
    expect(client.getQueryData(query.queryKey)).toEqual(queue(2))
    expect(fetch.mock.calls.filter(([path]) => path === '/api/today/')).toHaveLength(2)
  } finally {
    unsubscribe()
    client.clear()
  }
})

test('the per-item request guard survives remounts and keeps failures visible', () => {
  const operations = useWorkUi.getState()
  expect(operations.begin('item')).toBe(true)
  expect(useWorkUi.getState().begin('item')).toBe(false)
  expect(operations.begin('other')).toBe(true)
  operations.finish('item', { severity: 'error', message: 'Rejected' })
  operations.finish('other', { severity: 'success', message: 'Outcome saved.' })
  expect(useWorkUi.getState().notice?.message).toBe('Rejected')
  expect(operations.begin('item')).toBe(true)
})

test('a lost mutation response is reported as uncertain and is never retried automatically', async () => {
  const client = new QueryClient()
  const fetch = vi.fn(async () => { throw new TypeError('Connection lost') })
  vi.stubGlobal('fetch', fetch)
  expect(useWorkUi.getState().begin('task')).toBe(true)
  try {
    const mutation = new MutationObserver(client, workMutation(client, { id: 'task', company_id: 'a' }))
    await expect(mutation.mutate({ kind: 'outcome', key: 'key', outcome: 'no_answer', requested_at: null }))
      .rejects.toThrow('Connection lost')
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(useWorkUi.getState().pending.task).toBeUndefined()
    expect(useWorkUi.getState().notice).toMatchObject({ severity: 'warning' })
  } finally {
    client.clear()
  }
})
