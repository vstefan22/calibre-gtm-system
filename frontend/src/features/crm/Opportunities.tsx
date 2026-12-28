import { Evidence } from './Evidence'
import { Button, MenuItem, Stack, TableCell, TableRow, TextField, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { DataTable, EmptyRow, Pagination } from '../../shared/ui'
import { crmList, crmQuery, useCrmWrite } from './api'
import { SourceEvidence } from './Main'
import type { Deal, DealDetail } from './types'
import { display, Facts, Filters, QueryStatus, RecordDrawer, TextForm, title, WriteMessage } from './ui'

const milestones = ['fit_offered','fit_accepted','fit_completed','assessment_offered','assessment_sold','proposal_sent','decision','won','lost']
const editFields = ['company_label','campaign','test','buyer_role','variant','stage','next_action','next_action_date',
  'discovery_date','champion','economic_buyer','current_spend','avoidable_spend','feasibility','renewal_date','users',
  'integrations','problem','pain','qualified_date','fit_offered_date','fit_accepted_date','fit_completed_date',
  'assessment_offered_date','assessment_sold_date','proposal_date','decision_date','proposed_value','contracted_revenue',
  'alternative','lost_reason','cash_collected','risk_notes']

export function Opportunities() {
  const {search} = useLocation()
  const [params,setParams] = useSearchParams()
  const deals = useQuery(crmList<Deal>('opportunities',search))
  function select(id: string) {
    const next = new URLSearchParams(params)
    if (id) next.set('deal',id)
    else next.delete('deal')
    setParams(next)
  }
  return <>
    <Filters names={['q','campaign','experiment','role','stage']}/>
    {!deals.data ? <QueryStatus error={deals.error} retry={() => void deals.refetch()}/> : <>
      <DataTable columns={['Company','Offer','Experiment','Stage','Champion','Economic buyer','Last milestone','Next action','Due','Proposed','Contracted','Cash collected']}>
        {deals.data.rows.length ? deals.data.rows.map(deal => <TableRow key={deal.id}>
          <TableCell><Button variant="text" onClick={() => select(deal.id)}>{deal.company_label}</Button></TableCell>
          {['campaign','test','stage','champion','economic_buyer','last_milestone','next_action','next_action_date','proposed_value','contracted_revenue','cash_collected'].map(field =>
            <TableCell key={field}>{display(deal[field])}</TableCell>)}
        </TableRow>) : <EmptyRow columns={12}>No matching opportunities. Convert a lead in Main CRM to open one.</EmptyRow>}
      </DataTable><Pagination page={deals.data.page}/>
    </>}
    {params.get('deal') && <DealPanel key={params.get('deal')} id={params.get('deal')!} close={() => select('')}/>}
  </>
}

function DealPanel({id,close}:{id:string;close:()=>void}) {
  const data = useQuery(crmQuery<DealDetail>(`opportunities/${id}/`))
  const write = useCrmWrite<{notice?: string}>()
  const [edit,setEdit] = useState(false)
  const [correct,setCorrect] = useState(false)
  const deal = data.data
  return <RecordDrawer label={deal?.company_label ?? 'Opportunity'} close={close}>
    {!deal ? <QueryStatus error={data.error} retry={() => void data.refetch()}/> : <>
      <Stack direction="row" gap={1} mb={2}>
        <Button variant="outlined" onClick={() => setEdit(!edit)}>Edit details</Button>
        <Button variant="outlined" onClick={() => setCorrect(!correct)}>Correct milestone</Button>
      </Stack>
      {deal.company&&<details className="ri-item"><summary>Qualification and commercial evidence</summary><Evidence company={String(deal.company)} deal={id} initial="assessment"/></details>}
      <Facts data={deal} omit={['id','company','legacy_slot','created_at']}/>
      {edit && <TextForm fields={editFields} values={deal} required={["company_label"]} pending={write.isPending}
        submit={changes => write.mutate({path:`opportunities/${id}/`,data:{key:crypto.randomUUID(),changes}},
          {onSuccess:()=>setEdit(false)})}/>}
      {correct && <Stack component="form" gap={1} my={2} onSubmit={event => {
        event.preventDefault()
        if (write.isPending) return
        const data = new FormData(event.currentTarget)
        write.mutate({path:`opportunities/${id}/`,data:{key:crypto.randomUUID(),notes:data.get('notes'),
          changes:{milestone:data.get('milestone'),date:data.get('date') || null}}},{onSuccess:()=>setCorrect(false)})
      }}>
        <TextField select name="milestone" label="Milestone to correct" defaultValue="qualified_date">
          {['qualified_date','fit_offered_date','fit_accepted_date','fit_completed_date','assessment_offered_date',
            'assessment_sold_date','proposal_date','decision_date'].map(field=><MenuItem key={field} value={field}>{title(field)}</MenuItem>)}
        </TextField>
        <TextField name="date" label="Corrected date" type="date" slotProps={{inputLabel:{shrink:true}}}/>
        <TextField name="notes" label="Correction reason" required/>
        <Button type="submit" disabled={write.isPending}>Save audited correction</Button>
      </Stack>}
      <Stack component="form" gap={1} my={2} onSubmit={event => {
        event.preventDefault()
        if (write.isPending) return
        const data = Object.fromEntries(new FormData(event.currentTarget).entries())
        write.mutate({path:`opportunities/${id}/action/`,data:{key:crypto.randomUUID(),...data}})
      }}>
        <TextField select name="action" label="Milestone" defaultValue="fit_offered">
          {milestones.map(value => <MenuItem key={value} value={value}>{title(value)}</MenuItem>)}
        </TextField>
        <TextField name="notes" label="Notes / lost reason" multiline/>
        <Button type="submit" disabled={write.isPending}>Record milestone</Button>
      </Stack>
      <WriteMessage error={write.error} ok={write.isSuccess ? write.data?.notice || 'Opportunity updated.' : undefined}/>
      <Typography variant="h6" mt={2}>Next actions</Typography>
      {deal.next_action && <p>{deal.next_action} · {display(deal.next_action_date)}</p>}
      {!deal.next_action && (deal.next_actions.length ? deal.next_actions.map((item,index)=><div key={index}>{item.next_action} · {display(item.next_action_date)}</div>) : <p>No recorded next action.</p>)}
      <Typography variant="h6" mt={2}>Milestone audit</Typography>
      {deal.history.map(event => <div key={event.id}>{event.date} · {event.kind} · {event.detail} · {event.notes}</div>)}
      <Link to={`/crm/activity/?q=${encodeURIComponent(deal.company_label)}`}>Open Activity Log</Link>
      <SourceEvidence id={id}/>
    </>}
  </RecordDrawer>
}
