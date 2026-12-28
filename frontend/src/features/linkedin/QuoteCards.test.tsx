import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { editorialQuery } from './api'
import type { Detail, Voice } from './api'
import { QuoteCardPanel, QuoteCardProfileEditor } from './QuoteCards'

const profile = {id:'profile', voice_id:'voice', display_name:'Taylor Example', handle:'@example', version:1, auto_generate:true}
const card = {id:'card', status:'ready', quote:'Keep the workflow simple.', name:'Taylor Example', handle:'@example',
  preview_url:'/private/image/', download_url:'/private/image/?download=1'}
const slot = {id:'slot', revision:{id:'revision'}} as Detail

function panel(data: object, configured = true) {
  const client = new QueryClient()
  client.setQueryData(editorialQuery('quote-profiles/').queryKey, configured ? [profile] : [])
  client.setQueryData(editorialQuery('slots/slot/quote-cards/').queryKey, {
    revision_id:'revision', previews:[], history:[], suggestions:[], ...data,
  })
  return renderToStaticMarkup(<QueryClientProvider client={client}>
    <QuoteCardPanel slot={slot}/>
  </QueryClientProvider>)
}

describe('LinkedIn quote card controls', () => {
  it('guides new users to an existing voice and shows configured preferences', () => {
    expect(panel({},false)).toContain('Choose a voice')
    const client = new QueryClient()
    client.setQueryData(editorialQuery('quote-profiles/').queryKey,[profile])
    const html = renderToStaticMarkup(<QueryClientProvider client={client}>
      <QuoteCardProfileEditor voice={{id:'voice',label:'Demo'} as Voice}/>
    </QueryClientProvider>)
    expect(html).toContain('Taylor Example')
    expect(html).toContain('checked=""')
  })
  it('renders private preview and download links only for available files', () => {
    const html = panel({previews:[card]})
    expect(html).toContain('src="/private/image/"')
    expect(html).toContain('href="/private/image/?download=1"')
    expect(html).toContain('Review or edit card')
    expect(panel({previews:[{status:'pending'}]})).toContain('Generating')
    expect(panel({attached:{status:'failed',applied:true}})).toContain('Restore exact PNG')
    expect(panel({revision_id:'previous',previews:[card]})).not.toContain('/private/image/')
  })
})
