import { Alert, Button, Checkbox, MenuItem, Stack, TableCell, TableRow, TextField, Typography } from '@mui/material'
import { keepPreviousData, useQueries, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { DataTable, EmptyRow, Pagination, shortDate } from '../../shared/ui'
import { catalogQuery, crmList, crmQuery, useCrmWrite } from './api'
import { CatalogSelect } from './CatalogSelect'
import { EditableCell } from './EditableCell'
import { ImportPanel } from './ImportPanel'
import { VariantAssignments } from './Variants'
import type { Detail, Personalization, Prospect } from './types'
import { Facts, Filters, QueryStatus, RecordDrawer, TextForm, WriteMessage, display, title } from './ui'

const prospectFields = ['contact_name','linkedin','linkedin_status','personalization','buyer_role','email','website',
  'campaign','test','industry','employee_count','country','annual_spend','phone','software','spend_evidence',
  'disqualification_reason','notes','buyer_zone','next_action','next_action_date']
const actions: Record<string, {label: string; values?: string[]; channels?: string[]}> = {
  initialize: {label: 'Initialize lead'},
  status: {label: 'Edit status / Convert'},
  outbound: {label: 'Log outbound touch', channels: ['Email','Other']},
  phone: {label: 'Log phone disposition', values: ['No connection','Voicemail','Meeting booked','Slight interest / send email','Negative','DNC','Callback','Wrong number','Other']},
  linkedin: {label: 'Log LinkedIn action', values: ['request','request_with_note','accepted','opening','follow_up','inmail']},
  reply: {label: 'Log reply', values: ['Positive','Neutral','Referral','Negative','Other'], channels: ['Email','Phone','LinkedIn','Inbound','Other']},
  opt_out: {label: 'Log opt-out', channels: ['Email','Phone','LinkedIn']},
  meeting: {label: 'Log meeting', values: ['Meeting Booked','Meeting Held','Meeting No-show','Meeting Cancelled']},
}

export function Main() {
  const navigate = useNavigate()
  const { search } = useLocation()
  const [params, setParams] = useSearchParams()
  const [panel, setPanel] = useState('')
  const [selected, setSelected] = useState<string[]>([])
  const data = useQuery({...crmList<Prospect>('prospects', search), placeholderData: keepPreviousData})
  const catalog = useQuery(catalogQuery).data
  const write = useCrmWrite()
  const convert = useCrmWrite<{deal: string}>()
  function convertLead(id: string) {
    convert.mutate({path: `prospects/${id}/action/`, data: {
      key: crypto.randomUUID(), action: 'status', value: 'Converted to Opportunity',
    }}, {onSuccess: data => navigate(`/crm/opportunities/?deal=${data.deal}`)})
  }
  const order = params.get('sort') ?? '-date_added'
  function sortable(label: string, field: string) {
    const direction = order === field ? 'asc' : order === '-' + field ? 'desc' : false
    return {
      label, direction,
      sort: () => {
        const next = new URLSearchParams(params)
        next.set('sort', direction === 'asc' ? '-' + field : field)
        next.delete('page')
        setParams(next)
      },
    } as const
  }
  const columns = ['Select', 'Company', 'Contact', sortable('Status', 'status'), sortable('Next Action', 'next_action'),
    sortable('Next Action Date', 'next_action_date'), sortable('Date Added', 'date_added'), 'Entry source', 'Offer',
    'Role', 'Country', 'Experiment', 'LinkedIn Status', 'Last Note', 'Actions']
  function open(id: string, addNote = false) {
    const next = new URLSearchParams(params)
    if (id) next.set('prospect', id)
    else next.delete('prospect')
    if (addNote) next.set('add_note', '1')
    else next.delete('add_note')
    setParams(next)
  }
  return <>
    <Stack direction="row" flexWrap="wrap" spacing={1} mb={2}>
      <Button onClick={() => setPanel('new')}>New lead</Button>
      <Button variant="outlined" onClick={() => setPanel('import')}>Import preview</Button>
      <Button variant="outlined" disabled={!selected.length || write.isPending}
        onClick={() => write.mutate({ path: 'initialize/', data: { key: crypto.randomUUID(), ids: selected } })}>Initialize selected</Button>
      <Button variant="outlined" disabled={!selected.length} onClick={() => setPanel('personalization')}>Preview selected personalization</Button>
      {params.get('intake') !== '1' && <Button variant="outlined" onClick={() => {
        const next = new URLSearchParams(params)
        next.set('intake', '1')
        next.delete('page')
        setParams(next)
      }}>Company intake</Button>}
      <TextField select size="small" label="Buyer discovery" sx={{ minWidth: 170 }} value={params.get('discovery') ?? ''} onChange={e => {
        const next = new URLSearchParams(params)
        if (e.target.value) next.set('discovery', e.target.value)
        else next.delete('discovery')
        next.delete('page')
        setParams(next)
      }}>{['','ready','queued','review','budget','blocked','failed','0','1','2','3'].map(s => <MenuItem key={s} value={s}>{s ? (/^\d$/.test(s) ? s+' of 3 buyers' : title(s)) : 'All'}</MenuItem>)}</TextField>
      <Button variant="outlined" component={Link} to="/">Open Today</Button>
    </Stack>
    <WriteMessage error={write.error} ok={write.isSuccess ? 'Selected prospects initialized.' : undefined}/>
    <WriteMessage error={convert.error}/>
    <Filters names={['q','campaign','status','next_action','date','role','experiment','country']} prospectStatuses automatic/>
    {!data.data ? <QueryStatus error={data.error} retry={() => void data.refetch()}/> : <>
      <DataTable columns={columns} className="main-crm-table">
        {data.data.rows.length ? data.data.rows.map(p => <TableRow key={p.id}>
          <TableCell><Checkbox slotProps={{input:{'aria-label': 'Select '+p.company_name+' '+p.contact_name}}}
            checked={selected.includes(p.id)} onChange={(_, checked) => setSelected(ids => checked ? [...ids,p.id] : ids.filter(id => id !== p.id))}/></TableCell>
          <TableCell><Button variant="text" onClick={() => open(p.id)}>{p.company_name || 'Open lead'}</Button>
          {p.discovery && <div><Link to={'/companies/'+p.company+'/'}>{p.discovery}</Link><br/>{p.buyer_role}<br/>{p.email}<br/>{p.phone}</div>}</TableCell>
          <EditableCell id={p.id} field="contact_name" label="contact" value={p.contact_name}/>
          <EditableCell id={p.id} field="status" label="status" value={p.status} options={catalog?.prospect_statuses ?? []}/>
          <EditableCell id={p.id} field="next_action" label="next action" value={p.next_action} options={catalog?.next_actions ?? []}/>
          <EditableCell id={p.id} field="next_action_date" label="next action date" value={p.next_action_date}/>
          <TableCell>{display(p.date_added)}</TableCell><TableCell>{p.from_company_intake ? 'Company intake' : '—'}</TableCell>
          <EditableCell id={p.id} field="campaign" label="offer" value={p.campaign}
            options={catalog?.campaigns.filter(campaign => ['active', 'in_preparation'].includes(campaign.status)).map(campaign => campaign.name) ?? []}/>
          <EditableCell id={p.id} field="buyer_role" label="role" value={p.role_option || 'Other'} options={catalog?.roles ?? []}/>
          <EditableCell id={p.id} field="country" label="country" value={p.country_option} options={catalog?.countries ?? []}/>
          <EditableCell id={p.id} field="test" label="experiment" value={p.test}
            options={catalog?.experiments.filter(experiment => p.campaign && experiment.campaigns.includes(p.campaign))
              .map(experiment => experiment.code) ?? []}/>
          <EditableCell id={p.id} field="linkedin_status" label="LinkedIn status" value={p.linkedin_status}
            options={catalog?.linkedin_statuses ?? []}/>
          <TableCell className="main-crm-note">
            {p.latest_note_at && <small className="muted">{shortDate(p.latest_note_at)}</small>}
            {(p.latest_note || p.notes) && <div className="main-crm-note-text">{p.latest_note || p.notes}</div>}
            <Button variant="text" size="small" aria-label={'Add note for ' + (p.company_name || p.contact_name)}
            onClick={() => open(p.id, true)}>Add note</Button></TableCell>
          <TableCell><Stack alignItems="flex-start" sx={{width: 'max-content'}}>
            <LinkedInProfile value={p.linkedin}/>
            <Button size="small" variant="text" disabled={!p.company || convert.isPending}
              onClick={() => convertLead(p.id)}>Convert Lead to Opportunity</Button>
          </Stack></TableCell>
        </TableRow>) : <EmptyRow columns={columns.length}>No matching prospects.</EmptyRow>}
      </DataTable><Pagination page={data.data.page}/>
    </>}
    {params.get('prospect') && <ProspectDetail key={params.get('prospect') + ':' + params.get('add_note')}
      id={params.get('prospect')!} addNote={params.get('add_note') === '1'} close={() => open('')}
      convert={convertLead} conversionPending={convert.isPending} conversionError={convert.error}/>}
    {panel === 'import' && <RecordDrawer label="CRM import preview" close={() => setPanel('')}><ImportPanel/></RecordDrawer>}
    {panel === 'new' && <RecordDrawer label="New lead" close={() => setPanel('')}><EditLead close={id => {setPanel(''); open(id)}}/><Typography variant="h6">Or apply a reviewed AI proposal</Typography><AIReview/></RecordDrawer>}
    {panel === 'personalization' && <RecordDrawer label="Selected personalization" close={() => setPanel('')}>
      <PersonalizationPanel ids={selected}/></RecordDrawer>}
  </>
}

function LinkedInProfile({ value }: { value: string }) {
  const profile = /^https:\/\/(?:www\.)?linkedin\.com\/in\/[^/?#]+/i.test(value)
  return profile ? <Button size="small" variant="text" href={value} target="_blank" rel="noopener noreferrer">
    Open LinkedIn profile
  </Button> : <Button size="small" variant="text" disabled>Open LinkedIn profile</Button>
}

function EditLead({ prospect, close }: { prospect?: Prospect; close: (id: string) => void }) {
  const write = useCrmWrite<{prospect: string}>()
  const [autolog, setAutolog] = useState(Boolean(prospect?.linkedin_autolog))
  const [sent, setSent] = useState(false)
  const fields = prospect ? prospectFields : ['contact_name','website','email','linkedin','linkedin_status','campaign','buyer_role','country','notes']
  return <Stack>
    <WriteMessage error={write.error}/>
    {prospect && <>
      <label><Checkbox checked={autolog} onChange={(_, checked) => setAutolog(checked)}/>Log a previously sent request when adding the first LinkedIn URL</label>
      {autolog && <label><Checkbox checked={sent} onChange={(_, checked) => setSent(checked)}/>I already sent this connection request</label>}
    </>}
    <TextForm fields={fields} values={prospect} pending={write.isPending} submit={changes => write.mutate({
      path: prospect ? `prospects/${prospect.id}/` : 'prospects/',
      data: { key: crypto.randomUUID(), changes: {...changes, ...(prospect ? {linkedin_autolog: autolog} : {})}, connection_sent: sent },
    }, {onSuccess: data => close(data.prospect)})}/>
  </Stack>
}

function ProspectDetail({ id, addNote, close, convert, conversionPending, conversionError }: {
  id: string; addNote: boolean; close: () => void; convert: (id: string) => void; conversionPending: boolean;
  conversionError: Error | null
}) {
  const [mode, setMode] = useState(addNote ? 'note' : '')
  const detail = useQuery(crmQuery<Detail>(`prospects/${id}/`))
  const prospect = detail.data
  return <RecordDrawer label={prospect?.company_name || prospect?.contact_name || 'Prospect'} close={close}>
    {!prospect ? <QueryStatus error={detail.error} retry={() => void detail.refetch()}/> : <>
      <Stack direction="row" flexWrap="wrap" gap={1} mb={2}>
        {[['note','Add note'],['status','Change status'],['action','Log or convert'],['edit','Edit lead'],['ai','Reviewed AI import'],['personalization','Personalization sync']].map(([value,label]) =>
          <Button key={value} variant={mode===value ? 'contained' : 'outlined'} onClick={() => setMode(mode===value ? '' : value)}>{label}</Button>)}
        <Button variant="outlined" disabled={!prospect.company || conversionPending}
          onClick={() => convert(id)}>Convert Lead to Opportunity</Button>
      </Stack>
      <WriteMessage error={conversionError}/>
      {mode === 'note' && <QuickNote id={id}/>}
      {(mode === 'status' || mode === 'action') && <ActionPanel key={mode} id={id} statusOnly={mode === 'status'} currentStatus={prospect.status}/>}
      {mode === 'edit' && <EditLead prospect={prospect} close={() => setMode('')}/>}
      {mode === 'ai' && <AIReview prospect={prospect}/>}
      {mode === 'personalization' && <PersonalizationPanel ids={[id]}/>}
      {!prospect.company && <Alert severity="warning">Company identity needs review.</Alert>}
      {prospect.company && <Button component={Link} to={`/companies/${prospect.company}/#screening`}>View screening and evidence</Button>}
      {prospect.from_company_intake && <Typography color="text.secondary">Added through company intake</Typography>}
      <Typography sx={{overflowWrap:'anywhere'}}>LinkedIn URL {display(prospect.linkedin)}</Typography>
      <LinkedInProfile value={prospect.linkedin}/>
      <Typography>Role {prospect.role_option || 'Other'}</Typography>
      <Facts data={prospect} omit={['id','company','contact','company_name','linkedin','country_option','role_option','from_company_intake','buyer_role','latest_note','latest_note_at','linkedin_autolog']}/>
      <Typography variant="h6" mt={2}>Last note</Typography>
      {prospect.latest_note_at && <small>{shortDate(prospect.latest_note_at)}</small>}
      <Typography sx={{whiteSpace: 'pre-wrap'}}>{display(prospect.latest_note || prospect.notes)}</Typography>
      <VariantAssignments prospect={prospect}/>
      <Typography variant="h6" mt={2}>Recent activity</Typography>
      <Button component={Link} to={`/crm/activity/?q=${encodeURIComponent(prospect.company_name)}`}>Open Activity Log</Button>
      {prospect.activity.map(event => <div key={event.id}>
        {event.date ?? 'Unknown date'} · {event.kind}{event.detail && <> · {event.detail}</>}
        {event.kind === 'Note added' && <Typography sx={{whiteSpace: 'pre-wrap', overflowWrap: 'anywhere'}} mb={1}>{event.notes}</Typography>}
      </div>)}
      <Typography variant="h6" mt={2}>Opportunities</Typography>
      {prospect.opportunities.length ? prospect.opportunities.map(deal => <div key={deal.id}>
        <Link to={`/crm/opportunities/?deal=${deal.id}`}>{deal.company_label} · {deal.stage}</Link>
      </div>) : <p>No linked opportunity.</p>}
      <Typography variant="h6" mt={2}>Task and personalization sync</Typography>
      <Link to="/">Open Today</Link>
      {prospect.task_sync.map(task => <div key={task.id}>
        {task.state === 'remote_done' ? 'Completed in Apollo · outcome unknown' : task.state} · {task.remote_id || 'Pending remote ID'} · {task.outcome || 'No operator outcome'}
      </div>)}
      {prospect.personalization_sync.map(sync => <div key={sync.id}>Personalization · {sync.state} · {sync.attempts} attempts · simulated</div>)}
      <SourceEvidence id={id}/>
    </>}
  </RecordDrawer>
}

function QuickNote({ id }: { id: string }) {
  const [notes, setNotes] = useState('')
  const write = useCrmWrite()
  const canSave = Boolean(notes.trim()) && !write.isPending

  function save() {
    if (!canSave) return
    write.mutate({
      path: `prospects/${id}/action/`,
      data: { key: crypto.randomUUID(), action: 'note', notes: notes.trim() },
    }, {onSuccess: () => setNotes('')})
  }

  return <Stack component="form" gap={1} mb={3} onSubmit={event => {event.preventDefault(); save()}}>
    <TextField autoFocus multiline minRows={2} label="Note" value={notes} disabled={write.isPending}
      onChange={event => {write.reset(); setNotes(event.target.value)}}
      onKeyDown={event => {
        if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
          event.preventDefault()
          save()
        }
      }}
      slotProps={{htmlInput:{maxLength:10000}}}/>
    <Stack direction="row"><Button type="submit" disabled={!canSave}>Save note</Button></Stack>
    <WriteMessage error={write.error} ok={write.isSuccess ? 'Note saved.' : undefined}/>
  </Stack>
}

export function SourceEvidence({id}: {id: string}) {
  const [open, setOpen] = useState(false)
  const source = useQuery({...crmQuery<unknown[]>(`import/source/${id}/`), enabled: open})
  return <Stack alignItems="flex-start" mt={2}>
    <Button variant="outlined" onClick={() => setOpen(!open)}>{open ? 'Hide source rows' : 'Show source rows'}</Button>
    {open && (source.data ? <pre style={{whiteSpace:'pre-wrap', overflowWrap:'anywhere'}}>{source.data.length ? JSON.stringify(source.data,null,2) : 'No imported source row.'}</pre>
      : <QueryStatus error={source.error} retry={() => void source.refetch()}/>)}
  </Stack>
}

function ActionPanel({id, currentStatus, statusOnly}: {id: string; currentStatus: string; statusOnly: boolean}) {
  const [action, setAction] = useState(statusOnly ? 'status' : 'initialize')
  const [newStatus, setNewStatus] = useState<string>()
  const selectedStatus = newStatus ?? currentStatus
  const unchanged = action === 'status' && (!selectedStatus || selectedStatus === currentStatus)
  const write = useCrmWrite<{deal: string | null}>()
  const {values, channels} = actions[action]
  return <Stack component="form" gap={1.5} mb={3} onSubmit={event => {
    event.preventDefault()
    if (write.isPending || unchanged) return
    const fields = Object.fromEntries(new FormData(event.currentTarget).entries())
    if (!fields.date) delete fields.date
    if (!fields.occurred_at) delete fields.occurred_at
    write.mutate({path:`prospects/${id}/action/`,data:{key:crypto.randomUUID(),action,...fields}},
      {onSuccess: () => {if (action === 'status') setNewStatus(undefined)}})
  }}>
    {!statusOnly && <TextField select label="CRM action" value={action} onChange={e => setAction(e.target.value)}>
      {Object.entries(actions).map(([key, info]) => <MenuItem key={key} value={key}>{info.label}</MenuItem>)}
    </TextField>}
    <Stack key={action} gap={1.5}>
      {action === 'status' && <CatalogSelect field="status" name="value" selected={selectedStatus} assignment disabled={write.isPending}
        change={value => {write.reset(); setNewStatus(value)}}/>}
      {values && <TextField select name="value" label="Disposition" defaultValue={values[0]}>
        {values.map(value => <MenuItem key={value} value={value}>{title(value)}</MenuItem>)}
      </TextField>}
      {channels && <TextField select name="channel" label="Channel" defaultValue={channels[0]}>
        {channels.map(value => <MenuItem key={value} value={value}>{value}</MenuItem>)}
      </TextField>}
      {['phone','meeting'].includes(action) && <TextField name="date" type="date" label="Meeting, callback or next-action date" slotProps={{inputLabel:{shrink:true}}}/>}
      {action === 'meeting' && <CatalogSelect field="next_action" assignment/>}
      {['phone','outbound','reply','linkedin','meeting'].includes(action) &&
        <TextField name="occurred_at" type="datetime-local" label="Actual time in Amsterdam (optional)" slotProps={{inputLabel:{shrink:true}}}/>}
      {['outbound','linkedin','reply'].includes(action) && <TextField name="text" label="Exact message or reply text" multiline/>}
      {action === 'linkedin' && <TextField name="variant" label="Message variant"/>}
      <TextField name="notes" label={action==='reply' ? 'Notes / source for Other' : 'Notes'} multiline/>
    </Stack>
    <Button type="submit" disabled={write.isPending || unchanged}>{action === 'status' ? 'Save status' : 'Record action'}</Button>
    <WriteMessage error={write.error} ok={write.isSuccess ? (action === 'status' ? 'Status saved.' : 'Action recorded.') : undefined}/>
    {write.data?.deal && <Link to={`/crm/opportunities/?deal=${write.data.deal}`}>Open linked opportunity</Link>}
  </Stack>
}

function AIReview({prospect}: {prospect?: Prospect}) {
  const [text, setText] = useState('')
  const [problem, setProblem] = useState('')
  const reviewed = useCrmWrite<{preview?: boolean; fields: string[]}>()
  function send(apply: boolean) {
    setProblem('')
    try {
      reviewed.mutate({path:'ai-review/',data:{key:crypto.randomUUID(),id:prospect?.id ?? null,company_id:prospect?.company ?? null,
        changes:JSON.parse(text),apply}})
    } catch {setProblem('Provide a JSON list of reviewed field, expected and value entries.')}
  }
  return <Stack gap={1} mb={2}>
    <TextField multiline minRows={3} label="Reviewed change list" value={text} onChange={event => {setText(event.target.value); reviewed.reset()}}
      helperText='Each entry needs field, expected and value. Actual activity and financial fields cannot be written here.'/>
    <Button onClick={() => send(false)} disabled={!text || reviewed.isPending}>Validate preview</Button>
    <Button onClick={() => send(true)} disabled={!reviewed.data?.preview || reviewed.isPending}>Apply reviewed changes</Button>
    {problem && <Alert severity="error">{problem}</Alert>}
    <WriteMessage error={reviewed.error} ok={reviewed.data ? (reviewed.data.preview ? 'Validated fields: ' : 'Applied fields: ') + reviewed.data.fields.join(', ') : undefined}/>
  </Stack>
}

function PersonalizationPanel({ids}: {ids: string[]}) {
  const previews = useQueries({queries:ids.map(id => crmQuery<Personalization>(`prospects/${id}/personalization/`))})
  const write = useCrmWrite<{results:{id:string;status:string;reason?:string}[]}>()
  const selections = previews.flatMap((preview,index) => preview.data?.preview_token && !preview.data.already_synced ?
    [{id:ids[index],preview_token:preview.data.preview_token}] : [])
  return <Stack gap={1} mb={2}>
    <Alert severity="info">Updates only the approved field on matching saved Apollo contacts. Preview uses the simulator.</Alert>
    {previews.map((preview,index) => <div key={ids[index]}>
      {preview.isPending ? 'Checking saved contact…' : preview.data?.reason || (preview.data?.already_synced ? 'Already synchronized' : `Ready · ${preview.data?.field ?? 'Check failed'}`)}
    </div>)}
    <Button disabled={!selections.length || write.isPending} onClick={() => write.mutate({
      path:'apollo/personalization/',data:{key:crypto.randomUUID(),selections},
    })}>Approve simulated sync</Button>
    <WriteMessage error={write.error}/>
    {write.data?.results.map(result => <div key={result.id}>{result.status} {result.reason}</div>)}
  </Stack>
}
