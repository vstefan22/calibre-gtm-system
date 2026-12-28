import { Alert, Button, Checkbox, FormControlLabel, MenuItem, Stack, TextField, Typography } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { workspaceKey } from '../app/queryClient'
import { editorialQuery, type Voice } from '../features/linkedin/api'
import { request } from './http'

type Channel = 'linkedin' | 'blog'
type Reference = {
  author:string; title:string; url:string; posts:string[]; analysis:string; sample:string
  verified:boolean; enabled:boolean; checked:string
}
export type Snapshot = {name:string; version:number; instructions:string; analysis:string[]; samples:string[]}
type Profile = {
  excluded?:string[]; channel:Channel; slug:string; name:string; version:number; topics:string; enabled:boolean
  instructions:string; references:Reference[]; preview:Partial<Snapshot>
}
const endpoint = (channel:Channel) => '/api/'+channel+'/styles/'
function useLibrary(channel:Channel) {
  return useQuery({queryKey:[...workspaceKey,channel,'styles'], queryFn:()=>request<Profile[]>(endpoint(channel))})
}
function current(rows:Profile[] = []) {
  return rows.filter((p,i)=>rows.findIndex(r=>p.slug===r.slug)===i)
}
export function StylePicker({channel,value,onChange,voice}:{voice?:string;channel:Channel;value:string;onChange:(slug:string)=>void}) {
  const rows = useLibrary(channel)
  const options = current(rows.data).filter(p=>p.preview.name && !p.excluded?.includes(voice??""))
  if (rows.isError) return <Alert severity="error">Could not load writing styles.</Alert>
  if (rows.data && !options.length) return <Alert severity="warning">Enable a verified style in Voices to generate drafts.</Alert>
  return <TextField select label="Writing style" sx={{minWidth:195}} value={value||"auto"} onChange={e=>onChange(e.target.value==="auto"?"":e.target.value)}>
    <MenuItem value="auto">{channel==='blog'?'Automatic per article':'Automatic per post'}</MenuItem>
    {options.map(p=><MenuItem key={p.slug} value={p.slug}>{p.name}</MenuItem>)}
  </TextField>
}
export function StyleDetail({style,instructions}:{style?:Partial<Snapshot>|null;instructions?:string|string[]}) {
  if (!style?.name) return null
  return <details><summary>{style.name} · v{style.version} · Writing instructions</summary>
    {[...[instructions??''].flat(),style.instructions,...style.analysis??[],...style.samples??[]].filter(Boolean)
      .map((line,i)=><p key={i} style={{whiteSpace:'pre-wrap'}}>{line}</p>)}
  </details>
}
export function WritingStyles({channel,materials=false}:{channel:Channel;materials?:boolean}) {
  const rows = useLibrary(channel)
  const client = useQueryClient()
  const save = useMutation({mutationFn:(data:Profile|{install:true})=>request<Profile[],unknown>(endpoint(channel),{method:'POST',data}),
    onSuccess:data=>{client.setQueryData([...workspaceKey,channel,'styles'],data)
      void client.invalidateQueries({queryKey:[...workspaceKey,channel]})}})
  return <Stack gap={1.5} sx={{mb:3,maxWidth:'76ch',overflowWrap:'anywhere'}}>
    <Typography variant="h5" component="h2">{materials?'Writing references':'Writing styles'}</Typography>
    <Typography color="text.secondary">{materials?'These sources guide phrasing and structure. They cannot support factual claims.':'Your author voice takes priority. Automatic selection matches each brief to the topics below.'}</Typography>
    {rows.isError && <Alert severity="error">Could not load styles.</Alert>}
    {rows.data?.length===0 && <Button onClick={()=>save.mutate({install:true})}>Import writing library</Button>}
    {current(rows.data).map(p=><Editor key={p.slug+p.version} profile={p} materials={materials}
      history={rows.data?.filter(r=>r.slug===p.slug && r.version!==p.version)??[]}
      save={save.mutate} busy={save.isPending}/>)}
    {save.isError && <Alert severity="error">{save.error.message} Check required fields and HTTPS links.</Alert>}
    {save.isSuccess && <Alert severity="success">Library saved. New drafts use the updated profiles.</Alert>}
  </Stack>
}
function Editor({profile,materials,history,save,busy}:{profile:Profile;materials:boolean;history:Profile[];save:(p:Profile)=>void;busy:boolean}) {
  const [p,set] = useState(profile)
  const voices = useQuery({...editorialQuery<Voice[]>('voices/'),enabled:!materials && p.channel==='linkedin'})
  const update = (i:number, patch:Partial<Reference>)=>set({...p,references:p.references.map((r,n)=>n===i?{...r,...patch}:r)})
  return <Stack gap={1} sx={{borderTop:1,borderColor:'divider',pt:1.5}}>
    <strong>{profile.name} · v{profile.version} · {profile.preview.name?'Active':profile.enabled?'Needs verification':'Disabled'}</strong>
    {materials && p.references.map((r,i)=><Stack gap={1} key={i}>
      <div><a href={profile.references[i]?.url} target="_blank" rel="noreferrer">{r.title||'New reference'}</a> · {r.author} · {r.enabled?r.verified?'Verified '+r.checked:'Unverified':'Disabled'}</div>
      {r.posts.length>0 && <div>{r.posts.map((url,n)=><a key={n} href={url.startsWith('https://')?url:undefined} target="_blank" rel="noreferrer">Post {n+1} </a>)}</div>}
      <details open={!profile.references[i]}><summary>Review or refresh analysis</summary>
        <Stack gap={2} sx={{pt:2}}>
          {(['author','title','url','analysis','sample'] as const).map(k=><TextField key={k} label={({author:'Author',title:'Title',url:'Source URL',analysis:'Writing analysis',sample:'Approved style sample'})[k]}
            multiline={k==='analysis'||k==='sample'} value={r[k]} onChange={e=>update(i,{[k]:e.target.value,verified:false})}/>)}
          {p.channel==='linkedin' && <TextField multiline label="Public post links, one per line" value={r.posts.join('\n')}
            onChange={e=>update(i,{posts:e.target.value.split('\n'),verified:false})} helperText="Five distinct verified posts are required per style."/>}
          <Button onClick={()=>update(i,{checked:'',verified:false})}>Start a fresh review</Button>
          <FormControlLabel label="I reviewed the linked writing and confirmed this analysis" control={<Checkbox checked={r.verified} onChange={e=>update(i,{verified:e.target.checked})}/>}/>
          <FormControlLabel label="Use reference" control={<Checkbox checked={r.enabled} onChange={e=>update(i,{enabled:e.target.checked})}/>}/>
        </Stack>
      </details>
    </Stack>)}
    {materials ? <Button onClick={()=>set({...p,references:[...p.references,{author:p.name,title:'',url:'',analysis:'',sample:'',posts:[],enabled:true,verified:false,checked:''}]})}>Add reference</Button> :
      <>
        <Typography>{p.topics}</Typography>
        <StyleDetail style={profile.preview}/>
        <details><summary>Edit style</summary><Stack gap={2} sx={{pt:2}}>
          <TextField label="Style name" value={p.name} onChange={e=>set({...p,name:e.target.value})}/>
          <TextField label="Matching topics" value={p.topics} onChange={e=>set({...p,topics:e.target.value})}/>
          <TextField multiline label="Writer instructions" value={p.instructions} onChange={e=>set({...p,instructions:e.target.value})}/>
          {p.channel==='linkedin' && voices.data?.map(v=><FormControlLabel key={v.id} label={'Use with '+v.label} control={
            <Checkbox checked={!p.excluded?.includes(v.id)} onChange={e=>set({...p,excluded:e.target.checked?
              p.excluded?.filter(id=>id!==v.id):[...p.excluded??[],v.id]})}/>}/>)}
          <FormControlLabel label="Enable for generation" control={<Checkbox checked={p.enabled} onChange={e=>set({...p,enabled:e.target.checked})}/>}/>
        </Stack></details>
        {history.map(old=><details key={old.version}><summary>Earlier version {old.version}</summary>{old.instructions}{old.references.map((r,i)=><p key={i}>{r.title} · {r.analysis} {r.sample}</p>)}</details>)}
      </>}
    {JSON.stringify(p)!==JSON.stringify(profile) && <Button disabled={busy} onClick={()=>save({...p,references:p.references.map(r=>({...r,posts:r.posts.map(u=>u.trim()).filter(Boolean)}))})}>Save {p.name}</Button>}
  </Stack>
}
