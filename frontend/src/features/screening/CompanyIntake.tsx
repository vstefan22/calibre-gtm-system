import { TableCell, TableRow } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { messageFor, request } from '../../shared/http'
import type { Page } from '../../shared/types'
import { DataTable, EmptyRow, LoadError, Loading, Pagination } from '../../shared/ui'

type Intake = {
  day: string
  mode: string
  state: string
  scheduled: boolean
  offers: { id: string; name: string; qualified: number; target: number; problem: string }[]
  provider_problem: string
  sync_pending: number
  sync_error: string
}

const intakePath = '/api/saas-intake/'
const intakeKey = ['company-intake']

export function CompanyIntake() {
  const client = useQueryClient()
  const status = useQuery({
    queryKey: intakeKey,
    queryFn: ({ signal }) => request<Intake>(intakePath, { signal }),
    refetchInterval: query => ['queued', 'running'].includes(query.state.data?.state ?? '') ? 2000 : 15000,
  })
  const start = useMutation({
    mutationFn: () => request<Intake, object>(intakePath, { method: 'POST', data: {} }),
    onSuccess: data => {
      client.setQueryData(intakeKey, data)
      void client.invalidateQueries({ queryKey: intakeKey })
    },
  })
  const data = status.data
  return <section aria-labelledby="company-intake-title">
    <h2 id="company-intake-title">Company screening</h2>
    <p><Link to="/screening/results/">Screening results</Link> · <Link to="/screening/excluded/">Excluded companies</Link></p>
    {data ? <>
      <p>{data.mode === 'simulation' ? 'Simulation. ' : ''}{data.scheduled ? 'Weekdays at 10:00 CET.' : 'Manual runs.'}</p>
      <button type="button" disabled={start.isPending || ['queued', 'running', 'complete'].includes(data.state)}
        onClick={() => start.mutate()}>Run screening now</button>
      <p aria-live="polite">{data.day} · {{
        idle: 'Ready', queued: 'Queued', running: 'Running', incomplete: 'Incomplete', complete: 'Complete',
      }[data.state]}</p>
      <dl className="facts">{data.offers.map(offer => <div key={offer.id}>
        <dt>{offer.name}</dt><dd>{offer.qualified}/{offer.target} qualified{offer.problem && <p>{offer.problem}</p>}</dd>
      </div>)}</dl>
      {data.sync_pending > 0 && <p>Apollo list updates pending: {data.sync_pending}</p>}
      {data.provider_problem && <p role="alert">{data.provider_problem}</p>}
      {data.sync_error && <p role="alert">{data.sync_error}</p>}
    </> : !status.error && <Loading/>}
    {status.error && <LoadError error={messageFor(status.error, 'Could not load screening progress.')}
      retry={() => void status.refetch()}/>}
    {start.error && <p role="alert">{messageFor(start.error, 'Could not start screening.')}</p>}
  </section>
}

type LogPage = {
  rows: { name: string; reason: string }[]
  page: Page
}

export function ScreeningLog({ excluded = false }: { excluded?: boolean }) {
  const [params] = useSearchParams()
  const page = params.get('page') || '1'
  const kind = excluded ? 'exclusions' : 'screening'
  const log = useQuery({
    queryKey: [...intakeKey, kind, page],
    queryFn: ({ signal }) => request<LogPage>(intakePath + kind + '/?' + new URLSearchParams({ page }), { signal }),
  })
  return <>
    <header className="page-head"><h1>{excluded ? 'Excluded companies' : 'Screening results'}</h1></header>
    <p><Link to="/operations/">Company screening</Link> · {excluded ?
      <Link to="/screening/results/">Screening results</Link> : <Link to="/screening/excluded/">Excluded companies</Link>}</p>
    {log.error ? <LoadError error={messageFor(log.error, 'Could not load companies.')} retry={() => void log.refetch()}/> :
      !log.data ? <Loading/> : <>
        <DataTable columns={['Company name', 'Reason']}>
          {log.data.rows.length ? log.data.rows.map((row, i) =>
            <TableRow key={i}><TableCell>{row.name}</TableCell><TableCell>{row.reason}</TableCell></TableRow>
          ) : <EmptyRow columns={2}>No companies to show.</EmptyRow>}
        </DataTable>
        {log.data.page.pages > 1 && <Pagination page={log.data.page}/>}
      </>}
  </>
}
