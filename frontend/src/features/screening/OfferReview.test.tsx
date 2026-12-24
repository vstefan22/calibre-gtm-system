import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { OfferReview } from './OfferReview'

it.each(['fit', 'prebuilt'])('offers both qualification choices when the proposal is %s', proposed => {
  const html = renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <OfferReview name="Example" decisionId="fixture" version={1} proposedOffer={proposed} onSaved={() => {}}/>
    </QueryClientProvider>,
  )
  expect(html).toContain('value="fit">Qualify for Free Fit Check</button>')
  expect(html).toContain('value="prebuilt">Qualify for Prebuilt</button>')
  expect(html).toContain('Disqualify</button>')
})
