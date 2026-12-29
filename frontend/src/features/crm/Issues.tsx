import { Alert, Button, Stack, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { crmQuery, useCrmWrite } from './api'
import { QueryStatus, RecordDrawer, WriteMessage } from './ui'
import { Evidence } from './Evidence'

type Event={id:string;kind:string;company:string;reference:string;at:string;evidence:string}
type Issue={id:string;severity:string;title:string;company:string;state:string;actual:string;owner:string;threshold:string;action:string;due:string;event?:Event;metric?:string;sample?:number;interval?:number[]|null;window?:number|null;related:Event[];history:{action:string;at:string;actor:string;note:string}[]}
export type Summary={count:number;critical:number;stale:boolean;first:Issue[];last:string|null}
const link='/crm/intelligence/?view=Issues'

export function IssueBadge({today=false}:{today?:boolean}){
  const {data,error}=useQuery({...crmQuery<Summary>('issues/summary/'),refetchInterval:60000})
  if(!data&&!error)return null
  const label=error||!data?'Issues unavailable':data.critical?data.critical+' critical':data.count+' issues'
  if(today) return data?.count||data?.stale||error?<Alert severity={data?.critical?'error':'warning'}><Link to={link}>{data?.first[0]?.title??'Check measurement health'} · {label}</Link></Alert>:null
  return <Link to={link} className="ri-badge">{label}{data?.stale?' · stale':''}</Link>
}

export function ActionList({summary}:{summary:Summary}){
  return <>
    {summary.stale&&<Alert severity="warning">Check the measurement worker. Alert results are stale or pending.</Alert>}
    {summary.first.map(i=><Link key={i.id} className="ri-line" to={link}><span>{i.title} · {i.company}</span><b className={'ri-'+i.severity}>{i.severity}</b></Link>)}
    <Link to={link}>{summary.count?'Review all '+summary.count+' actions':'No outstanding actions recorded'}</Link>
  </>
}

function IssueItem({issue:i}:{issue:Issue}){
  const [note,setNote]=useState('')
  const [until,setUntil]=useState('')
  const [answer,setAnswer]=useState(false)
  const write=useCrmWrite()
  const critical=i.severity==='critical'
  const actions=i.state==='resolved'?['reopen']:['acknowledge','start','assign',...critical?[]:['snooze','resolve']]
  return <details className="ri-item">
    <summary><b className={'ri-'+i.severity}>{i.severity}</b> · {i.title} · {i.company} · {i.state}</summary>
    <p>{i.actual} {i.threshold&&' · Expected '+i.threshold}</p>
    {i.sample!=null&&<p>{i.sample} eligible observations · {i.window?i.window+' day observation window':'Registry period'} · {i.interval?'95% interval '+i.interval.map(x=>x.toFixed(2)+'%').join(' – '):'Descriptive evidence only'}</p>}
    <p>{i.action}</p>
    <p>{i.owner} · Due {new Date(i.due).toLocaleString()}</p>
    {i.event&&<p>Reference {i.event.reference||i.event.id} · {i.event.evidence}</p>}
    {i.metric&&<Link to={'/crm/intelligence/?metric='+i.metric}>Inspect calculation and affected records</Link>}
    {i.event&&['inquiry','inbound','seller_promise','buyer_promise','evidence_request','incident'].includes(i.event.kind)&&
      <Button onClick={()=>setAnswer(true)}>Record outcome</Button>}
    {i.event&&answer&&<RecordDrawer label="Record outcome" close={()=>setAnswer(false)}><Evidence company={i.event.company} reference={i.event.reference||i.event.id} initial={i.event.kind==='incident'?'recovered':['inquiry','inbound'].includes(i.event.kind)?'response':'fulfilled'}/></RecordDrawer>}
    <Stack gap={1} my={2}>
      <TextField label="Reason or new owner" value={note} onChange={e=>setNote(e.target.value)}/>
      {!critical&&<TextField label="Snooze until" type="datetime-local" slotProps={{inputLabel:{shrink:true}}} value={until} onChange={e=>setUntil(e.target.value)}/>}
      <Stack direction="row" flexWrap="wrap" gap={1}>{actions.map(action=><Button key={action} variant="outlined" disabled={write.isPending} onClick={()=>write.mutate({path:'issues/'+i.id+'/action/',data:{key:crypto.randomUUID(),action,note,until:until?new Date(until).toISOString():''}})}>{action}</Button>)}</Stack>
      <WriteMessage error={write.error}/>
    </Stack>
    {i.history.map((x,n)=><p key={n}>{new Date(x.at).toLocaleString()} · {x.actor} · {x.action} {x.note}</p>)}
    {i.related.map(x=><p key={x.id}>{x.reference} · {x.evidence}</p>)}
  </details>
}

export function Issues(){
  const [q,setQ]=useState('')
  const [state,setState]=useState('active')
  const [page,setPage]=useState(1)
  const query=useQuery({...crmQuery<{rows:Issue[];pages:number}>('issues/?state='+state+'&page='+page+'&q='+encodeURIComponent(q)),refetchInterval:60000})
  return <>
    <Stack direction="row" gap={1} flexWrap="wrap" mb={2}>
      <TextField label="Search issues" value={q} onChange={e=>{setQ(e.target.value);setPage(1)}}/>
      {['active','snoozed','resolved'].map(s=><Button variant={s===state?'contained':'outlined'} key={s} onClick={()=>{setPage(1);setState(s)}}>{s}</Button>)}
    </Stack>
    {!query.data?<QueryStatus error={query.error} retry={()=>void query.refetch()}/>:<>
      {!query.data.rows.length&&<p>No matching issues.</p>}
      {query.data.rows.map(i=><IssueItem key={i.id} issue={i}/>)}
      {query.data.pages>1&&<><Button disabled={page===1} onClick={()=>setPage(page-1)}>Previous</Button> {page} <Button disabled={page===query.data.pages} onClick={()=>setPage(page+1)}>Next</Button></>}
    </>}
  </>
}
