import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { Alert, Button, Drawer, LinearProgress } from '@mui/material'
import { request, messageFor } from '../../shared/http'
import './drupal.css'

const api = '/api/drupal/'
const labels: Record<string, string> = {
  imported: 'Queued',
  screening: 'Screening',
  retry: 'Retry scheduled',
  refresh: 'Refresh required',
  budget: 'AI paused',
  qualified: 'Qualified',
  review: 'Needs review',
  rejected: 'Rejected',
  excluded: 'Excluded',
  released: 'Released',
  cancelled: 'Cancelled',
}
type Options = {
  mode: string
  paused: boolean
  scheduled: boolean
  model: string
  daily: number
  per_import: number
  concurrency: number
  pages: number
  interval: number
}
type Dashboard = {
  options: Options
  counts: Record<string, number>
  provider: string
  models: string[]
  rows: { total: number; processed: number }
  released: number
  spend: number
  reserved: number
  cost_per_qualified: number | null
  date: string
}
type Site = {
  id: string
  name: string
  url: string
  final: string
  country: string
  status: string
  reason: string
  checked: string
  due: string
  version: number
}
type Batch = {
  id: string
  name: string
  created_at: string
  total: number
  processed: number
  errors: number
  duplicates: number
  cancelled: boolean
}
type Details = Site & {
  company: string
  imports: unknown[]
  usage: unknown[]
  reviews: unknown[]
  decisions: {
    id: string
    created_at: string
    status: string
    reason: string
    evidence: { assessment?: string; markers?: string[]; result?: { checks: Record<string, { label: string; status: string }> } }
  }[]
  assessments: {
    id: string
    model: string
    sources: string[]
    result: { reason: string; quotes: { quote: string; field: string; page: number }[] }
  }[]
  fetches: { id: string; status: number; url: string; detail: string }[]
}
type Preview = {
  headers: string[]
  column: number | null
  samples: string[][]
  total: number
  maximum: number | null
}
type Listing<T> = { rows: T[]; page: number; pages: number; total: number }
type Send = (url: string, data: unknown) => Promise<void>
const fmt = (n: number) => (n || 0).toLocaleString()
const when = (value: string) => (value ? new Date(value).toLocaleString() : '—')
const money = (n: number) => '$' + n.toFixed(4)
function useRead<T>(url: string) {
  return useQuery({
    queryKey: ['drupal', url],
    queryFn: () => request<T>(api + url),
    refetchInterval: 5000,
    enabled: !!url,
  })
}

export function Progress({ data }: { data: Dashboard }) {
  const { counts, rows, options } = data
  const total = Object.values(counts).reduce((sum, n) => sum + n, 0)
  const pending = ['imported', 'screening', 'retry', 'refresh', 'budget', 'cancelled'].reduce(
    (n, k) => n + (counts[k] || 0),
    0,
  )
  return (
    <div className="d7-progress">
      <div>
        <strong>
          {fmt(total - pending)} of {fmt(total)} websites screened
        </strong>
        <span>
          {fmt(rows.processed)} of {fmt(rows.total)} input rows processed
        </span>
      </div>
      <LinearProgress
        variant="determinate"
        value={total ? ((total - pending) * 100) / total : 0}
        aria-label="Websites screened"
      />
      <div>
        <span>
          {fmt(counts.screening)} running · {fmt(counts.retry)} awaiting retry · {fmt(counts.budget)} awaiting
          AI
        </span>
        <span>
          {fmt(data.released)} / 10 released today ·{' '}
          {options.scheduled ? 'Weekdays at 10:00 CET' : 'Schedule off'}
        </span>
      </div>
      <div>
        <span>
          AI · {data.provider} · {money(data.spend)} spent today · {money(data.reserved)} reserved
        </span>
        <span>
          Daily limit ${(options.daily / 100).toFixed(2)} · Per qualified company{' '}
          {data.cost_per_qualified === null ? '—' : money(data.cost_per_qualified)}
        </span>
      </div>
    </div>
  )
}

function Upload({ send }: { send: Send }) {
  const [file, setFile] = useState<File>()
  const [preview, setPreview] = useState<Preview>()
  const [column, setColumn] = useState('')
  const [error, setError] = useState('')
  async function load(f?: File) {
    setFile(f)
    setPreview(undefined)
    setError('')
    if (!f) return
    const data = new FormData()
    data.set('file', f)
    try {
      const p = await request<Preview, FormData>(api + 'imports/preview/', { method: 'POST', data })
      setPreview(p)
      setColumn(String(p.column ?? ''))
    } catch (e) {
      setError(messageFor(e, 'Unable to preview CSV.'))
    }
  }
  return (
    <>
      <h2>Import websites</h2>
      <p>Choose a UTF-8 CSV with a header row, up to 100,000 rows and 50 MB.</p>
      <input aria-label="CSV file" type="file" accept=".csv" onChange={(e) => void load(e.target.files?.[0])} />
      {error && <Alert severity="error">{error}</Alert>}
      {preview && file && (
        <>
          <p>
            {fmt(preview.total)} rows · Maximum AI estimate{' '}
            {preview.maximum === null ? 'unavailable' : money(preview.maximum)}
          </p>
          <label>
            Website column
            <select value={column} onChange={(e) => setColumn(e.target.value)}>
              <option value="">Select column</option>
              {preview.headers.map((h, i) => (
                <option key={i} value={i}>
                  {h}
                </option>
              ))}
            </select>
          </label>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  {preview.headers.map((h, i) => (
                    <th key={i}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.samples.map((row, i) => (
                  <tr key={i}>
                    {row.map((v, j) => (
                      <td key={j}>{v}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Button
            variant="contained"
            disabled={!column}
            onClick={() => {
              const form = new FormData()
              form.set('file', file)
              form.set('column', column)
              void send('imports/', form)
            }}
          >
            Import {fmt(preview.total)} rows
          </Button>
        </>
      )}
    </>
  )
}

function Settings({ data, send }: { data: Dashboard; send: Send }) {
  const o = data.options
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        const form = new FormData(e.currentTarget)
        void send('settings/', {
          ...Object.fromEntries(form),
          scheduled: form.has('scheduled'),
          daily: Math.round(Number(form.get('daily')) * 100),
          per_import: Math.round(Number(form.get('per_import')) * 100),
        })
      }}
    >
      <h2>Screening settings</h2>
      <label>
        <input type="checkbox" name="scheduled" defaultChecked={o.scheduled} /> Release up to ten companies on
        weekdays at 10:00 CET
      </label>
      <p>
        Release requires evidence from the last seven days, verified Drupal 7 and a substantive organization
        site in the US, UK, Canada or Australia.
      </p>
      <label>
        AI model
        <select name="model" defaultValue={o.model}>
          <option value="">Paid AI off</option>
          {data.models.map((m) => (
            <option key={m}>{m}</option>
          ))}
        </select>
      </label>
      <label>
        Daily limit (USD)
        <input required type="number" min="0" step="0.01" name="daily" defaultValue={o.daily / 100} />
      </label>
      <label>
        Per import (USD)
        <input required type="number" min="0" step="0.01" name="per_import" defaultValue={o.per_import / 100} />
      </label>
      <label>
        Concurrent websites
        <input required type="number" name="concurrency" min="1" max="8" defaultValue={o.concurrency} />
      </label>
      <label>
        Pages per website
        <input required type="number" name="pages" min="1" max="6" defaultValue={o.pages} />
      </label>
      <label>
        Seconds between requests
        <input required type="number" name="interval" min="2" max="30" defaultValue={o.interval} />
      </label>
      <Button variant="contained" type="submit">
        Save settings
      </Button>
    </form>
  )
}

function Evidence({ id, send, date }: { id: string; send: Send; date: string }) {
  const { data: c, error } = useRead<Details>('candidates/' + id + '/')
  const [action, setAction] = useState('rescreen')
  if (!c) return <p>{error ? 'Could not load evidence.' : 'Loading evidence…'}</p>
  const decision = c.status === 'released' ? c.decisions[1] : c.decisions[0]
  const currentAssessment = c.assessments.find((a) => a.id === decision?.evidence.assessment)
  return (
    <>
      <h2>{c.name || c.url}</h2>
      <p>
        {labels[c.status]} · {c.reason}
      </p>
      <p>
        <a href={c.final || c.url} target="_blank" rel="noreferrer">
          {c.final || c.url}
        </a>
      </p>
      {c.company && <Link to={'/companies/' + c.company + '/'}>Open company</Link>}
      {decision?.evidence.markers && (
        <p><strong>Generator</strong> · {decision.evidence.markers.join(' · ') || 'No explicit marker'}</p>
      )}
      {decision?.evidence.result && (
        <>
          <h3>Qualification checks</h3>
          {Object.entries(decision.evidence.result.checks).map(([k, v]) => (
            <p key={k}>
              <b>{v.status}</b> · {v.label}
            </p>
          ))}
        </>
      )}
      {(currentAssessment ? [currentAssessment] : []).map((a) => (
        <div key={a.id}>
          <h3>AI assessment · {a.model}</h3>
          <p>{a.result.reason}</p>
          {a.result.quotes.map((q, i) => (
            <p key={i}>
              <strong>{q.field}</strong> · {q.quote}{' '}
              <a href={a.sources[q.page]} target="_blank" rel="noreferrer">
                Source
              </a>
            </p>
          ))}
        </div>
      ))}
      <h3>Screening history</h3>
      {c.decisions.map((d) => (
        <details key={d.id}>
          <summary>
            {when(d.created_at)} · {labels[d.status]} · {d.reason}
          </summary>
          <pre>{JSON.stringify(d.evidence, null, 2)}</pre>
        </details>
      ))}
      <details>
        <summary>Page requests ({c.fetches.length})</summary>
        {c.fetches.map((f) => (
          <p key={f.id}>
            {f.status || f.detail} · {f.url}
          </p>
        ))}
      </details>
      <details>
        <summary>Source rows, assessments, reviews and costs</summary>
        <pre>
          {JSON.stringify(
            { imports: c.imports, reviews: c.reviews, usage: c.usage, assessments: c.assessments },
            null,
            2,
          )}
        </pre>
      </details>
      {!['released', 'screening', 'cancelled'].includes(c.status) && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const form = new FormData(e.currentTarget)
            void send('candidates/' + id + '/review/', {
              ...Object.fromEntries(form),
              action,
              version: c.version,
              documented: form.has('documented'),
            })
          }}
        >
          <h3>Review website</h3>
          <select aria-label="Review action" value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="rescreen">Re-screen</option>
            <option value="correct">Add evidence</option>
            <option value="reject">Reject</option>
            <option value="exclude">Exclude</option>
            <option value="reconcile">Confirm AI request reconciled</option>
          </select>
          {action === 'correct' && (
            <>
              <label>
                Source URL
                <input name="source" required />
              </label>
              <label>
                Observed on
                <input type="date" required name="observed" defaultValue={date} max={date} />
              </label>
              <label>
                Supporting excerpt
                <textarea required name="excerpt" />
              </label>
              <label>
                <input name="documented" type="checkbox" /> Current owner documentation confirms Drupal 7 on
                this exact property
              </label>
              <label>
                Corrected organization
                <input name="name" />
              </label>
              <label>
                HQ country code
                <input maxLength={2} name="country" placeholder="GB" />
              </label>
            </>
          )}
          <label>
            Explanation
            <textarea name="reason" required />
          </label>
          <Button type="submit" variant="contained">
            Save review
          </Button>
        </form>
      )}
    </>
  )
}

export default function Drupal() {
  const client = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [panel, setPanel] = useState(() => params.get('property') || '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const { data, error: loadError } = useRead<Dashboard>('dashboard/')
  const imports = params.get('view') === 'imports'
  const query = params.toString()
  const sites = useRead<Listing<Site>>(imports ? '' : 'candidates/?' + query)
  const batches = useRead<Listing<Batch>>(imports ? 'imports/?' + query : '')
  const list = imports ? batches.data : sites.data
  function edit(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (key !== 'page') next.delete('page')
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: true })
  }
  function open(value: string) {
    if (params.has('property')) edit('property', '')
    setPanel(value)
    setError('')
    setNotice('')
  }
  async function send(url: string, body: unknown) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await request<{ total?: number }, unknown>(api + url, { method: 'POST', data: body })
      open('')
      if (result.total) {
        setParams({ view: 'imports' })
        setNotice(
          'Queued ' + fmt(result.total) + ' rows. Check the import for duplicates and invalid websites.',
        )
      } else setNotice(url === 'release/' ? 'Release queued for the worker.' : 'Saved.')
      await client.invalidateQueries({ queryKey: ['drupal'] })
    } catch (e) {
      setError(messageFor(e, 'Request failed. Please retry.'))
    } finally {
      setBusy(false)
    }
  }
  if (!data) return <p>{loadError ? 'Unable to load Drupal screening.' : 'Loading Drupal screening…'}</p>
  const paused = data.options.paused
  const status = params.get('status') || ''
  return (
    <div className="d7">
      <header className="page-head">
        <Link to="/operations/">Operations</Link>
        <h1>Drupal 7 migration</h1>
        {data.options.mode === 'simulation' && (
          <p>
            Simulation accepts reserved .example websites only. Try archive.example, hidden.example or
            personal.example.
          </p>
        )}
      </header>
      <div className="d7-row">
        <Button variant="contained" onClick={() => open('csv')}>
          Import CSV
        </Button>
        <Button variant="outlined" onClick={() => open('add')}>
          Add websites
        </Button>
        <Button
          variant="text"
          disabled={busy}
          onClick={() => void send('controls/', { action: paused ? 'resume' : 'pause' })}
        >
          {paused ? 'Resume screening' : 'Pause screening'}
        </Button>
        {!paused && data.counts.budget > 0 && (
          <Button onClick={() => void send('controls/', { action: 'resume' })}>Retry AI queue</Button>
        )}
        <Button
          variant="outlined"
          disabled={busy || paused || data.released >= 10}
          onClick={() => void send('release/', {})}
        >
          Release to CRM
        </Button>
        <Button variant="text" onClick={() => open('settings')}>
          Settings
        </Button>
      </div>
      {paused && <Alert severity="warning">Screening is paused. In-flight requests can finish.</Alert>}
      {error && !panel && <Alert severity="error">{error}</Alert>}
      {notice && <Alert severity="success">{notice}</Alert>}
      <Progress data={data} />
      <nav className="d7-tabs" aria-label="Drupal screening">
        <button aria-pressed={!imports && !status} onClick={() => setParams({})}>
          All websites
        </button>
        <button aria-pressed={imports} onClick={() => setParams({ view: 'imports' })}>
          Imports
        </button>
        {['qualified', 'review', 'rejected', 'excluded', 'released'].map((k) => (
          <button key={k} aria-pressed={status === k} onClick={() => setParams({ status: k })}>
            {labels[k]} <b>{fmt(data.counts[k])}</b>
          </button>
        ))}
      </nav>
      {!imports && (
        <div className="d7-row">
          <input
            aria-label="Search websites"
            placeholder="Company or URL"
            value={params.get('q') || ''}
            onChange={(e) => edit('q', e.target.value)}
          />
          <select aria-label="Status" value={status} onChange={(e) => edit('status', e.target.value)}>
            <option value="">All statuses</option>
            {Object.entries(labels).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <input
            aria-label="Country code"
            placeholder="HQ code"
            size={8}
            maxLength={2}
            value={params.get('country') || ''}
            onChange={(e) => edit('country', e.target.value.toUpperCase())}
          />
          <input
            aria-label="Reason"
            placeholder="Filter by reason"
            value={params.get('reason') || ''}
            onChange={(e) => edit('reason', e.target.value)}
          />
          <select
            aria-label="Sort"
            value={params.get('sort') || ''}
            onChange={(e) => edit('sort', e.target.value)}
          >
            <option value="">Newest first</option>
            <option value="created_at">Oldest first</option>
            <option value="url">Website A–Z</option>
            <option value="name">Company A–Z</option>
            <option value="qualified">Qualification date</option>
          </select>
          {params.has('batch') && <button onClick={() => edit('batch', '')}>Clear import filter</button>}
          <a href={api + 'export/?' + query}>Export CSV</a>
        </div>
      )}
      {(sites.error || batches.error) && (
        <Alert severity="error">Unable to load records. Clear filters or retry.</Alert>
      )}
      <div className="table-wrap">
        <table>
          {imports ? (
            <>
              <thead>
                <tr>
                  <th>Source</th>
                  <th>Rows processed</th>
                  <th>Duplicate</th>
                  <th>Invalid</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {batches.data?.rows.map((b) => (
                  <tr key={b.id}>
                    <td>
                      <button onClick={() => setParams({ batch: b.id })}>{b.name}</button>
                      <br />
                      <small>{when(b.created_at)}</small>
                    </td>
                    <td>
                      {fmt(b.processed)} / {fmt(b.total)}
                    </td>
                    <td>{b.duplicates}</td>
                    <td>{b.errors}</td>
                    <td>
                      <a href={api + 'export/?errors=' + b.id}>Row report</a> ·{' '}
                      {b.cancelled ? (
                        <button onClick={() => void send('controls/', { action: 'restart', batch: b.id })}>
                          Restart cancelled import
                        </button>
                      ) : (
                        <button
                          onClick={() => {
                            if (
                              confirm(
                                'Stop pending work for this import? Completed decisions will be retained.',
                              )
                            )
                              void send('controls/', { action: 'cancel', batch: b.id })
                          }}
                        >
                          Cancel
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </>
          ) : (
            <>
              <thead>
                <tr>
                  <th>Website</th>
                  <th>HQ</th>
                  <th>Decision</th>
                  <th>Reason</th>
                  <th>Verified / next retry</th>
                </tr>
              </thead>
              <tbody>
                {sites.data?.rows.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <button onClick={() => open(c.id)}>{c.name || c.url}</button>
                      {c.name && (
                        <>
                          <br />
                          <small>{c.url}</small>
                        </>
                      )}
                    </td>
                    <td>{c.country || '—'}</td>
                    <td>
                      <span
                        className={
                          'status ' +
                          (['qualified', 'released'].includes(c.status)
                            ? 'pass'
                            : c.status === 'review'
                              ? 'held'
                              : '')
                        }
                      >
                        {labels[c.status]}
                      </span>
                    </td>
                    <td>{c.reason || 'Awaiting screening'}</td>
                    <td>{when(c.status === 'retry' ? c.due : c.checked)}</td>
                  </tr>
                ))}
              </tbody>
            </>
          )}
        </table>
        {list?.total === 0 && <p>No records here yet. Import a CSV, add websites or change the filters.</p>}
      </div>
      {list && (
        <div className="d7-row">
          <span>
            {fmt(list.total)} results · Page {list.page} of {list.pages}
          </span>
          <Button disabled={list.page <= 1} onClick={() => edit('page', String(list.page - 1))}>
            Previous
          </Button>
          <Button disabled={list.page >= list.pages} onClick={() => edit('page', String(list.page + 1))}>
            Next
          </Button>
        </div>
      )}
      <Drawer anchor="right" open={!!panel} onClose={() => open('')}>
        <div className="d7 d7-panel">
          <Button onClick={() => open('')}>Close</Button>
          {error && <Alert severity="error">{error}</Alert>}
          <fieldset disabled={busy}>
            {panel === 'csv' ? (
              <Upload send={send} />
            ) : panel === 'add' ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  void send('websites/', Object.fromEntries(new FormData(e.currentTarget)))
                }}
              >
                <h2>Add websites</h2>
                <label>
                  One domain or URL per line
                  <textarea name="urls" required rows={9} placeholder="archive.example" />
                </label>
                <Button type="submit" variant="contained">
                  Queue websites
                </Button>
              </form>
            ) : panel === 'settings' ? (
              <Settings data={data} send={send} />
            ) : panel ? (
              <Evidence key={panel} id={panel} send={send} date={data.date} />
            ) : null}
          </fieldset>
        </div>
      </Drawer>
    </div>
  )
}
