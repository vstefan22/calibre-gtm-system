import { useState } from 'react'
import { OfferReview } from '../screening/OfferReview'
import { TableCell, TableRow } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { request, messageFor } from '../../shared/http'
import { DataTable, EmptyRow, eventTime, Loading, LoadError, Pagination } from '../../shared/ui'
import type { Page } from '../../shared/types'

const tabs: Record<string,string> = {
  runs:'Runs', 'discovery-batches':'Apollo batches', companies:'Inventory',
  'verification-batches':'TheirStack batches', synchronization:'Apollo sync',
  'sync-batches':'Sync batches', 'provider-requests':'API and credits',
}
type Entry = {
  id:string; decision_id?:string; name?:string; domain?:string; day?:string; number?:number; offer?:string; at?:string; created_at:string
  request_id?:string; sync_batch?:string; run?:string; run_id?:string; discovery?:string; position?:number; state?:string; status?:string; outcome?:string
  reason?:string; sync?:string; sync_state?:string; sync_version?:number; sync_error?:string; problem?:string; kind?:string; operation?:string
  next_sync?:string; synced_at?:string; sync_attempts?:number
  provider_credits?:number; estimated_credits?:number; reserved?:number; size?:number; members?:Entry[]
  capture?:{status:number; captured_at:string; filters:unknown; truncated:boolean; redacted:boolean} | null
  attempts?:{request_id:string;position:number;outcome:string;created_at:string}[]
  synchronization?:{batch_id:string;outcome:string;created_at:string}[]
  batches?:string[]; pages?:string[]; sources?:string[]; completed_at?:string; cancelled_at?:string
  signals?:Record<string,{status:string}>
}
const display = (s?:string) => s?.replaceAll('_',' ') || '—'
const offer = (s?:string) => s === 'fit' ? 'Free Fit Check' : s === 'prebuilt' ? 'Prebuilt' : ''
function refLink(section:string,id?:string,label?:string) {
  return id ? <Link to={'?ledger='+section+'&id='+id}>{label || id.slice(0,8)}</Link> : '—'
}
function title(row:Entry) {
  return row.name || (row.day ? row.day+' / run '+row.number : row.id.slice(0,8))
}
function outcome(row:Entry) {
  return row.cancelled_at ? 'Cancelled' : display(row.sync_state || row.outcome || row.state || (row.completed_at ? 'Complete' : ''))
}
function Detail({row,section}:{row:Entry;section:string}) {
  const client=useQueryClient()
  const [notice,setNotice]=useState('')
  const reconcile=useMutation({
    mutationFn:()=>request<{state:string},object>('/api/saas-intake/synchronization/'+row.id+'/reconcile/',{
      method:'POST',data:{version:row.sync_version,key:crypto.randomUUID()},
    }),
    onSuccess:()=>void client.invalidateQueries({queryKey:['company-intake']}),
  })
  const {members,capture,...metadata}=row
  return <>
    <p><Link to={'?ledger='+section}>All {tabs[section].toLowerCase()}</Link></p>
    <h3>{title(row)} · {outcome(row)}</h3>
    <p>{offer(row.offer)} {row.reason || row.sync_error || row.problem}</p>
    {(row.run || row.run_id) && <p>Screening run {refLink('runs',row.run || row.run_id)}</p>}
    {row.request_id && <p>Provider receipt {refLink('provider-requests',row.request_id)}</p>}
    {row.sync_batch && <p>Sync batch {refLink('sync-batches',row.sync_batch)}</p>}
    {section==='runs' && <p><Link to={'?ledger=companies&run='+row.id}>Inventory for this run</Link></p>}
    {row.discovery && <p>Discovered in {refLink('discovery-batches',row.discovery)} · position {row.position}</p>}
    {row.pages?.map(id=><p key={id}>Apollo batch {refLink('discovery-batches',id)}</p>)}
    {row.batches?.map(id=><p key={id}>TheirStack batch {refLink('verification-batches',id)}</p>)}
    {section==='synchronization' && row.sync_state!=='not_applicable' && <>
      {row.next_sync && <p>Next membership check: {eventTime(row.next_sync)}</p>}
      {row.synced_at && <p>Last confirmed: {eventTime(row.synced_at)}</p>}
      {row.sync_state==='blocked' && <p role="alert">Automatic retries stopped. Review the list before reconciling.</p>}
      <button type="button" disabled={reconcile.isPending || row.sync_state==='dispatching'} onClick={()=>reconcile.mutate()}>Reconcile Apollo membership</button>
      {reconcile.isSuccess && <p role="status">Membership check queued.</p>}
      {reconcile.error && <p role="alert">{messageFor(reconcile.error,'Reconciliation failed.')}</p>}
    </>}
    {notice && <p role="status">{notice}</p>}
    {section==='companies' && row.status==='review' && row.sync!=='not_applicable' && row.decision_id && !notice &&
      <OfferReview name={title(row)} decisionId={row.decision_id} version={row.sync_version} onSaved={setNotice}/>}
    {row.sources?.map(id=><p key={id}>Company {refLink('companies',id)}</p>)}
    {row.attempts?.length===0 && row.status && <p>No linked verification batch. Earlier records may predate batch tracking.</p>}
    {row.attempts?.map(a=><p key={a.request_id}>{eventTime(a.created_at)} · TheirStack {refLink('verification-batches',a.request_id)} · member {a.position} · {display(a.outcome)}</p>)}
    {row.synchronization?.map(a=><p key={a.batch_id}>{eventTime(a.created_at)} · Apollo sync {refLink('sync-batches',a.batch_id)} · {display(a.outcome)}</p>)}
    {row.status && <p>Decision: {display(row.status)} · Apollo: {display(row.sync || row.sync_state)}</p>}
    {section==='verification-batches' && <p>{members?.length || 0} submitted · {members?.filter(m=>m.state==='no_match').length || 0} unmatched · {row.provider_credits ?? row.estimated_credits ?? 'Unknown'} {row.provider_credits == null ? 'estimated' : 'reported'} credits</p>}
    {section==='verification-batches' && (capture ? <>
      <p>HTTP {capture.status} · {eventTime(capture.captured_at)} ·{' '}
        <a href={'/api/saas-intake/verification-batches/'+row.id+'/?raw=1'} target="_blank" rel="noopener noreferrer">
          View raw TheirStack response
        </a>
        {capture.truncated && <strong> · Truncated at 16 MiB</strong>}
        {capture.redacted && <strong> · API key redacted</strong>}
      </p>
      <details><summary>Submitted TheirStack filters</summary>
        <pre style={{overflow:'auto'}}>{JSON.stringify(capture.filters,null,2)}</pre>
      </details>
    </> : <p>No raw TheirStack response saved for this batch.</p>)}
    {members && <DataTable columns={['Company','Apollo batch','Salesforce','Monday.com','Result','Decision']}>
      {members.length ? members.map((m,i)=><TableRow key={m.id || i}>
        <TableCell>{m.position || i+1}. {m.id ? refLink('companies',m.id,m.name) : m.name}</TableCell>
        <TableCell>{refLink('discovery-batches',m.discovery)}</TableCell>
        <TableCell>{display(m.signals?.salesforce?.status)}</TableCell>
        <TableCell>{display(m.signals?.monday?.status)}</TableCell>
        <TableCell>{outcome(m)}<div>{m.reason}</div></TableCell><TableCell>{display(m.status)}</TableCell>
      </TableRow>) : <EmptyRow columns={6}>{row.outcome==='legacy' ? 'Legacy batch membership unknown.' : 'No records in this batch.'}</EmptyRow>}
    </DataTable>}
    <details><summary>Evidence and identifiers</summary><pre style={{overflow:'auto'}}>{JSON.stringify(metadata,null,2)}</pre></details>
  </>
}

export function Ledger() {
  const [params,setParams]=useSearchParams()
  const section=params.get('ledger') || ''
  const id=params.get('id')
  const valid=Object.hasOwn(tabs,section) && (!id || /^[a-f0-9-]{36}$/.test(id))
  const query=useQuery({
    queryKey:['company-intake','ledger',params.toString()],
    enabled:valid,
    refetchInterval:section==='synchronization'?30000:false,
    queryFn:({signal})=>request<Entry | {rows:Entry[];page:Page}>('/api/saas-intake/'+section+'/'+(id?id+'/':'?'+params.toString()),{signal}),
  })
  const data=query.data
  return <section aria-label="Screening history">
    <h2>Screening history</h2>
    <nav className="filters" aria-label="Screening records"><Link to="?ledger=companies&status=review">Needs more info</Link><Link to="?ledger=companies&state=held">Held</Link>{Object.entries(tabs).map(([key,name])=>
      <Link key={key} aria-current={section===key?'page':undefined} to={'?ledger='+key}>{name}</Link>)}</nav>
    {valid && !id && ['companies','synchronization'].includes(section) && <form key={params.toString()} className="filters" onSubmit={e=>{
      e.preventDefault()
      const next=new URLSearchParams({ledger:section})
      if(params.get('run'))next.set('run',String(params.get('run')))
      new FormData(e.currentTarget).forEach((v,k)=>{if(v)next.set(k,String(v))})
      setParams(next)
    }}>
      <input aria-label="Company or domain" name="q" placeholder="Company or domain" defaultValue={params.get('q') || ''}/>
      {section==='companies' && <>
        <select aria-label="Offer" name="offer" defaultValue={params.get('offer') || ''}><option value="">Both offers</option><option value="fit">Free Fit Check</option><option value="prebuilt">Prebuilt</option></select>
        <select aria-label="Decision" name="status" defaultValue={params.get('status') || ''}><option value="">All decisions</option><option value="qualified">Qualified</option><option value="rejected">Rejected</option><option value="review">Needs more info</option></select>
      </>}
      <select aria-label="Processing state" name="state" defaultValue={params.get('state') || ''}><option value="">All states</option>
        {(section==='companies'?['waiting','verification_pending','verified_pending_decision','screened','routed','held','excluded']:['pending','dispatching','confirmed','blocked','unverified','verification_pending','uncertain']).map(s=><option key={s} value={s}>{display(s)}</option>)}</select>
      <button type="submit">Filter</button><Link to={'?ledger='+section}>Clear filters</Link>
    </form>}
    {valid && (query.error ? <LoadError error={messageFor(query.error,'Could not load screening history.')} retry={()=>void query.refetch()}/> :
      !data ? <Loading/> : !('rows' in data) ? <Detail key={data.id} row={data} section={section}/> : <>
        <DataTable columns={['Record','When','Offer or request','State','Details']}>
          {data.rows.length ? data.rows.map(r=><TableRow key={r.id}>
            <TableCell>{refLink(section,r.id,title(r))}<div>{r.domain}</div></TableCell>
            <TableCell>{eventTime(r.at || r.created_at)}</TableCell>
            <TableCell>{offer(r.offer) || display(r.operation || r.kind)}</TableCell>
            <TableCell>{outcome(r)}<div>{r.status && display(r.status)}</div></TableCell>
            <TableCell>{r.reason || r.sync_error || r.problem || (r.size != null && r.size>0 ? r.size+' companies' : '')}
              {r.kind && <div>{r.provider_credits ?? r.estimated_credits ?? 'Unknown'} {r.provider_credits == null?'estimated':'reported'} credits</div>}
              {r.discovery && <> Apollo {refLink('discovery-batches',r.discovery)}</>}</TableCell>
          </TableRow>) : <EmptyRow columns={5}>No matching records.</EmptyRow>}
        </DataTable><Pagination page={data.page}/>
      </>)}
  </section>
}
