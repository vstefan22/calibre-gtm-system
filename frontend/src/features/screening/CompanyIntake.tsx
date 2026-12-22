import { TableCell, TableRow } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { messageFor, request } from '../../shared/http'
import type { Page } from '../../shared/types'
import { DataTable, EmptyRow, eventTime, LoadError, Loading, Pagination } from '../../shared/ui'

type Intake = {
  day: string
  mode: string
  state: string
  scheduled: boolean
  run_id: string | null
  generation: string | null
  phase: string
  cancelled: boolean
  offers: { id: string; name: string; qualified: number; target: number; saved: number; problem: string;
    saved_crossovers: number; manual_qualified: number }[]
  manual_review_pending: number
  requests: Record<string, number>
  uncertain_credits: number
  retries: number
  credits: Record<string, { reported: number | null; estimated: number | null }>
  provider_problem: string
  sync_pending: number
  sync_error: string
}

const intakePath = '/api/saas-intake/'
const intakeKey = ['company-intake']
const phases: Record<string, string> = {
  apollo_lists: 'Loading Apollo company lists', apollo_search: 'Fetching Apollo companies',
  theirstack: 'Checking technology in TheirStack', apollo_sync: 'Syncing Apollo company lists',
}
const requestLabels: Record<string, string> = {
  apollo_lists: 'Apollo list requests', apollo_search: 'Apollo search requests',
  theirstack: 'TheirStack batches', apollo_sync: 'Apollo sync requests',
}

export function CompanyIntake() {
  const client = useQueryClient()
  const status = useQuery({
    queryKey: intakeKey,
    queryFn: ({ signal }) => request<Intake>(intakePath, { signal }),
    refetchInterval: query => ['queued', 'running'].includes(query.state.data?.state ?? '') ? 2000 : 30000,
  })
  const start = useMutation({
    mutationFn: (data: object) => request<Intake, object>(intakePath, { method: 'POST', data }),
    onSuccess: data => {
      client.setQueryData(intakeKey, data)
      void client.invalidateQueries({ queryKey: intakeKey })
    },
    onError: () => void client.invalidateQueries({ queryKey: intakeKey }),
  })
  const data = status.data
  const active = data && ['queued', 'running'].includes(data.state)
  return <section aria-labelledby="company-intake-title">
    <h2 id="company-intake-title">Company screening</h2>
    <p><Link to="/screening/manual-review/">Manual company review{data ? ` (${data.manual_review_pending})` : ''}</Link>
      {' · '}<Link to="/screening/apollo-candidates/">Apollo candidates</Link> · <Link to="/screening/results/">Screening results</Link> · <Link to="/screening/excluded/">Excluded companies</Link></p>
    {data ? <>
      <p>{data.mode === 'simulation' ? 'Simulation. ' : 'Live company screening. '}{data.scheduled ? 'Weekdays at 10:00 CET.' : 'Manual runs.'}</p>
      <button type="button" disabled={start.isPending}
        onClick={() => start.mutate(active ? {
          action: 'cancel', run_id: data.run_id, generation: data.generation,
        } : {key:crypto.randomUUID()})}>{active ? 'Cancel screening' : 'Run screening now'}</button>
      {data.uncertain_credits>0 && <p role="alert">{data.uncertain_credits} credits reserved for unresolved requests.</p>}
      {data.cancelled && <p>Screening cancelled. Saved results are available for the next run.</p>}
      <p aria-live="polite">{data.day} · {{
        idle: 'Ready', queued: 'Queued', running: 'Running', incomplete: 'Incomplete', complete: data.sync_pending ? 'Screening complete, sync pending' : 'Complete',
      }[data.state]}{data.phase && phases[data.phase] ? ' · ' + phases[data.phase] : ''}</p>
      <dl className="facts">{data.offers.map(offer => <div key={offer.id}>
        <dt>{offer.name}</dt><dd>{offer.qualified}/{offer.target} qualified · {offer.saved} saved for screening
          <div>{offer.saved_crossovers} routed and waiting · {offer.manual_qualified} manually qualified today</div>
          {offer.problem && <p>{offer.problem}</p>}</dd>
      </div>)}</dl>
      {data.run_id && <dl className="facts">
        {Object.entries(requestLabels).map(([kind, label]) =>
          <div key={kind}><dt>{label}</dt><dd>{data.requests[kind] ?? 0}</dd></div>)}
        <div><dt>Retries</dt><dd>{data.retries}</dd></div>
        {(['apollo_search', 'theirstack'] as const).map(kind => {
          const credits = data.credits[kind]
          return credits && <div key={kind}><dt>{kind === 'theirstack' ? 'TheirStack credits' : 'Apollo search credits'}</dt>
            <dd>Reported {credits.reported ?? 'unavailable'} · Estimated {credits.estimated ?? 'unavailable'}</dd></div>
        })}
      </dl>}
      {data.sync_pending > 0 && <p>Apollo list updates pending: {data.sync_pending}</p>}
      {data.provider_problem && <p role="alert">{data.provider_problem}</p>}
      {data.sync_error && <p role="alert">{data.sync_error}</p>}
    </> : !status.error && <Loading/>}
    {status.error && <LoadError error={messageFor(status.error, 'Could not load screening progress.')}
      retry={() => void status.refetch()}/>}
    {start.error && <p role="alert">{messageFor(start.error, 'Could not update the screening run.')}</p>}
  </section>
}

type ManualReview = {
  id: string
  company_name: string
  domain: string
  source_offer: string
  proposed_offer: string
  missing_facts: string[]
  signals: Record<string, { status: string }>
  apollo: { company: unknown; filters: unknown; fetched_at: string }
}

const offerNames: Record<string, string> = { fit: 'Free Fit Check', prebuilt: 'Prebuilt' }
const signalStates: Record<string, string> = { detected: 'Detected', not_detected: 'Not detected', unknown: 'Unknown' }

export function ManualCompanyReview() {
  const [params] = useSearchParams()
  const [notice, setNotice] = useState('')
  const client = useQueryClient()
  const page = params.get('page') || '1'
  const review = useQuery({
    queryKey: [...intakeKey, 'manual-review', page],
    queryFn: ({ signal }) => request<{ rows: ManualReview[]; page: Page }>(
      intakePath + 'manual-review/?' + new URLSearchParams({ page }), { signal },
    ),
  })
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: 'qualify' | 'disqualify' }) =>
      request<{ status: string }, { decision: string }>(intakePath + 'manual-review/' + id + '/decision/',
        { method: 'POST', data: { decision } }),
    onSuccess: ({ status }) => setNotice(status === 'qualified' ? 'Company qualified and added to CRM.' : 'Company disqualified.'),
    onSettled: () => void client.invalidateQueries({ queryKey: intakeKey }),
  })
  return <>
    <header className="page-head"><h1>Manual company review</h1></header>
    <p><Link to="/operations/">Company screening</Link></p>
    <p>Review the missing facts before choosing Qualify. Your decision is recorded separately from the automated run.</p>
    {notice && <p role="status">{notice}</p>}
    {decide.error && <p role="alert">{messageFor(decide.error, 'Could not save the manual decision.')}</p>}
    {review.error ? <LoadError error={messageFor(review.error, 'Could not load companies for review.')}
      retry={() => void review.refetch()} /> : !review.data ? <Loading /> : <>
      <DataTable columns={['Company', 'Offer', 'Technology evidence', 'Missing facts', 'Decision']}>
        {review.data.rows.length ? review.data.rows.map(row => <TableRow key={row.id}>
          <TableCell>{row.company_name}<div>{row.domain}</div>
            <details>
              <summary>Apollo evidence</summary>
              <div>{eventTime(row.apollo.fetched_at)}</div>
              <pre style={{ overflow: 'auto' }}>{JSON.stringify(row.apollo, null, 2)}</pre>
            </details>
          </TableCell>
          <TableCell>{offerNames[row.proposed_offer]}<div>Found through {offerNames[row.source_offer]}</div></TableCell>
          <TableCell>Salesforce · {signalStates[row.signals.salesforce?.status] || 'Unknown'}
            <div>Monday.com · {signalStates[row.signals.monday?.status] || 'Unknown'}</div>
          </TableCell>
          <TableCell>{row.missing_facts.map(fact => <div key={fact}>{fact}</div>)}</TableCell>
          <TableCell>
            <button type="button" disabled={decide.isPending}
              onClick={() => decide.mutate({ id: row.id, decision: 'qualify' })}>Qualify</button>
            {' '}
            <button type="button" disabled={decide.isPending}
              onClick={() => decide.mutate({ id: row.id, decision: 'disqualify' })}>Disqualify</button>
          </TableCell>
        </TableRow>) : <EmptyRow columns={5}>No companies awaiting manual review.</EmptyRow>}
      </DataTable>
      {review.data.page.pages > 1 && <Pagination page={review.data.page}/>}
    </>}
  </>
}

type StoredCompany = {
  id: string; name: string; domain: string; offer: string; fetched_at: string; state: string; reason: string
}

function FetchedCompany({ id }: { id: string }) {
  const entry = useQuery({
    queryKey: [...intakeKey, 'candidate', id],
    queryFn: ({ signal }) => request<{ company: unknown; filters: unknown; reason: string; page_problem: string }>(
      intakePath + 'candidates/' + id + '/', { signal },
    ),
  })
  if (entry.error) return <LoadError error={messageFor(entry.error, 'Could not load Apollo data.')}
    retry={() => void entry.refetch()} />
  if (!entry.data) return <Loading />
  return <>
    {entry.data.reason && <p>{entry.data.reason}</p>}
    {entry.data.page_problem && entry.data.page_problem !== entry.data.reason && <p>{entry.data.page_problem}</p>}
    <h3>Company data</h3><pre style={{ overflow: 'auto' }}>{JSON.stringify(entry.data.company, null, 2)}</pre>
    <h3>Apollo filters</h3><pre style={{ overflow: 'auto' }}>{JSON.stringify(entry.data.filters, null, 2)}</pre>
  </>
}

export function ApolloCandidates() {
  const [params] = useSearchParams()
  const [selected, setSelected] = useState<string | null>(null)
  const page = params.get('page') || '1'
  const list = useQuery({
    queryKey: [...intakeKey, 'candidates', page],
    queryFn: ({ signal }) => request<{ rows: StoredCompany[]; page: Page }>(
      intakePath + 'candidates/?' + new URLSearchParams({ page }), { signal },
    ),
  })
  return <>
    <header className="page-head"><h1>Apollo candidates</h1></header>
    <p><Link to="/operations/">Company screening</Link></p>
    {list.error ? <LoadError error={messageFor(list.error, 'Could not load Apollo candidates.')}
      retry={() => void list.refetch()} /> : !list.data ? <Loading /> : <>
      <DataTable columns={['Company', 'Offer', 'Fetched', 'Status']}>
        {list.data.rows.length ? list.data.rows.map(row => <TableRow key={row.id}>
          <TableCell><button type="button" aria-expanded={selected === row.id}
            onClick={() => setSelected(selected === row.id ? null : row.id)}>{row.name || row.domain || 'Company details'}</button>
            {row.domain && <div>{row.domain}</div>}
            {selected === row.id && <FetchedCompany id={row.id} />}
          </TableCell>
          <TableCell>{row.offer}</TableCell><TableCell>{eventTime(row.fetched_at)}</TableCell>
          <TableCell>{row.state}{row.reason && <div>{row.reason}</div>}</TableCell>
        </TableRow>) : <EmptyRow columns={4}>No Apollo companies have been saved.</EmptyRow>}
      </DataTable>
      {list.data.page.pages > 1 && <Pagination page={list.data.page} />}
    </>}
  </>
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
