import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { StylePicker, WritingStyles } from './WritingStyles'

function render(materials:boolean, enabled=true) {
  const client = new QueryClient()
  const preview = {name:'Test writer',version:1,instructions:'Start with a decision.'}
  client.setQueryData(['workspace','blog','styles'],[{
    ...preview, channel:'blog',slug:'test',topics:'decision',enabled,preview:enabled?preview:{},
    references:[{author:'Editor',title:'Example article',url:'https://example.test/article',
      posts:[],verified:true,enabled:true,analysis:'Brief introduction.',sample:''}],
  }])
  return renderToStaticMarkup(<QueryClientProvider client={client}>
    <WritingStyles channel="blog" materials={materials}/>
    <StylePicker channel="blog" value="" onChange={()=>{}}/>
  </QueryClientProvider>)
}
it('separates material links from the voice editor',()=>{
  expect(render(true)).toContain('https://example.test/article')
  expect(render(false)).toContain('Start with a decision.')
  expect(render(false)).toContain('Automatic per article')
})
it('explains how to unblock generation',()=>{
  expect(render(false,false)).toContain('Enable a verified style')
})
