import { Alert, Button, Checkbox, FormControlLabel, MenuItem, Stack, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { crmQuery, useCrmWrite } from './api'
import { QueryStatus, title, WriteMessage } from './ui'

type Catalog = {
  kinds:string[]; common:string[]; gates:Record<string,string[]>; globalKinds:string[]
  offers:Record<string,string>; types:string[]; progress:string[]; due:string[]; money:string[]
}
type Result = {preview:boolean;results:{assessment?:{passed:boolean; missing:string[];break_even?:number;savings?:number}}[]}

export function Evidence({company,deal,initial='signature',reference,config}:{company?:string;deal?:string;initial?:string;reference?:string;config?:object}) {
  const catalog=useQuery(crmQuery<Catalog>('intelligence/catalog/'))
  const [search,setSearch]=useState('')
  const [kind,setKind]=useState(initial)
  const [offer,setOffer]=useState('')
  const [error,setError]=useState('')
  const [batch,setBatch]=useState('')
  const [checked,setChecked]=useState('')
  const companies=useQuery({...crmQuery<{id:string;name:string;domain:string}[]>('intelligence/companies/?q='+encodeURIComponent(search)),enabled:!company})
  const write=useCrmWrite<Result>()
  const c=catalog.data
  if(!c) return <QueryStatus error={catalog.error} retry={()=>void catalog.refetch()}/>
  const global=c.globalKinds.includes(kind)
  const parent=['installment','credit','payment','refund','invoice','cancellation','signature_void','delivery_due','accepted_delivery'].includes(kind)
  const gates=[...c.common,...(c.gates[offer]??[])]
  const status=write.data?.results[0]?.assessment
  return <Stack gap={2} component="form" onSubmit={event=>{
    event.preventDefault()
    setError('')
    const f=new FormData(event.currentTarget)
    const value=(k:string)=>String(f.get(k)??'').trim()
    try{
      if(kind==='import'){
        write.mutate({path:'measurement-imports/',data:{csv:batch,apply:checked===batch}}, {onSuccess:r=>{setChecked(r.preview?batch:'');if(!r.preview)setBatch('')}})
        return
      }
      const data=JSON.parse(value('data')||'{}')
      for (const k of ['parent','prepaid','type','action','owner','result','outcome','reason','offer_ref','person','channel','message','sequence','destination','mailbox','domain','receiving_provider']) if(value(k)) data[k]=value(k)
      for(const k of ['spend','recurring','fee','extras','months','hours','rate','remaining_days','value']) if(value(k)) data[k]=Number(value(k))
      for(const k of ['binding','verified','human','complete']) if(value(k)) data[k]=true
      if(value('planned_end'))data.planned_end=new Date(value('planned_end')).toISOString()
      if(kind==='assessment'){
        data.gates=Object.fromEntries(gates.map(g=>[g,value(g)]))
        data.requires_evaluation=Boolean(value('evaluation'))
      }
      const occurrence=value('occurred')
      const row={kind,company:global?null:company||value('company'),deal:global?null:deal??null,
        external:value('external')||crypto.randomUUID(),reference:value('reference'),offer,
        occurred:occurrence?new Date(occurrence).toISOString():undefined,
        due:value('due')?new Date(value('due')).toISOString():null,amount:value('amount')||null,
        evidence:value('evidence'),revision:Number(value('revision')||1),reason:value('correction'),data}
      write.mutate({path:'intelligence/events/',data:{rows:[row],apply:true}})
    }catch{setError('Check the date and additional JSON fields.')}
  }}>
    <TextField select label="Evidence type" value={kind} onChange={e=>{setKind(e.target.value);write.reset();setError('')}}>
      {['import',...c.kinds.filter(k=>deal||k!=='assessment')].map(k=><MenuItem key={k} value={k}>{k==='import'?'Import CSV':title(k)}</MenuItem>)}
    </TextField>
    {kind==='import'?<>
      <p>Use stable source IDs. Each row needs kind, external, occurred, evidence and a company ID for company events. Preview up to 500 rows before applying.</p>
      <input type="file" accept=".csv" aria-label="CSV file" onChange={async e=>{const file=e.target.files?.[0];if(file){setBatch(await file.text());setChecked('')}}}/>
      <TextField multiline minRows={4} maxRows={10} label="CSV evidence" value={batch} onChange={e=>{setBatch(e.target.value);setChecked('')}}/>
    </>:<Stack gap={2} key={kind}>
      {!company&&!global&&<>
        <TextField label="Find company" value={search} onChange={e=>setSearch(e.target.value)}/>
        <TextField required select defaultValue="" label="Company" name="company">{companies.data?.map(x=><MenuItem key={x.id} value={x.id}>{x.name} · {x.domain}</MenuItem>)}</TextField>
      </>}
      {!global&&<TextField select label="Offer" required={kind==='assessment'} value={offer} onChange={e=>setOffer(e.target.value)}>
        <MenuItem value="">Use known attribution</MenuItem>{Object.entries({...c.offers,other:'Other'}).map(([k,v])=><MenuItem key={k} value={k}>{v}</MenuItem>)}
      </TextField>}
      <TextField name="occurred" type="datetime-local" label="Occurred in your timezone" helperText="Leave empty for the current workspace time." slotProps={{inputLabel:{shrink:true}}}/>
      <TextField name="reference" label={kind==='response'?'Original request reference':'Document, thread or route reference'} defaultValue={reference} required={c.money.includes(kind)||c.due.includes(kind)||parent||['response','fulfilled','inquiry','coverage','incident','recovered','paid_offer','message'].includes(kind)}/>
      {(c.due.includes(kind)||['booked','coverage'].includes(kind))&&<TextField required type="datetime-local" name="due" label={kind==='coverage'?'Valid through':'Original deadline or slot'} slotProps={{inputLabel:{shrink:true}}}/>}
      {parent&&<TextField required name="parent" label={kind==='payment'?'Installment reference':kind==='refund'?'Payment reference':'Contract reference'}/>}
      {kind==='credit'&&<TextField required name="prepaid" label="Credited Blueprint reference"/>}
      {c.money.includes(kind)&&<TextField required name="amount" label="Amount in USD" type="number" slotProps={{htmlInput:{min:0.01,step:'0.01'}}}/>}
      {['signature','paid_offer','decision','recurring'].includes(kind)&&<TextField required name="type" label="Scope" select defaultValue="">{(kind==='recurring'?['base','expansion','downgrade','cancel','reactivation']:c.types).map(x=><MenuItem key={x} value={x}>{title(x)}</MenuItem>)}</TextField>}
      {kind==='signature'&&<>
        <TextField name="offer_ref" label="Paid offer reference, if applicable"/>
        <FormControlLabel control={<Checkbox required name="binding"/>} label="I verified the signed agreement and committed fee"/>
      </>}
      {kind==='response'&&<FormControlLabel control={<Checkbox required name="human"/>} label="A human answered this specific request"/>}
      {kind==='coverage'&&<FormControlLabel control={<Checkbox name="complete"/>} label="Reconciled and complete"/>}
      {['decision','next'].includes(kind)&&<>
        <TextField name="owner" label="Responsible person" required/>
        {kind==='decision'&&<TextField name="value" label="Supported fee in USD"/>}
        <FormControlLabel control={<Checkbox name="verified"/>} label="Confirmed by buyer"/>
      </>}
      {kind==='buyer_action'&&<TextField required select name="action" defaultValue="" label="Buyer action">{c.progress.map(x=><MenuItem key={x} value={x}>{x}</MenuItem>)}</TextField>}
      {kind==='closed'&&<>
        <TextField required select name="outcome" defaultValue="" label="Outcome">{['competitor','incumbent','internal','no decision','indefinite','silence','disqualified','won'].map(x=><MenuItem key={x} value={x}>{title(x)}</MenuItem>)}</TextField>
        <TextField name="reason" label="Confirmed blocker (leave blank for silence)"/>
      </>}
      {['audit_approval','audit_rejection','premise','remit','technical','commercial','proof','review_result'].includes(kind)&&<TextField select label="Result" name="result" defaultValue="unknown">{['pass','fail','unknown'].map(x=><MenuItem key={x} value={x}>{title(x)}</MenuItem>)}</TextField>}
      {kind==='assessment'&&<>
        {gates.map(g=><TextField key={g} name={g} select label={g} defaultValue="unknown">{['pass','fail','unknown'].map(v=><MenuItem key={v} value={v}>{title(v)}</MenuItem>)}</TextField>)}
        {offer==='fit'&&['spend','recurring','fee','extras','months'].map((k,i)=><TextField key={k} name={k} label={['Annual avoidable spend','Annual operating cost','Implementation fee','Migration and overlap costs','Months until cancellation'][i]}/>)}
        <FormControlLabel control={<Checkbox name="evaluation"/>} label="Buyer evaluation required"/>
      </>}
       {['message','linkedin_start','human_reply','inquiry','booked','optout','dial'].includes(kind)&&<>
        <TextField name="person" label="Contact ID"/>
        <TextField name="channel" label="Source channel" defaultValue={['message','human_reply'].includes(kind)?'Email':''}/>
        <TextField name="sequence" label="Sequence or campaign ID"/>
        {kind==='booked'&&<TextField name="message" label="Originating message reference"/>}
        {['message','linkedin_start'].includes(kind)&&<TextField type="datetime-local" name="planned_end" label="Originally planned final step" slotProps={{inputLabel:{shrink:true}}}/>}
      </>}
      {kind==='message'&&<>
        <TextField name="mailbox" label="Sending mailbox"/>
        <TextField name="domain" label="Sending domain"/>
        <TextField name="receiving_provider" label="Receiving provider if verified"/>
      </>}
      {kind==='gmail'&&<TextField required name="rate" label="Reported Gmail spam percentage"/>}
      {kind==='cost'&&<TextField name="hours" label="Selling hours"/>}
      {kind==='notice'&&<TextField name="remaining_days" label="Days of work required before notice"/>}
      <TextField name="evidence" label="Evidence or source note" required multiline/>
      <details open={kind==='settings'}><summary>{kind==='settings'?'Planning assumptions':'Source, corrections and optional fields'}</summary>
        <Stack gap={2} mt={2}>
          <TextField name="external" label="Stable source ID"/>
          <TextField name="revision" label="Revision" type="number" defaultValue="1"/>
          <TextField name="correction" label="Correction reason"/>
          <TextField name="data" multiline minRows={3} label="Additional fields (JSON)" defaultValue={kind==='settings'?JSON.stringify(config??{},null,2):'{}'}/>
        </Stack>
      </details>
    </Stack>}
    {error&&<Alert severity="error">{error}</Alert>}
    <WriteMessage error={write.error} ok={write.data?(write.data.preview?'Validated ':'Saved ')+write.data.results.length+' records':undefined}/>
    {status&&<Alert severity={status.passed?'success':'warning'}>{status.passed?'Qualified':status.missing.join(', ')} {status.savings!==undefined&&' · Three-year savings $'+status.savings+' · Break-even '+(status.break_even??'unknown')+' months'}</Alert>}
    <Button type="submit" disabled={write.isPending||(kind==='import'&&!batch)}>{kind==='import'?(checked===batch?'Apply verified rows':'Preview import'):'Save evidence'}</Button>
  </Stack>
}
