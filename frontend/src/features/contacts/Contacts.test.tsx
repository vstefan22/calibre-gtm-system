import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { DecisionMakers, DiscoveryPanel } from './Contacts'

it('keeps the preferred buyer visible alongside the eligible alternative', () => {
  const client = new QueryClient()
  const decision = {
    version: 1,
    matched: 'Finance',
    rationale: 'Finance leadership',
    verified_at: '2026-12-30',
    source: 'https://tools.example/team',
  }
  client.setQueryData(['contacts', 'companies/one/'], {
    workflow: 'email_first',
    ready: true,
    selected: 2,
    state: 'ready',
    usage: [],
    history: [],
    buyers: [
      { id: 'first', name: 'Alex', position: 1, role: 'CFO', decision, email_status: 'unavailable' },
      {
        id: 'next',
        name: 'Sam',
        position: 2,
        active: true,
        role: 'COO',
        decision,
        email: 'sam@tools.example',
      },
    ],
  })
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <DecisionMakers id="one" />
    </QueryClientProvider>,
  )
  for (const phrase of [
    'First choice',
    'Alex',
    'Eligible contact',
    'sam@tools.example',
    'Outreach-ready',
    'Finance leadership',
  ])
    expect(html).toContain(phrase)
})

it('shows simulated workload and credit controls separately', () => {
  const client = new QueryClient()
  client.setQueryData(['contacts', 'dashboard/?offset=0&q='], {
    total: 4,
    ready: 2,
    states: [],
    roster: [],
    settings: { paused: false, call_target: 50 },
    credits: {},
    usage: [],
    jobs: [],
  })
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <DiscoveryPanel />
    </QueryClientProvider>,
  )
  expect(html).toContain('2 of 4 companies ready')
  expect(html).toContain('Call target')
  expect(html).toContain('Simulation')
})
