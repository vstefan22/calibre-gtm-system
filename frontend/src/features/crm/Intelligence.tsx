import { Alert, Button, LinearProgress, MenuItem, Stack, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { crmQuery,useCrmWrite } from './api'
import { QueryStatus,RecordDrawer,title,WriteMessage } from './ui'
import { ActionList,Issues } from './Issues'
import type { Summary } from './Issues'
import { Audits } from './Audits'
import { Planning } from './Planning'
import { Evidence } from './Evidence'
import './intelligence.css'

type Entry={kind:string;id:string;company:string;at:string;evidence:string;amount:string;reference:string;data:Record<string,unknown>}
type Metric={id:string;metric:string;definition:string;section:string;value:number|null;grade:string;confidence:string;window:number|null;windows:number[];diagnose:string;gaps:string[];counts:Record<string,number>;top:number;bottom:number;interval:number[]|null;red_when:string;red_boundary_pct:number;green_when:string;green_boundary_pct:number;minimum_denominator:number;review:string;basis:string;version:string}
type Pair={days:number;current:{n:number;wins:number};previous:{n:number;wins:number};standardized:number|null}
type Detail=Metric&{lifetime:number;settled_due?:number;comparisons?:Pair[];pages:number;page:number;total:number;rows:{name:string;status:string;entry:Entry;outcome:Entry|null;reason:string;deadline:string|null}[];breakdown:Record<string,{mature:number;success:number;other:number}>;timing?:{median:number;p75:number;p90:number}}
type Scenario={probability:number;expected_clients:number;required:number|null;pace:number|null;remaining_days:number;unknown:number;pipeline:number|null;future:number;assumptions:{p:number;cycle:number;win:number};changes:{name:string;lift:number;contribution:number;hours:number;clients:number;bookings:number}[]}
type Data={as_of:string;issues:Summary;config:Record<string,unknown>;metrics:Metric[];investigations:Metric[];gaps:string[];waiting:number;unanswered_day:number;feeds:Record<string,boolean>;losses:Record<string,number>
  responses:{name:string;ref:string;answered:boolean;elapsed:number;staffed:number}[]
  diagnostics:{label:string;dimension:string;counts:Record<string,number>}[]
  plan:{mode:string;day:number;remaining:number;signatures:number;expired:boolean;attempted:number;actual_pace:number|null;first?:Entry;scenarios:Record<string,Scenario>;active:{company:string;name:string;stage:string;age:number;due:string}[];excluded:{name:string;reason:string}[]}
  funnel:Record<string,{events:number;units:number;people:number;unidentified:number}>
  finance:{recurring:number|null;expansion:number;first_payment:Entry|null;first_delivery:Entry|null;first_50k:Entry|null;booked:number;collected:number;outstanding:number;annual:number;target:number;refunds:number;cost:number;contribution:number|null;delivery_cost:number;invoiced:number;cancellations:number}}
const views=['Overview','Issues','Funnel','Acquisition','Opportunities','Financials','Measurement health']
const pct=(v:number|null)=>v==null?'—':Number(v.toFixed(3))+'%'
const cash=(v:number|null)=>v==null?'Unknown':Number(v).toLocaleString('en-US',{style:'currency',currency:'USD'})
const date=(v:string)=>new Date(v).toLocaleDateString()
const value=(m:Metric)=>m.grade==='small sample'? (m.id==='P6'?'Limited history':m.top+' / '+m.bottom):m.id==='P6'?(m.value==null?'—':m.value.toFixed(1)+' days'):pct(m.value)
function EntryRow({entry:e}:{entry:Entry}){
  return <details><summary>{date(e.at)} · {title(e.kind)} · {e.reference||e.evidence||e.id}</summary>
    <p>{e.evidence} · {e.company}</p>
    <pre>{JSON.stringify(e,null,2)}</pre>
  </details>
}
function History({kind=''}:{kind?:string}){
  const [page,setPage]=useState(1)
  const query=useQuery(crmQuery<{rows:Entry[];pages:number}>('intelligence/events/?kind='+kind+'&page='+page))
  return <details className="ri-item"><summary>Source records</summary>
    {!query.data?<QueryStatus error={query.error} retry={()=>void query.refetch()}/>:<>
      {query.data.rows.map(e=><EntryRow key={e.id+e.kind} entry={e}/>)}
      {!query.data.rows.length&&<p>No evidence recorded.</p>}
      <Button variant="text" disabled={page===1} onClick={()=>setPage(page-1)}>Previous</Button> {page} / {query.data.pages} <Button variant="text" disabled={page>=query.data.pages} onClick={()=>setPage(page+1)}>Next</Button>
    </>}
  </details>
}

function Drill({id}:{id:string}){
  const [filters,set]=useState(new URLSearchParams())
  const query=useQuery(crmQuery<Detail>('intelligence/metrics/'+id+'/?'+filters))
  const m=query.data
  const update=(key:string,v:string)=>{
    const next=new URLSearchParams(filters)
    next.delete('page')
    if(v)next.set(key,v)
    else next.delete(key)
    set(next)
  }
  const group=filters.get('group')||'offer'
  return <>
    <Stack gap={1.5} mb={2} direction="row" flexWrap="wrap">
      {['start','end'].map(k=><TextField key={k} label={title(k)} type="date" value={filters.get(k)??''} onChange={e=>update(k,e.target.value)} slotProps={{inputLabel:{shrink:true}}}/>)}
      <TextField select label="Compare" value={group} onChange={e=>update('group',e.target.value)}>
        {'offer campaign experiment role industry channel country size spend technology mailbox domain receiving_provider variant number local_hour opener attempt_number source'.split(' ').map(k=><MenuItem key={k} value={k}>{title(k)}</MenuItem>)}
      </TextField>
      <Button variant="text" onClick={()=>set(new URLSearchParams())}>Clear filters</Button>
    </Stack>
    {!m?<QueryStatus error={query.error} retry={()=>void query.refetch()}/>:<>
      <p>{m.definition}</p>
      <h3>{value(m)} · {m.grade} · {m.confidence}</h3>
      <p>{m.top??'—'} / {m.bottom??'—'} · Review {m.minimum_denominator??m.review} · Basis {m.basis} · {m.version}</p>
      {!!m.window&&<p>Lifetime outcomes to date · {m.lifetime} including {m.counts.late??0} late · {m.counts.immature??0} entries still maturing</p>}
      {m.settled_due!=null&&<p>First payments collected including late settlements · {m.settled_due} / {m.bottom} due</p>}
      {m.interval&&<p>95% interval {m.interval.map(pct).join(' – ')}</p>}
      {m.red_when&&(!m.window||m.windows[0]===m.window)&&<p>Critical {m.red_when} {m.red_boundary_pct}% · Good {m.green_when} {m.green_boundary_pct}%</p>}
      {m.gaps.map(g=><Alert key={g} severity="warning">{g}</Alert>)}
      <p>{m.diagnose}</p>
      {m.timing&&<p>Completed in days · Median {m.timing.median.toFixed(1)} · P75 {m.timing.p75.toFixed(1)} · P90 {m.timing.p90.toFixed(1)}</p>}
      <Stack direction="row" flexWrap="wrap" gap={1}>{m.windows.map(w=><Button key={w} variant={m.window===w?'contained':'outlined'} onClick={()=>update('window',String(w))}>{w} days</Button>)}</Stack>
      {m.comparisons&&<details className="ri-item"><summary>Comparable mature cohorts</summary>{m.comparisons.map(c=><p key={c.days}>{c.days} days · {c.current.wins}/{c.current.n} vs prior {c.previous.wins}/{c.previous.n} · Prior offer mix {pct(c.standardized)}</p>)}<small>Exploratory only. Comparison adjusted for offer mix requires 20 records per offer in both periods.</small></details>}
      <h3>Evidence by {title(group)}</h3>
      {Object.entries(m.breakdown).map(([label,b])=><div className="ri-line" key={label}><Button variant="text" onClick={()=>update(group,label)}>{label}</Button><span>{b.success} / {b.mature} · {b.other} other</span></div>)}
      <Stack direction="row" flexWrap="wrap">{Object.entries(m.counts).map(([key,num])=><Button key={key} variant={filters.get('status')===key?'contained':'text'} onClick={()=>update('status',filters.get('status')===key?'':key)}>{num} {key}</Button>)}</Stack>
      {m.rows.map(r=><section key={r.entry.id} className="ri-item">
        <b>{r.name} · {r.status}</b> {r.reason} {r.deadline&&' · Due '+date(r.deadline)}
        <EntryRow entry={r.entry}/>{r.outcome&&<EntryRow entry={r.outcome}/>}
      </section>)}
      {m.pages>1&&<><Button disabled={m.page===1} onClick={()=>update('page',String(m.page-1))}>Previous</Button> {m.page} / {m.pages} <Button disabled={m.page>=m.pages} onClick={()=>update('page',String(m.page+1))}>Next</Button></>}
    </>}
  </>
}

function Forecast({data}:{data:Data}){
  const write=useCrmWrite()
  const p=data.plan
  return <>
    <div className="ri-line"><h3>Acquisition pace</h3><Button variant="outlined" onClick={()=>write.mutate({path:'goals/',data:{apply:true,rows:[{kind:'settings',external:crypto.randomUUID(),evidence:'Operator objective selection',data:{mode:p.mode==='growth'?'first':'growth'}}]}})}>Switch to {p.mode==='growth'?'first client':'profitable growth'}</Button></div>
    <WriteMessage error={write.error}/>
    <p>{p.attempted} new outbound companies · {p.actual_pace?.toFixed(1)??'—'} per elapsed working day · {p.active.length} with supported decisions</p>
    {!Object.keys(p.scenarios).length&&<p>Forecast unavailable. Set first-client probabilities and sales-cycle assumptions in Planning.</p>}
    {Object.entries(p.scenarios).map(([name,s])=><details key={name} className="ri-item" open={name==='base'}>
      <summary>{title(name)} · {Math.round(s.probability*100)}% modeled chance · {s.expected_clients.toFixed(1)} expected additional customers</summary>
      <p>Uncalibrated independent model · {s.unknown} without probabilities · {s.remaining_days} acquisition days · {s.required??'Unknown'} new companies required · {s.pace??'Unavailable'} per day</p>
      <p>{pct(s.assumptions.p*100)} future conversion · {pct(s.assumptions.win*100)} qualified conversion · {s.assumptions.cycle} working days · {s.future} future companies · {cash(s.pipeline)} expected existing bookings</p>
      {s.changes.map(x=><p key={x.name}>{x.name} · {pct(x.lift*100)} probability gain · {x.clients.toFixed(2)} additional clients · {cash(x.bookings)} fees · {cash(x.contribution)} contribution · {x.hours} hours</p>)}
    </details>)}
    <details className="ri-item"><summary>Forecast evidence · {p.excluded.length} excluded</summary>
      {p.active.map(x=><p key={x.company}>{x.name} · {title(x.stage)} for {x.age} days · Decision {date(x.due)}</p>)}
      {p.excluded.map((x,i)=><p key={i}>{x.name} · {x.reason}</p>)}
    </details>
  </>
}

function Overview({data:d}:{data:Data}){
  const p=d.plan,f=d.finance
  return <>
    <section className="ri-sprint">
      <div className="ri-line"><h2>{p.first?'First paid client signed '+date(p.first.at):p.expired?'Sprint ended without a paid signature':'First paid signature pending'}</h2><b>Day {p.day} / 100</b></div>
      <LinearProgress variant="determinate" value={p.day}/>
      <div className="ri-line"><span>3 Jan – 21 May 2027</span><span>{p.remaining} working days including today</span></div>
      <p>First collection {f.first_payment?date(f.first_payment.at):'pending'} · First delivery {f.first_delivery?date(f.first_delivery.at):'pending'} · $50k implementation {f.first_50k?date(f.first_50k.at):'pending'}</p>
    </section>
    <div className="ri-grid">
      <div><h3>Immediate attention</h3><ActionList summary={d.issues}/><p>{d.waiting} unanswered · {d.unanswered_day} over 24 hours</p></div>
      <div><h3>Live funnel</h3>{['attempt','interest','held','qualified','paid_offer','first_paid'].map(k=><div key={k} className="ri-line"><span>{title(k)}</span><b>{d.funnel[k].units}</b></div>)}<small>Distinct companies by observed stage, all history. Stages can be skipped.</small></div>
    </div>
    <Forecast data={d}/>
    <h3>Investigate first</h3>
    {d.investigations.slice(0,3).map(m=><p key={m.id}><Link to={'?metric='+m.id}>{m.metric} · {value(m)} · {m.confidence}</Link> — {m.diagnose}</p>)}
    {!d.investigations.length&&<p>No aggregate threshold breach established. Check unresolved buyers and incomplete evidence.</p>}
    <div className="ri-line"><b>Signed {cash(f.booked)}</b><b>Collected {cash(f.collected)}</b><b>Outstanding {cash(f.outstanding)}</b></div>
    <Link to="?view=Measurement+health">{d.gaps.length} evidence gaps · {Object.values(d.feeds).filter(x=>!x).length} sources without verified coverage</Link>
  </>
}

export function Intelligence(){
  const [params,set]=useSearchParams()
  const view=params.get('view')??'Overview'
  const id=params.get('metric')
  const [entry,show]=useState('')
  const query=useQuery({...crmQuery<Data>('intelligence/overview/'),refetchInterval:60000})
  const write=useCrmWrite()
  const d=query.data
  const choose=(id:string)=>{const next=new URLSearchParams(params);if(id)next.set('metric',id);else next.delete('metric');set(next)}
  if(!d)return <QueryStatus error={query.error} retry={()=>void query.refetch()}/>
  const f=d.finance
  const groups:Record<string,string>={Funnel:'FP',Acquisition:'AECR',Opportunities:'QDB',Financials:'V'}
  const rows=d.metrics.filter(x=>groups[view]?.includes(x.id[0]))
  return <div className="ri">
    <Stack direction="row" gap={1} flexWrap="wrap" mb={2}>
      {views.map(v=><Button key={v} variant={view===v?'contained':'text'} onClick={()=>set({view:v})}>{v}</Button>)}
    </Stack>
    <div className="ri-line"><small>As of {new Date(d.as_of).toLocaleString()} · {d.plan.mode==='first'?'First paying client':'Profitable growth'}</small>
      <Stack direction="row" flexWrap="wrap" gap={1}>
        <Button variant="text" disabled={write.isPending} onClick={()=>write.mutate({path:'intelligence/refresh/',data:{}})}>Reconcile</Button>
        <Button variant="outlined" onClick={()=>show('settings')}>Planning</Button>
        <Button onClick={()=>show('signature')}>Record evidence</Button>
      </Stack>
    </div>
    <WriteMessage error={write.error||query.error}/>
    {view==='Overview'&&<Overview data={d}/>}
    {view==='Issues'&&<Issues/>}
    {view==='Measurement health'&&<>
      {Object.entries(d.feeds).map(([k,v])=><div className="ri-line" key={k}><span>{title(k)}</span><b>{v?'Reconciled':'Coverage unknown'}</b></div>)}
      {d.gaps.map((x,i)=><p key={i}>{x}</p>)}<History/>
    </>}
    {view==='Acquisition'&&<Audits/>}
    {view==='Acquisition'&&<details className="ri-item" open><summary>Activity and distinct companies</summary>{Object.entries(d.funnel).map(([k,v])=><div className="ri-line" key={k}><span>{title(k)}</span><span>{v.events} events · {v.units} companies{k==='attempt'&&<> · {v.people} identified people · {v.unidentified} attempts without person IDs</>}</span></div>)}</details>}
    {view==='Acquisition'&&<>
      <details className="ri-item"><summary>Mailbox and calling evidence</summary>
        {d.diagnostics.map(row=><p key={row.dimension+row.label}><b>{row.dimension} · {row.label}</b><br/>{Object.entries(row.counts).map(([k,v])=>v+' '+title(k)).join(' · ')}</p>)}
        <p>Counts reflect observed events only. Missing transport evidence and recipient inbox placement remain unknown.</p>
      </details>
      <details className="ri-item"><summary>Recent human response times</summary>{d.responses.map((x,i)=><p key={i}>{x.name} · {x.answered?'Answered':'Waiting'} · {x.elapsed} minutes elapsed · {x.staffed} staffed minutes</p>)}</details>
    </>}
    {view==='Financials'&&<>
      <h3>2027 implementation bookings · {cash(f.annual)} of {cash(f.target)}</h3>
      <p>Expansion included in bookings {cash(f.expansion)} · Recorded monthly recurring run rate {cash(f.recurring)}</p>
      <p>Invoiced {cash(f.invoiced)} · Received {cash(f.collected)} · Refunds {cash(f.refunds)} · {f.cancellations} cancellations</p>
      <p>Acquisition {cash(f.cost)} · Delivery {cash(f.delivery_cost)} · Contribution {cash(f.contribution)}</p>
      <History kind="signature,invoice,installment,payment,credit,refund,cancellation,cost,delivery_cost,recurring"/>
    </>}
    {view==='Opportunities'&&<><h3>Commercial outcomes</h3>{Object.entries(d.losses).map(([k,v])=><p key={k}>{k} · {v}</p>)}<History kind="closed,assessment,buyer_action,buyer_promise,seller_promise,decision"/></>}
    {rows.map((m,i)=><div key={m.id}>{rows[i-1]?.section!==m.section&&<h3>{m.section}</h3>}
      <button className="ri-metric" onClick={()=>choose(m.id)}><span>{m.id} · {m.metric}</span><span>{value(m)}</span><span className={'ri-'+m.grade}>{m.grade}</span></button></div>)}
    {id&&<RecordDrawer label={d.metrics.find(x=>x.id===id)?.metric??id} close={()=>choose('')}><Drill key={id} id={id}/></RecordDrawer>}
    {entry&&<RecordDrawer label={entry==='settings'?'Planning assumptions':'Commercial evidence'} close={()=>show('')}>{entry==='settings'?<Planning config={d.config}/>:<Evidence initial={entry} config={d.config}/>}</RecordDrawer>}
  </div>
}
