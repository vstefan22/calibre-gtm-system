import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { Progress } from './Drupal'

it('separates submitted rows, unique properties and company releases', () => {
  const html = renderToStaticMarkup(
    <Progress
      data={{
        counts: { qualified: 4, screening: 2, review: 1, retry: 2, budget: 1 },
        options: {
          mode: 'simulation',
          paused: false,
          scheduled: false,
          model: '',
          daily: 0,
          per_import: 0,
          concurrency: 8,
          pages: 6,
          interval: 2,
        },
        rows: { total: 12, processed: 12 },
        released: 3,
        spend: 0,
        reserved: 0,
        date: '2026-12-07',
        cost_per_qualified: null,
        provider: 'Simulated',
        models: [],
      }}
    />,
  )
  expect(html).toContain('5 of 10 websites screened')
  expect(html).toContain('12 of 12 input rows processed')
  expect(html).toContain('3 / 10 released today')
  expect(html).toContain('Schedule off')
})
