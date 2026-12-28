import { describe, expect, it } from 'vitest'
import { matches, wordCount } from './cards'
import type { Card, Profile } from './cards'

const author: Profile = {id:'p',voice_id:'v',version:1,display_name:'Example',handle:'@demo',avatar:null,auto_generate:false}
const card: Card = {id:'c',profile_id:'p',name:'Example',handle:'@demo',quote_source:'custom',quote:'A line',
  status:'ready',preview_url:'/preview',download_url:'/download',applied:false,stale:false}

describe('Quote card editor', () => {
  it('counts words across paragraphs and permits longer custom text', () => {
    expect(wordCount('  A   line\n\nand more. ')).toBe(4)
    expect(wordCount(' ')).toBe(0)
    expect(wordCount('word '.repeat(18))).toBe(18)
  })
  it('requires an available preview matching the current author and wording', () => {
    expect(matches(card,author,card.quote)).toBe(true)
    expect(matches({...card,stale:true},author,card.quote)).toBe(false)
    expect(matches(card,author,'Changed')).toBe(false)
    expect(matches(card,{...author,handle:'@different'},card.quote)).toBe(false)
    expect(matches({...card,preview_url:null},author,card.quote)).toBe(false)
    expect(matches({...card,status:'pending'},author,card.quote)).toBe(false)
  })
})
