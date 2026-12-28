import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { editorialQuery } from './api'
import { LinkedIn } from './LinkedIn'

vi.mock('./ChatGPTConnection', () => ({ChatGPTConnection: () => null}))

it.each([
  ['queued', false, true],
  ['running', false, true],
  ['retry', true, true],
  ['waiting', true, true],
  ['stopped', true, false],
  ['complete', false, false],
] as const)('shows the weekly generation controls for %s', (status, start, stop) => {
  const client = new QueryClient()
  const monday = '2027-01-04'
  client.setQueryData(editorialQuery('week/').queryKey, {
    monday, upcoming: monday, current: '2026-12-28', weeks: [], slots: [], held: [],
    cutoff: '2027-01-02T08:00:00Z', released_at: status === 'complete' ? monday : null,
    run: {status, stage: 'mine', steps: []},
  })
  const html = renderToStaticMarkup(<QueryClientProvider client={client}>
    <MemoryRouter><LinkedIn/></MemoryRouter>
  </QueryClientProvider>)
  expect(html.includes('Run now')).toBe(start)
  expect(html.includes('Stop generation')).toBe(stop)
})
