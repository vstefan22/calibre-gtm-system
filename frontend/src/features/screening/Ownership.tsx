import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { Alert, Button, Stack, TableCell, TableRow, TextField } from '@mui/material'
import { messageFor, request } from '../../shared/http'
import { DataTable, EmptyRow, eventTime, Loading, LoadError, Pagination } from '../../shared/ui'
import type { Page } from '../../shared/types'

const base = '/api/saas-intake/ownership/'
const states: Record<string,string> = {
  queued:'Queued',researching:'Researching',retry_pending:'Retry scheduled',confirmed_owned:'Confirmed subsidiary',
  needs_review:'Needs review',ready_for_release:'Ready for release',released:'Released',disqualified:'Disqualified',
}
const words = (s:string) => s.replaceAll('_',' ')
type Check = {
  id:string; claim:{name:string;domain:string;parent:string;parent_domain:string}; state:string
  reason:string; relationship:string; version:number; mode:string; created_at:string; due:string; finding:string; rule:string; cycle:number
}
type Queue = { rows:Check[]; counts:Record<string,number>; failed:number; page:Page; mode:string }
type Detail = Check & {
  evidence:{id:string;source:string;url:string;kind:string;excerpt:string;created_at:string;effective:string;cycle:number}[]
  observations:{source_id:string;source__page__offer:string;source__payload:unknown}[]
  requests:{id:string;cycle:number;created_at:string;source:string;url:string;status:number;error:string;cached:boolean;duration_ms:number}[]
  reviews:{created_at:string;actor_id:string;note:string;action:string;previous:unknown}[]
}

function Review({job}:{job:Detail}) {
  const client=useQueryClient()
  const [action,setAction]=useState('keep')
  const [notice,setNotice]=useState('')
  const [key,setKey]=useState(()=>crypto.randomUUID())
  const submit=useMutation({
    mutationFn:(data:object)=>request<Check,object>(base+job.id+'/'+(action==='recheck'?'recheck':'review')+'/',{method:'POST',data}),
    onSuccess:data=>{
      setNotice('Saved · '+states[data.state])
      setKey(crypto.randomUUID())
      void client.invalidateQueries({queryKey:['company-intake']})
    },
  })
  return <>
    {notice && <Alert severity="success">{notice}</Alert>}
    {job.mode==='enforced' && ['ready_for_release','needs_review'].includes(job.state) &&
    <form onSubmit={e=>{
      e.preventDefault()
      submit.mutate({...Object.fromEntries(new FormData(e.currentTarget)),key,version:job.version,action})
    }}>
      <h3>Ownership decision</h3>
      <Stack spacing={2} sx={{maxWidth:720}}>
        <label>Action <select value={action} onChange={e=>setAction(e.target.value)}>
          <option value="keep">Keep under review</option>
          <option value="release">Release to screening</option>
          <option value="disqualify">Disqualify</option>
          <option value="correct_parent">Correct parent and research again</option>
          <option value="recheck">Research again</option>
        </select></label>
        {action==='correct_parent' && <>
          <TextField required name="parent" label="Correct parent name"/>
          <TextField required name="domain" label="Parent domain"/>
        </>}
        {action==='release' && <Alert severity="info">Release makes this company eligible for the next screening. It does not start a run or spend credits.</Alert>}
        <TextField required multiline minRows={2} name="note" label="Reason and supporting evidence" helperText="At least 8 characters"/>
        <Button type="submit" variant="contained" disabled={submit.isPending}>Save decision</Button>
        {submit.error && <Alert severity="error">{messageFor(submit.error,'Could not save review.')}</Alert>}
      </Stack>
    </form>}
  </>
}

function Investigation({id}:{id:string}) {
  const [params]=useSearchParams()
  const back=new URLSearchParams(params)
  back.delete('id')
  const query=useQuery({queryKey:['company-intake','ownership',id],
    queryFn:({signal})=>request<Detail>(base+id+'/',{signal}),
    refetchInterval:q=>['queued','researching','retry_pending'].includes(q.state.data?.state || '')?10000:false})
  const job=query.data
  if(query.error)return <LoadError error="Investigation unavailable." retry={()=>void query.refetch()}/>
  if(!job)return <Loading/>
  return <section>
    <Link to={'/screening/ownership/?'+back.toString()}>All investigations</Link>
    <h1>{job.claim.name}</h1>
    <p>{job.claim.domain || 'Domain missing'} · {job.observations.map(o=>o.source__page__offer==='fit'?'Free Fit Check':'Prebuilt').join(', ')}</p>
    <dl className="facts"><div><dt>Parent under review</dt><dd>{job.claim.parent || 'Unknown'} {job.claim.parent_domain}</dd></div>
      <div><dt>Relationship</dt><dd>{words(job.relationship || 'Pending')}</dd></div>
      <div><dt>Decision</dt><dd>{states[job.state]}</dd></div></dl>
    <p>{job.reason} {job.due && 'Next check '+eventTime(job.due)}</p>
    <p>{job.mode==='comparison'?'Comparison only · ':''}{job.rule} · Investigation {job.cycle} · 0 paid credits</p>
    <h3>Independent evidence</h3>
    {job.evidence.length===0 && <p>No independent evidence recorded.</p>}
    {job.evidence.map(e=><article key={e.id} style={{borderLeft:'3px solid #387b76',paddingLeft:16,marginBlock:18,maxWidth:'76ch',overflowWrap:'anywhere'}}>
      <strong>{words(e.kind)}</strong> · {e.url.startsWith('https://')?<a href={e.url} target="_blank" rel="noreferrer">{words(e.source)}</a>:words(e.source)}
      <p>{e.excerpt}</p><small>Retrieved {eventTime(e.created_at)} · Investigation {e.cycle} {e.effective && ' · Effective '+e.effective}</small>
    </article>)}
    <Review key={job.id} job={job}/>
    <details><summary>Original Apollo records ({job.observations.length})</summary><pre style={{overflow:'auto'}}>{JSON.stringify(job.observations,null,2)}</pre></details>
    <details open={job.evidence.length===0}><summary>Source requests ({job.requests.length})</summary>
      {job.requests.map(r=><p key={r.id} style={{overflowWrap:'anywhere'}}>{eventTime(r.created_at)} · {words(r.source)} · {r.error || (r.cached?'Cached':r.status+' · '+r.duration_ms+' ms')}<br/>{r.url}</p>)}
    </details>
    <details><summary>Review history ({job.reviews.length})</summary><pre style={{overflow:'auto'}}>{JSON.stringify(job.reviews,null,2)}</pre></details>
  </section>
}

export default function Ownership(){
  const [params,setParams]=useSearchParams()
  const id=params.get('id')
  const query=useQuery({queryKey:['company-intake','ownership','queue',params.toString()],enabled:!id,
    queryFn:({signal})=>request<Queue>(base+'?'+params.toString(),{signal}),refetchInterval:15000})
  if(id)return <Investigation key={id} id={id}/>
  const data=query.data
  const filter=(key:string,value:string)=>{
    const next=new URLSearchParams(params)
    if(value)next.set(key,value)
    else next.delete(key)
    next.delete('page')
    setParams(next)
  }
  return <section>
    <Link to="/operations/">Operations</Link>
    <h1>Ownership verification</h1>
    {data?.mode==='disabled' && <Alert severity="warning">Independent checks are off. The existing Apollo rule still applies. Historical comparisons below are read-only.</Alert>}
    {data?.mode==='comparison' && <Alert severity="info">Read-only comparison. These findings do not change CRM or Apollo decisions.</Alert>}
    {data?.mode==='enforced' && <p>Flagged companies need your release before technology screening. Ownership checks use zero paid credits.</p>}
    <Stack direction="row" flexWrap="wrap" gap={1} mb={2}>
      {Object.entries(states).map(([key,label])=><Button key={key} variant={params.get('state')===key?'contained':'outlined'} onClick={()=>filter('state',params.get('state')===key?'':key)}>{label} · {data?.counts[key]||0}</Button>)}
      <Button color="warning" variant={params.has('failed')?'contained':'outlined'} onClick={()=>filter('failed',params.has('failed')?'':'1')}>Source issues · {data?.failed||0}</Button>
    </Stack>
    <form className="filters" key={params.toString()} onSubmit={e=>{
      e.preventDefault()
      const next=new URLSearchParams(params)
      new FormData(e.currentTarget).forEach((v,k)=>v?next.set(k,String(v)):next.delete(k))
      next.delete('page')
      setParams(next)
    }}>
      <input type="search" aria-label="Company or parent" name="q" placeholder="Company or parent" defaultValue={params.get('q')||''}/>
      <select name="offer" aria-label="Offer" defaultValue={params.get('offer')||''}><option value="">Both offers</option><option value="fit">Free Fit Check</option><option value="prebuilt">Prebuilt</option></select>
      <select name="relationship" aria-label="Relationship" defaultValue={params.get('relationship')||''}><option value="">All relationships</option>{['operating_control','financial_sponsor','joint_venture','conflict','unverified','disputed','control_unresolved'].map(v=><option value={v} key={v}>{words(v)}</option>)}</select>
      <select name="decision" aria-label="Decision type" defaultValue={params.get('decision')||''}><option value="">All decisions</option><option value="manual">Manual</option><option value="automatic">Automatic</option></select>
      <input type="date" name="date" aria-label="Investigation date" defaultValue={params.get('date')||''}/>
      <button>Filter</button><Link to="/screening/ownership/">Clear</Link>
    </form>
    {query.error?<LoadError error="Could not load investigations." retry={()=>void query.refetch()}/>:!data?<Loading/>:<>
    <DataTable columns={['Company','Parent under review','Relationship','Status and reason','Started']}>
      {data.rows.length?data.rows.map(r=><TableRow key={r.id}>
        <TableCell><Link to={'?'+params.toString()+'&id='+r.id}>{r.claim.name || r.claim.domain}</Link><div>{r.claim.domain}</div></TableCell>
        <TableCell>{r.claim.parent || 'Unresolved'}</TableCell><TableCell>{words(r.relationship)||'—'}</TableCell>
        <TableCell><strong>{states[r.state]}</strong><div>{r.reason}</div></TableCell><TableCell>{eventTime(r.created_at)}</TableCell>
      </TableRow>):<EmptyRow columns={5}>No matching investigations.</EmptyRow>}
    </DataTable>
    {data.page.pages>1 && <Pagination page={data.page}/>}</>}
  </section>
}
