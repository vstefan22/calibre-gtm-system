import { Alert, Autocomplete, Button, TableCell, TableRow, TextField, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useLocation } from 'react-router-dom'
import { DataTable, EmptyRow, Pagination } from '../../shared/ui'
import { catalogQuery, crmList, crmQuery, useCrmWrite } from './api'
import { SourceEvidence } from './Main'
import type { Experiment, ExperimentDetail, Fields } from './types'
import { display, Facts, FactsTable, Filters, QueryStatus, RecordDrawer, TextForm, WriteMessage } from './ui'

const fields = ['code','eligibility_text','hypothesis','variant_a','variant_b','primary_metric','classifier',
  'enrollment_start','enrollment_stop','window_days','checkpoint','downstream','status','decision','notes']

export function Experiments() {
  const {search} = useLocation()
  const data = useQuery(crmList<Experiment>('experiments',search))
  const [id,setId] = useState('')
  return <>
    <Button onClick={() => setId('new')} sx={{mb:2}}>New experiment</Button>
    <Filters names={['q','campaign','experiment','status']}/>
    {!data.data ? <QueryStatus error={data.error} retry={() => void data.refetch()}/> : <>
      <DataTable columns={['Experiment','Campaigns','Hypothesis','Primary metric','Window','Status']}>
        {data.data.rows.length ? data.data.rows.map(experiment => <TableRow key={experiment.id}>
          <TableCell><Button variant="text" onClick={() => setId(experiment.id)}>{experiment.code}</Button></TableCell>
          <TableCell>{display(experiment.eligible_campaigns.join(', '))}</TableCell>
          <TableCell>{display(experiment.hypothesis)}</TableCell><TableCell>{experiment.primary_metric}</TableCell>
          <TableCell>{display(experiment.window_days)}</TableCell>
          <TableCell>{experiment.historical_reference ? 'Historical reference' : experiment.status}</TableCell>
        </TableRow>) : <EmptyRow columns={6}>No experiments match these filters.</EmptyRow>}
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
  function save(changes: Fields, campaigns?: string[]) {
    write.mutate({path:isNew ? 'experiments/' : `experiments/${id}/`,
      data:{...changes,...(campaigns ? {eligible_campaigns: campaigns} : {})}},
      {onSuccess:()=>isNew ? close() : setEdit(false)})
  }
  return <RecordDrawer label={exp?.code ?? 'New experiment'} close={close}>
    {!isNew && !exp ? <QueryStatus error={detail.error} retry={() => void detail.refetch()}/> : <>
      {edit && <ExperimentEditor experiment={exp} pending={write.isPending} save={save}/>}
      <WriteMessage error={write.error} ok={write.isSuccess?'Experiment saved.':undefined}/>
      {exp && <>
        {!edit && <Button variant="outlined" onClick={()=>setEdit(true)} sx={{mb:2}}>Edit experiment</Button>}
        {exp.historical_reference && <Alert severity="info">Imported test reference. Edit it to supply a definition.</Alert>}
        <Facts data={{...exp,eligible_campaigns:exp.eligible_campaigns.join(', ')} as unknown as Fields} omit={['id','historical_reference']}/>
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

function ExperimentEditor({experiment, pending, save}: {
  experiment?: Experiment
  pending: boolean
  save: (changes: Fields, campaigns?: string[]) => void
}) {
  const catalog = useQuery(catalogQuery)
  const original = experiment?.eligible_campaigns ?? []
  const [selected, setSelected] = useState(original)
  const choices = [...new Set([...(catalog.data?.campaigns ?? []).filter(c => c.status === 'active').map(c => c.name), ...original])]
  const values = Object.fromEntries(fields.map(field => [field, experiment?.[field]])) as Fields
  const unchanged = original.length === selected.length && original.every(name => selected.includes(name))
  return <TextForm fields={experiment ? fields.filter(field => field !== 'code') : fields}
    values={values} pending={pending} submit={changes => save(changes, unchanged ? undefined : selected)}>
    <Autocomplete multiple options={choices} value={selected} onChange={(_, value) => setSelected(value)}
      disabled={!catalog.data || pending} filterSelectedOptions
      renderInput={params => <TextField {...params} label="Eligible campaigns" error={Boolean(catalog.error)}
        helperText={catalog.error ? 'Could not load campaign choices.' : 'Newly linked campaigns must be Active.'}/>}/>
  </TextForm>
}
