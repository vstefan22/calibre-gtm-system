import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { offers } from './api'
import { SettingsForm } from './Forms'

it('offers four launch destinations alongside contact and related guides', () => {
  const settings = {
    version: 1, site_ready: false, site_host: '', scheduling: false, cadence_days: 7,
    launch_batch: 3, destinations: {}, source_ids: [], voice_version: 1, samples: [],
    guidance: '', provider: 'fixture',
  }
  const html = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>
    <SettingsForm settings={settings} panel="settings" onSaved={() => {}}/>
  </QueryClientProvider>)
  expect(Object.keys(offers).sort()).toEqual(['drupal', 'fit', 'prebuilt', 'rescue'])
  expect(html.match(/type="url"/g)).toHaveLength(6)
  for (const label of [...Object.values(offers), 'Contact Calibre', 'Related guides']) {
    expect(html).toContain(label)
  }
})
