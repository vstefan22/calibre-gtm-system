import { Alert, Button, Dialog, DialogContent, DialogTitle, MenuItem, Stack, TableCell, TableRow, TextField } from '@mui/material'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { messageFor, request } from '../../shared/http'
import type { Page } from '../../shared/types'
import { DataTable, EmptyRow, LoadError, Loading, Pagination, shortDate } from '../../shared/ui'

const queues = {recurring: 'Recurring problem', historical: 'Historical instability', needs_evidence: 'Needs evidence', rejected: 'Rejected'}
type Status = keyof typeof queues
type Candidate = {id: string; name: string; url: string; company_id: string | null; company: string; status: Status; checked_on: string | null}
type Result = {reason: string; failure?: string; consequence?: string; comparison?: {status: string; recent?: number; previous?: number}}
type History = {checked_on: string; status: Status; details: {reasons: string[]; recurring: Result; historical: Result}}
type Evidence = Candidate & {
  discovery: string[]
  reports: {url: string; published: string; excerpt?: string; vendor_response?: string}[]
  history: History[]
  related: Candidate[]
  facts: {publisher?: {name: string; employees: number | null; small_founder_led?: string; source: string};
    buyer?: {name: string; role: string; source: string}; commercial?: {evidence: string; source: string}}
}

function SourceLink({url, label = 'Source'}: {url: string; label?: string}) {
  return /^https:\/\//i.test(url) ? <a href={url} target="_blank" rel="noreferrer">{label}</a> : null
}

export function RescueQueue({params, edit}: {params: URLSearchParams; edit: (key: string, value: string) => void}) {
  const queue = params.get('queue') ?? 'recurring'
  const page = params.get('page') ?? '1'
  const q = params.get('q') ?? ''
  const query = useQuery({queryKey: ['rescue', queue, page, q], placeholderData: keepPreviousData,
    queryFn: () => request<{rows: Candidate[]; historical_enabled: boolean; page: Page}>(
      '/api/rescue/?' + new URLSearchParams({queue, page, q}).toString())})
  const client = useQueryClient()
  const selected = params.get('candidate') ?? ''
  const upload = useMutation({
    mutationFn: async ({file, id}: {file: File; id: string}) => {
      if (file.size > 500_000) throw new SyntaxError('Use an evidence JSON file smaller than 500 KB.')
      const data: unknown = JSON.parse(await file.text())
      return request<Candidate, unknown>('/api/rescue/' + encodeURIComponent(id) + '/', {method: 'POST', data})
    },
    onSuccess: () => client.invalidateQueries({queryKey: ['rescue']}),
  })
  const detail = useQuery({queryKey: ['rescue', selected], enabled: !!selected,
    queryFn: () => request<Evidence>('/api/rescue/' + encodeURIComponent(selected) + '/')})
  return <>
    <TextField select label="Rescue queue" value={queue} onChange={event => edit('queue', event.target.value)} sx={{minWidth: 200, mb: 2}}>
      {Object.entries(queues).map(([key, name]) => <MenuItem key={key} value={key}>{name}</MenuItem>)}
    </TextField>
    {queue === 'historical' && query.data && !query.data.historical_enabled &&
      <Alert severity="info" sx={{mb: 2}}>Historical instability is awaiting a verified six-month review source.</Alert>}
    {query.error && <LoadError error={messageFor(query.error, 'Could not load Rescue candidates.')} retry={() => void query.refetch()}/>}
    {query.data ? <>
      <DataTable columns={['Product', 'Company', 'Checked', 'Evidence']}>
        {query.data.rows.map(item => <TableRow key={item.id}>
          <TableCell>{item.name}</TableCell><TableCell>{item.company_id ?
            <Link to={'/companies/' + item.company_id + '/'}>{item.company}</Link> : 'Unverified'}</TableCell>
          <TableCell>{item.checked_on ? shortDate(item.checked_on) : 'Pending review'}</TableCell>
          <TableCell><Button onClick={() => { upload.reset(); edit('candidate', item.id) }}>View evidence</Button></TableCell>
        </TableRow>)}
        {!query.data.rows.length && <EmptyRow columns={4}>No products in this queue.</EmptyRow>}
      </DataTable>
      {query.data.page.pages > 1 && <Pagination page={query.data.page}/>}
    </> : query.isPending ? <Loading/> : null}
    <Dialog open={!!selected} fullWidth maxWidth="md" onClose={() => edit('candidate', '')}>
      <DialogTitle>{detail.data?.name ?? 'Rescue evidence'}</DialogTitle>
      <DialogContent dividers>
        {detail.error && <LoadError error={messageFor(detail.error, 'Could not load the evidence.')} retry={() => void detail.refetch()}/>}
        {detail.data ? <Stack spacing={2}>
          <EvidenceDetail item={detail.data} open={id => { upload.reset(); edit('candidate', id) }}/>
          {upload.isError && <Alert severity="error">{upload.error instanceof SyntaxError ?
            upload.error.message : messageFor(upload.error, 'Check the evidence fields and try again.')}</Alert>}
          {upload.isSuccess && <Alert severity="success">Evidence imported and qualification checked.</Alert>}
          <div><Button component="label" disabled={upload.isPending}>Import verified evidence
            <input hidden type="file" accept="application/json,.json" onChange={event => {
              const file = event.currentTarget.files?.[0]
              if (file) upload.mutate({file, id: selected})
              event.currentTarget.value = ''
            }}/>
          </Button></div>
        </Stack> :
          detail.isPending ? <Loading/> : null}
      </DialogContent>
    </Dialog>
  </>
}

function EvidenceDetail({item, open}: {item: Evidence; open: (id: string) => void}) {
  const {buyer, publisher, commercial} = item.facts
  const current = item.history[0]
  return <Stack spacing={2}>
    <div><strong>{queues[item.status]}</strong> {item.url && <SourceLink url={item.url} label="Product website"/>}
      {item.status === 'historical' && <div>Current instability unverified</div>}</div>
    {current && <div>
      <ul>{current.details.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
      {current.details.recurring.failure && <p>{current.details.recurring.failure} · {current.details.recurring.consequence}</p>}
      {current.details.recurring.comparison?.status === 'unavailable' && <p>Historical comparison unavailable.</p>}
      {current.details.recurring.comparison?.status === 'available' && <p>Review share · {current.details.recurring.comparison.recent}% recent · {current.details.recurring.comparison.previous}% earlier</p>}
    </div>}
    {(publisher || buyer || commercial) && <div><h3>Company evidence</h3>
      {publisher && <p>{publisher.name} · {publisher.employees ?? 'Headcount unknown'} {publisher.small_founder_led} <SourceLink url={publisher.source}/></p>}
      {buyer && <p>{buyer.name} · {buyer.role} <SourceLink url={buyer.source}/></p>}
      {commercial && <p>{commercial.evidence} <SourceLink url={commercial.source}/></p>}
    </div>}
    {item.reports.length > 0 && <div><h3>Verified reports</h3>
      {item.reports.map((report, index) => <div key={index}><p>{shortDate(report.published)} · <SourceLink url={report.url}/> {report.excerpt}</p>
        {report.vendor_response && <p>{report.vendor_response}</p>}</div>)}
    </div>}
    {item.discovery.length > 0 && <details><summary>Discovery links</summary>
      <ul>{[...new Set(item.discovery)].map(url => <li key={url}><SourceLink url={url} label={url}/></li>)}</ul>
    </details>}
    {item.related.map(product => <Button key={product.id} onClick={() => open(product.id)}>{product.name}</Button>)}
    {item.history.length > 1 && <details><summary>Decision history</summary><ul>{item.history.map((decision, index) =>
      <li key={index}>{shortDate(decision.checked_on)} · {queues[decision.status]} · {decision.details.reasons.join(' ')}</li>)}</ul></details>}
  </Stack>
}
