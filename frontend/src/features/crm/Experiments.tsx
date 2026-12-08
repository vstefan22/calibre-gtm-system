import { Alert, Button, TableCell, TableRow, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useLocation } from 'react-router-dom'
import { DataTable, EmptyRow, Pagination } from '../../shared/ui'
import { crmList, crmQuery, useCrmWrite } from './api'
import { SourceEvidence } from './Main'
import type { Experiment, ExperimentDetail, Fields } from './types'
import { display, Facts, FactsTable, Filters, QueryStatus, RecordDrawer, TextForm, WriteMessage } from './ui'

const fields = ['code','eligibility_text','eligible_campaigns','hypothesis','variant_a','variant_b','primary_metric','classifier',
  'enrollment_start','enrollment_stop','window_days','checkpoint','downstream','status','decision','notes']

export function Experiments() {
  const {search} = useLocation()
  const data = useQuery(crmList<Experiment>('experiments',search))
  const [id,setId] = useState('')
  return <>
    <Button onClick={() => setId('new')} sx={{mb:2}}>New experiment</Button>
    <Filters names={['q','status']}/>
    {!data.data ? <QueryStatus error={data.error} retry={() => void data.refetch()}/> : <>
      <DataTable columns={['Experiment','Hypothesis','Primary metric','Window','Status']}>
        {data.data.rows.length ? data.data.rows.map(experiment => <TableRow key={experiment.id}>
          <TableCell><Button variant="text" onClick={() => setId(experiment.id)}>{experiment.code}</Button></TableCell>
          <TableCell>{display(experiment.hypothesis)}</TableCell><TableCell>{experiment.primary_metric}</TableCell>
          <TableCell>{display(experiment.window_days)}</TableCell><TableCell>{experiment.status}</TableCell>
        </TableRow>) : <EmptyRow columns={5}>No experiments match these filters.</EmptyRow>}
      </DataTable><Pagination page={data.data.page}/>
    </>}
    {id && <ExperimentPanel key={id} id={id} close={() => setId('')}/>}
  </>
}

function ExperimentPanel({id,close}:{id:string;close:()=>void}) {
  const isNew = id === 'new'
  const detail = useQuery({...crmQuery<ExperimentDetail>(`experiments/${id}/`),enabled:!isNew})
  const [edit,setEdit] = useState(isNew)
  const write = useCrmWrite()
  const exp = detail.data
  const values: Fields = {}
  if (exp) {
    for (const field of fields) {
      values[field] = field === 'eligible_campaigns' ? exp.eligible_campaigns.join(', ') : exp[field]
    }
  }
  function save(changes: Fields) {
    const {eligible_campaigns,...rest} = changes
    const adjusted = typeof eligible_campaigns === 'string' ? {eligible_campaigns:eligible_campaigns.split(',').map(s=>s.trim()).filter(Boolean)} : {}
    write.mutate({path:isNew ? 'experiments/' : `experiments/${id}/`,data:{...rest,...adjusted}},
      {onSuccess:()=>isNew ? close() : setEdit(false)})
  }
  return <RecordDrawer label={exp?.code ?? 'New experiment'} close={close}>
    {!isNew && !exp ? <QueryStatus error={detail.error} retry={() => void detail.refetch()}/> : <>
      {edit && <><Typography>Eligible campaigns use comma-separated exact names. Supported classifiers include reply, positive_reply, meeting and qualified.</Typography>
        <TextForm fields={isNew ? fields : fields.filter(f=>f!=='code')}
          values={values}
          pending={write.isPending} submit={save}/></>}
      <WriteMessage error={write.error} ok={write.isSuccess?'Experiment saved.':undefined}/>
      {exp && <>
        {!edit && <Button variant="outlined" onClick={()=>setEdit(true)} sx={{mb:2}}>Edit experiment</Button>}
        <Facts data={{...exp,eligible_campaigns:exp.eligible_campaigns.join(', ')} as unknown as Fields} omit={['id']}/>
        <Typography variant="h6" mt={2}>Calculated cohort</Typography>
        {!exp.supported && <Alert severity="warning">Primary outcome classifier or maturity window is unavailable for live measurement.</Alert>}
        <FactsTable rows={(['A','B'] as const).map(arm=>({label:arm,eligible:exp.eligible,assigned:exp.arms[arm].assigned,
          exposed:exp.arms[arm].exposed,mature:exp.arms[arm].mature,converted:exp.arms[arm].converted,rate:exp.arms[arm].rate}))}/>
        <Typography variant="h6" mt={2}>Manual historical values</Typography>
        <Facts data={exp.manual}/>
        {(['A','B'] as const).map(arm=><details key={arm}><summary>Inspect arm {arm} exposure and maturity</summary>
          <FactsTable rows={exp.arms[arm].cohort.map(entry=>({label:entry.company,variant:entry.variant,exposed:entry.exposed,cutoff:entry.cutoff,reason:entry.reason}))}/>
        </details>)}
        <SourceEvidence id={id}/>
      </>}
    </>}
  </RecordDrawer>
}
