import { Alert, Autocomplete, Button, Checkbox, FormControlLabel, MenuItem, TableCell, TableRow, TextField, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useLocation } from 'react-router-dom'
import { DataTable, EmptyRow, Pagination } from '../../shared/ui'
import { catalogQuery, crmList, crmQuery, useCrmWrite } from './api'
import { SourceEvidence } from './Main'
import type { Experiment, ExperimentDetail, Fields } from './types'
import { display, Facts, FactsTable, Filters, QueryStatus, RecordDrawer, TextForm, WriteMessage } from './ui'

const required = ['hypothesis','variant_a','variant_b','enrollment_start','enrollment_stop']
const fields = [...required, 'decision','notes']

export function Experiments() {
  const {search} = useLocation()
  const data = useQuery(crmList<Experiment>('experiments',search))
  const [id,setId] = useState('')
  return <>
    <Button onClick={() => setId('new')} sx={{mb:2}}>New experiment</Button>
    <Filters names={['q','campaign','status']} experimentStatuses/>
    {!data.data ? <QueryStatus error={data.error} retry={() => void data.refetch()}/> : <>
      <DataTable columns={['Experiment','Offers','Hypothesis','Primary metric','Status']}>
        {data.data.rows.length ? data.data.rows.map(experiment => <TableRow key={experiment.id}>
          <TableCell><Button variant="text" onClick={() => setId(experiment.id)}>{experiment.code}</Button></TableCell>
          <TableCell>{display(experiment.eligible_campaigns.join(', '))}</TableCell>
          <TableCell>{display(experiment.hypothesis)}</TableCell><TableCell>{experiment.primary_metric}</TableCell>
          <TableCell>{experiment.status}</TableCell>
        </TableRow>) : <EmptyRow columns={5}>No experiments match these filters.</EmptyRow>}
      </DataTable><Pagination page={data.data.page}/>
    </>}
    {id && <ExperimentPanel key={id} id={id} close={() => setId('')} show={setId}/>}
  </>
}

function ExperimentPanel({id,close,show}:{id:string;close:()=>void;show:(id:string)=>void}) {
  const isNew = id === 'new'
  const detail = useQuery({...crmQuery<ExperimentDetail>(`experiments/${id}/`),enabled:!isNew})
  const [edit,setEdit] = useState(isNew)
  const write = useCrmWrite<Experiment>()
  const exp = detail.data
  function save(changes: Fields, campaigns?: string[]) {
    write.mutate({path:isNew ? 'experiments/' : `experiments/${id}/`,
      data:{...changes,...(isNew ? {key: crypto.randomUUID()} : {}),...(campaigns ? {eligible_campaigns: campaigns} : {})}},
      {onSuccess: saved => isNew ? show(saved.id) : setEdit(false)})
  }
  return <RecordDrawer label={exp?.code ?? 'New experiment'} close={close}>
    {!isNew && !exp ? <QueryStatus error={detail.error} retry={() => void detail.refetch()}/> : <>
      {edit && <ExperimentEditor experiment={exp} pending={write.isPending} save={save}/>}
      <WriteMessage error={write.error} ok={write.isSuccess?'Experiment saved.':undefined}/>
      {exp && <>
        {!edit && <Button variant="outlined" onClick={()=>setEdit(true)} sx={{mb:2}}>Edit experiment</Button>}
        {exp.historical_reference && <Alert severity="info">Imported test reference. Edit it to supply a definition.</Alert>}
        <Facts data={{...exp,eligible_campaigns:exp.eligible_campaigns.join(', ')} as unknown as Fields}
          omit={['id','historical_reference','is_rate','supported','eligible','review']}/>
        <Typography variant="h6" mt={2}>Calculated cohort</Typography>
        {!exp.supported && <Alert severity="warning">Select a primary metric to measure future assignments.</Alert>}
        <Alert severity="info">{exp.review}. Intervals describe each arm separately. Segment comparisons are exploratory.</Alert>
        <FactsTable rows={(['A','B'] as const).map(arm=>({label:arm,eligible:exp.eligible,assigned:exp.arms[arm].assigned,
          exposed:exp.arms[arm].exposed,mature:exp.arms[arm].mature,outcomes:exp.arms[arm].converted,
          ...(exp.is_rate ? {'95% Wilson':exp.arms[arm].interval?.map(x=>x.toFixed(1)+'%').join(' – ')??null,rate:exp.arms[arm].rate === null ? null :
            new Intl.NumberFormat(undefined, {style:'percent', maximumFractionDigits:1}).format(exp.arms[arm].rate)} : {})}))}/>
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
  const [metric, setMetric] = useState(experiment?.primary_metric ?? '')
  const [status, setStatus] = useState(experiment?.status ?? '')
  const [dialerOnly, setDialerOnly] = useState(Boolean(experiment?.dialer_only))
  const choices = [...new Set([...(catalog.data?.campaigns ?? []).map(c => c.name), ...original])]
  const metrics = catalog.data?.experiment_primary_metrics ?? []
  const statuses = catalog.data?.experiment_statuses ?? []
  const values = Object.fromEntries(fields.map(field => [field, experiment?.[field]])) as Fields
  const unchanged = original.length === selected.length && original.every(name => selected.includes(name))
  return <TextForm fields={fields} values={values} required={required}
    labels={dialerOnly ? {variant_a: 'Opener A', variant_b: 'Opener B'} : undefined}
    pending={pending || !catalog.data || !metrics.includes(metric) || !statuses.includes(status) || !selected.length} submit={changes => {
    if (metric && metric !== experiment?.primary_metric) changes.primary_metric = metric
    if (status !== experiment?.status) changes.status = status
    if (dialerOnly !== Boolean(experiment?.dialer_only)) changes.dialer_only = dialerOnly
    save(changes, unchanged ? undefined : selected)
  }} beforeFields={<>
    <FormControlLabel label="Call opener test" control={<Checkbox checked={dialerOnly} disabled={pending}
      onChange={(_, checked) => setDialerOnly(checked)}/>}/>
    <Autocomplete multiple options={choices} value={selected} onChange={(_, value) => setSelected(value)}
      disabled={!catalog.data || pending} filterSelectedOptions
      renderInput={params => <TextField {...params} label="Eligible offers" required={!selected.length} error={Boolean(catalog.error)}
        helperText={catalog.error ? 'Could not load offer choices.' : undefined}/>}/>
    <TextField select label="Primary metric" required value={metric}
      disabled={!catalog.data || pending} onChange={event => setMetric(event.target.value)}
      slotProps={{inputLabel: {shrink: true}, select: {displayEmpty: true}}}>
      <MenuItem value="" disabled>Choose a metric</MenuItem>
      {metric && !metrics.includes(metric) && <MenuItem value={metric} disabled>{metric}</MenuItem>}
      {metrics.map(option => <MenuItem key={option} value={option}>{option}</MenuItem>)}
    </TextField>
    <TextField select label="Status" required value={status} disabled={!catalog.data || pending}
      onChange={event => setStatus(event.target.value)} slotProps={{inputLabel: {shrink: true}, select: {displayEmpty: true}}}>
      <MenuItem value="" disabled>Choose a status</MenuItem>
      {statuses.map(option => <MenuItem key={option} value={option}>{option}</MenuItem>)}
    </TextField>
  </>}/>
}
