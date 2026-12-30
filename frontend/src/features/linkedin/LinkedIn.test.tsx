import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'
import { editorialQuery } from './api'
import { LinkedIn } from './LinkedIn'

vi.mock('./ChatGPTConnection', () => ({ChatGPTConnection: () => null}))

function renderWeek(status: string, provider = 'openai_chatgpt', delayed = false, steps: object[] = []) {
  const client = new QueryClient()
  const monday = '2027-01-04'
  client.setQueryData(editorialQuery('week/').queryKey, {
    provider, monday, upcoming: monday, current: '2026-12-28', weeks: [], slots: [], held: [],
    cutoff: '2027-01-02T08:00:00Z', released_at: status === 'complete' ? monday : null,
    run: {status, worker_delayed: delayed, stage: 'mine', feedback_used: [], steps},
  })
  return renderToStaticMarkup(<QueryClientProvider client={client}>
    <MemoryRouter><LinkedIn/></MemoryRouter>
  </QueryClientProvider>)
}

it('shows the worker command only for overdue ChatGPT jobs', () => {
  expect(renderWeek('queued', 'openai_chatgpt', true)).toContain('manage.py runworker --editorial --loop')
  expect(renderWeek('queued')).not.toContain('manage.py runworker')
})

it('blocks generation and explains how to enable it', () => {
  const html = renderWeek('stopped', 'disabled')
  expect(html).toContain('Enable subscription usage')
  expect(html).toMatch(/<button[^>]*disabled[^>]*>Run now/)
})

it.each([
  ['queued', false, true],
  ['running', false, true],
  ['retry', true, true],
  ['waiting', true, true],
  ['stopped', true, false],
  ['complete', false, false],
] as const)('shows the weekly generation controls for %s', (status, start, stop) => {
  const html = renderWeek(status)
  expect(html.includes('Run now')).toBe(start)
  expect(html.includes('Stop generation')).toBe(stop)
})

it('shows a saved correction as resumable work', () => {
  const html = renderWeek('failed', 'openai_chatgpt', false, [
    {stage: 'write', item: 'draft', status: 'done', attempts: 1},
    {stage: 'review', item: 'draft', status: 'done', attempts: 1},
    {stage: 'write', item: 'draft:1', status: 'failed', attempts: 1},
  ])
  expect(html).toContain('Resume generation')
  expect(html).toContain('2 completed steps saved')
  expect(html).toContain('Next up is a draft revision')
  expect(html).not.toContain('Run now')
})
