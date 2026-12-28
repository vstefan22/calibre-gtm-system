import {QueryClient,QueryClientProvider} from '@tanstack/react-query'
import {renderToStaticMarkup} from 'react-dom/server'
import {MemoryRouter} from 'react-router-dom'
import {expect,it} from 'vitest'
import {Intelligence} from './Intelligence'
import {crmQuery} from './api'
import {IssueBadge} from './Issues'
import {Planning} from './Planning'

function render(view:string){
  const client=new QueryClient()
  const issues={stale:true,first:[],critical:1,count:2}
  client.setQueryData(crmQuery('issues/summary/').queryKey,issues)
  client.setQueryData(crmQuery('intelligence/overview/').queryKey,{
    as_of:'2027-02-04',issues,plan:{day:24,mode:'first',remaining:77,scenarios:{},excluded:[],active:[],attempted:0},
    finance:{booked:0,collected:0,outstanding:0},metrics:[],gaps:[],investigations:[],feeds:{calendar:false},
    funnel:Object.fromEntries(['attempt','interest','held','qualified','paid_offer','first_paid'].map(k=>[k,{units:0}]))
  })
  return renderToStaticMarkup(<QueryClientProvider client={client}><MemoryRouter initialEntries={['/crm/intelligence/?view='+view]}>
    <IssueBadge/><Intelligence/><Planning config={{}}/>
  </MemoryRouter></QueryClientProvider>)
}
it('keeps an immature sprint useful without inventing probabilities',()=>{
  const html=render('Overview')
  for(const label of ['First paid signature pending','Day 24','Forecast unavailable','1 critical','Live funnel','Staffed start hour'])expect(html).toContain(label)
  expect(html).not.toContain('Metrics Sheet')
})
it('shows unavailable calendar coverage',()=>{
  expect(render('Measurement+health')).toContain('Coverage unknown')
})
