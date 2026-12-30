import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Alert, Button, Chip, MenuItem, Stack, TextField, Typography } from '@mui/material'
import { request, messageFor } from '../../shared/http'

type Job = {
  id: string
  company: string
  name: string
  offer: string
  state: string
  ready: boolean
  reason: string
  selected: number
  workflow: string
  context?: { buying_company?: string; buying_domain?: string }
}
type Metrics = Record<string, number>
type Dashboard = {
  states: { state: string; total: number }[]
  roster: { selected: number; total: number }[]
  total: number
  ready: number
  jobs: Job[]
  settings: Metrics & { paused: boolean }
  credits: Record<string, Metrics>
  usage: { kind: string; state: string; requests: number; reserved: number; consumed: number }[]
}
type Strategy = { offer: string; version: number; rules: object }
type Buyer = {
  id: string
  name: string
  role: string
  position: number | null
  active: boolean
  excluded: boolean
  email: string
  email_status: string
  phone: string
  phone_status: string
  linkedin: string
  decision: {
    version: number
    override: string
    source: string
    verified_at: string
    responsibilities: string[]
    rationale: string
    matched: string
    evidence?: { excerpt: string }
  }
}
type Detail = Job & { buyers: Buyer[]; usage: Dashboard['usage']; history: { kind: string; at: string }[] }
const root = '/api/contacts/'
const label = (s: string) => s.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())

function useContacts<T>(path: string, poll = false) {
  return useQuery({
    queryKey: ['contacts', path],
    queryFn: () => request<T>(root + path),
    refetchInterval: poll ? 15000 : false,
    retry: false,
  })
}
function useAction() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ path, data = {} }: { path: string; data?: object }) =>
      request<Metrics, object>(root + path + '/', {
        method: 'POST',
        data: { key: crypto.randomUUID(), ...data },
      }),
    onSuccess: () => client.invalidateQueries(),
  })
}
function Feedback({ action }: { action: ReturnType<typeof useAction> }) {
  if (action.error)
    return <Alert severity="error">{messageFor(action.error, 'Could not save this change.')}</Alert>
  if (action.isSuccess)
    return <Alert severity="success">Saved. Queued changes appear after the contact worker runs.</Alert>
  return null
}
function MetricsList({ values }: { values: Metrics }) {
  return (
    <dl className="facts">
      {Object.entries(values).map(([k, v]) => (
        <div key={k}>
          <dt>{label(k)}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  )
}
function Strategies() {
  const strategies = useContacts<Strategy[]>('strategies/')
  const action = useAction()
  const [error, setError] = useState('')
  return (
    <details>
      <summary>Buyer hierarchies and contextual rules</summary>
      <p>
        Each line in a hierarchy contains equivalent titles separated by |. Saving creates a new version for
        subsequent decisions.
      </p>
      {strategies.data?.map((s) => (
        <form
          key={s.offer + s.version}
          onSubmit={(e) => {
            e.preventDefault()
            try {
              const rules = JSON.parse(String(new FormData(e.currentTarget).get('rules')))
              setError('')
              action.mutate({ path: 'strategies', data: { ...s, rules } })
            } catch {
              setError('Check the JSON syntax.')
            }
          }}
        >
          <details>
            <summary>
              {label(s.offer)} · version {s.version}
            </summary>
            <TextField
              fullWidth
              multiline
              rows={12}
              label="Selection rules"
              name="rules"
              defaultValue={JSON.stringify(s.rules, null, 2)}
            />
            <Button disabled={action.isPending} type="submit">
              Save new version
            </Button>
          </details>
        </form>
      ))}
      {error && <Alert severity="error">{error}</Alert>}
      <Feedback action={action} />
    </details>
  )
}
function Analysis() {
  const [by, setBy] = useState('offer')
  const info = useContacts<Record<string, Metrics>>('report/?by=' + by)
  return (
    <>
      <TextField select size="small" label="Group by" value={by} onChange={(e) => setBy(e.target.value)}>
        {[
          'offer',
          'role',
          'country',
          'industry',
          'employees',
          'software',
          'product',
          'version',
          'override',
          'channel',
          'priority',
          'problem',
        ].map((k) => (
          <MenuItem value={k} key={k}>
            {label(k)}
          </MenuItem>
        ))}
      </TextField>
      {info.isError && <Alert severity="error">Reporting unavailable.</Alert>}
      {Object.entries(info.data ?? {}).map(([k, v]) => (
        <details key={k}>
          <summary>
            {k} · {v.companies} companies
          </summary>
          <MetricsList values={v} />
        </details>
      ))}
    </>
  )
}
export function DiscoveryPanel() {
  const [offset, page] = useState(0)
  const [filter, setFilter] = useState('')
  const [report, show] = useState(false)
  const info = useContacts<Dashboard>(
    'dashboard/?offset=' + offset + '&q=' + encodeURIComponent(filter),
    true,
  )
  const action = useAction()
  const preview = useAction()
  const d = info.data
  if (!d) return <p>{info.isError ? 'Contact discovery unavailable.' : 'Loading contact discovery…'}</p>
  return (
    <section>
      <Stack direction="row" alignItems="center" justifyContent="space-between" flexWrap="wrap">
        <h2>Contact discovery</h2>
        <Chip label={d.settings.paused ? 'Paused' : 'Simulation'} variant="outlined" />
      </Stack>
      <Typography variant="h5">
        {d.ready} of {d.total} companies ready
      </Typography>
      <p>Discovery never releases outreach. One verified buyer with an eligible channel can be ready.</p>
      <Stack direction="row" gap={1} flexWrap="wrap" mb={2}>
        {d.states.map((s) => (
          <Chip key={s.state} label={label(s.state) + ' · ' + s.total} />
        ))}
        {d.roster.map((s) => (
          <Chip variant="outlined" key={s.selected} label={s.selected + ' of 3 buyers · ' + s.total} />
        ))}
      </Stack>
      <Stack direction="row" gap={1} flexWrap="wrap">
        <Button
          variant="outlined"
          onClick={() => action.mutate({ path: 'control', data: { paused: !d.settings.paused } })}
        >
          {d.settings.paused ? 'Resume' : 'Pause'} discovery
        </Button>
        <Button onClick={() => preview.mutate({ path: 'backfill/preview' })}>
          Preview existing companies
        </Button>
      </Stack>
      {preview.data && (
        <>
          <MetricsList values={preview.data} />
          <p>
            Allow one simulated credit per successful new identity or email match, plus up to nine per
            separate phone request. Saved details are reused.
          </p>
          <Button
            disabled={!preview.data.eligible || action.isPending}
            onClick={() => {
              action.mutate({ path: 'backfill/start' })
              preview.reset()
            }}
          >
            Queue eligible companies
          </Button>
        </>
      )}
      {preview.error && <Alert severity="error">Could not preview existing companies.</Alert>}
      <Feedback action={action} />
      <details>
        <summary>Discovery queue</summary>
        <TextField
          size="small"
          label="Find company"
          value={filter}
          onChange={(e) => {
            page(0)
            setFilter(e.target.value)
          }}
        />
        {d.jobs.map((j) => (
          <Stack
            key={j.id}
            direction="row"
            gap={2}
            flexWrap="wrap"
            alignItems="center"
            sx={{ py: 1, borderBottom: '1px solid', borderColor: 'divider' }}
          >
            <Link to={'/companies/' + j.company + '/'}>{j.name}</Link>
            <span>
              {label(j.offer)} · {j.selected}/3
            </span>
            <strong>
              {j.ready ? 'Ready · ' : ''}
              {j.state}
            </strong>
            <span>{j.reason}</span>
            {['review', 'failed', 'blocked', 'budget'].includes(j.state) && (
              <Button onClick={() => action.mutate({ path: 'jobs/' + j.id + '/retry' })}>Retry</Button>
            )}
          </Stack>
        ))}
        <Button disabled={!offset} onClick={() => page(offset - 25)}>
          Previous
        </Button>
        <Button disabled={offset + 25 >= d.total} onClick={() => page(offset + 25)}>
          Next
        </Button>
      </details>
      <details>
        <summary>Simulated credits and workload settings</summary>
        {Object.entries(d.credits).map(([kind, usage]) => (
          <p key={kind}>
            {label(kind)} · {usage.daily} today · {usage.monthly} this month
            {Object.entries(usage).some(
              ([period, n]) => n * 100 >= d.settings[kind + '_' + period] * d.settings.warning_percent,
            ) && ' · Budget warning'}
          </p>
        ))}
        {d.usage.map((u) => (
          <p key={u.kind + u.state}>
            {label(u.kind)} · {u.requests} {u.state} · {u.consumed} used · {u.reserved} reserved
          </p>
        ))}
        <form
          onSubmit={(e) => {
            e.preventDefault()
            const form = new FormData(e.currentTarget)
            action.mutate({
              path: 'settings',
              data: Object.fromEntries(
                Object.keys(d.settings)
                  .filter((k) => k !== 'paused')
                  .map((k) => [k, Number(form.get(k))]),
              ),
            })
          }}
        >
          <Stack direction="row" gap={2} flexWrap="wrap" my={2}>
            {Object.entries(d.settings)
              .filter(([k]) => k !== 'paused')
              .map(([k, v]) => (
                <TextField
                  key={k + v}
                  name={k}
                  required
                  type="number"
                  size="small"
                  label={label(k)}
                  defaultValue={v}
                />
              ))}
            <Button type="submit">Save settings</Button>
          </Stack>
        </form>
        <p>
          120 daily call attempts is the eventual workload goal. The call target never controls number
          retrieval.
        </p>
      </details>
      <Strategies />
      <details onToggle={(e) => show(e.currentTarget.open)}>
        <summary>Buyer performance</summary>
        {report && <Analysis />}
      </details>
    </section>
  )
}
export function DecisionMakers({ id }: { id: string }) {
  const path = 'companies/' + id
  const info = useContacts<Detail>(path + '/', true)
  const action = useAction()
  const d = info.data
  if (!d) return info.error ? <p>Contact discovery unavailable.</p> : null
  return (
    <section>
      <h2>Decision makers</h2>
      <p>
        <strong>{d.ready ? 'Outreach-ready' : 'Not ready'}</strong> · {d.selected}/3 preferred buyers ·{' '}
        {d.state} {d.reason}{' '}
        {d.context?.buying_company && <Link to={'/companies/'+d.context.buying_company+'/'}>{d.context.buying_domain}</Link>}
      </p>
      <Button
        variant="outlined"
        disabled={action.isPending}
        onClick={() => action.mutate({ path: path + '/refresh' })}
      >
        {d.buyers.length ? 'Refresh contacts' : 'Find contacts'}
      </Button>
      <TextField
        size="small"
        sx={{ mx: 2, minWidth: 200 }}
        select
        label="Opening channel"
        value={d.workflow || 'email_first'}
        disabled={action.isPending}
        onChange={(e) => action.mutate({ path: path + '/refresh', data: { workflow: e.target.value } })}
      >
        {['email_first', 'call_first', 'call_only'].map((v) => (
          <MenuItem key={v} value={v}>
            {label(v)}
          </MenuItem>
        ))}
      </TextField>
      <Feedback action={action} />
      {d.buyers.map((b) => {
        const base = 'candidates/' + b.id + '/'
        const choose = (name: string, data?: object) => action.mutate({ path: base + name, data })
        return (
          <article key={b.id} className="evidence">
            <header>
              <strong>
                {b.position === 1 ? 'First choice · ' : b.position ? 'Alternative · ' : ''}
                {b.name}
              </strong>{' '}
              · {b.role} {b.active && <Chip size="small" color="success" label="Eligible contact" />}
            </header>
            <p>
              {b.decision.responsibilities?.join(' · ')}{' '}
              {b.excluded ? 'Excluded' : b.decision.rationale || 'Awaiting eligibility evidence'}
            </p>
            <p>
              Email · {b.email || b.email_status} &nbsp; Phone · {b.phone || b.phone_status}{' '}
              {b.linkedin && <a href={b.linkedin}>Profile</a>}
            </p>
            <details
              onToggle={(e) => {
                if (e.currentTarget.open) e.currentTarget.dataset.opened = String(Date.now())
              }}
            >
              <summary>Evidence and actions</summary>
              {b.decision.version && (
                <>
                  <p>
                    Strategy v{b.decision.version} · {b.decision.matched} ·{' '}
                    {b.decision.override || 'Default hierarchy'}
                  </p>
                  <p>
                    <a href={b.decision.source}>Employment source</a> · {b.decision.verified_at.slice(0, 10)}{' '}
                    · {b.decision.evidence?.excerpt}
                  </p>
                </>
              )}
              {!b.excluded && (
                <>
                  <Stack direction="row" gap={1} flexWrap="wrap">
                    {b.position && (
                      <>
                        <Button
                          onClick={() => action.mutate({ path: path + '/reorder', data: { buyer: b.id } })}
                        >
                          Make primary
                        </Button>
                        <Button onClick={() => choose('enrich', { channel: 'email' })}>
                          Enrich email · up to 1 credit
                        </Button>
                        <Button disabled={!b.active} onClick={() => choose('enrich', { channel: 'phone' })}>
                          Enrich phone · up to 9 credits
                        </Button>
                      </>
                    )}
                    <Button onClick={() => choose('replace')}>Find replacement</Button>
                    <Button onClick={() => choose('exclude')}>Exclude</Button>
                    {['appropriate', 'wrong person', 'referral'].map((verdict) => (
                      <Button
                        key={verdict}
                        onClick={(e) =>
                          choose('audit', {
                            verdict,
                            seconds: Math.max(
                              0,
                              Math.round(
                                (Date.now() -
                                  Number(e.currentTarget.closest('details')?.dataset.opened || Date.now())) /
                                  1000,
                              ),
                            ),
                          })
                        }
                      >
                        Audit · {verdict}
                      </Button>
                    ))}
                  </Stack>
                  <form
                    onSubmit={(e) => {
                      e.preventDefault()
                      const form = new FormData(e.currentTarget)
                      choose('verify', { source: form.get('source'), excerpt: form.get('excerpt') })
                    }}
                  >
                    <Stack direction="row" gap={1} my={2} flexWrap="wrap">
                      <TextField
                        size="small"
                        label="Current source (.example)"
                        name="source"
                        type="url"
                        required
                      />
                      <TextField size="small" label="Employment evidence" name="excerpt" required />
                      <Button type="submit">Verify employment</Button>
                    </Stack>
                  </form>
                </>
              )}
            </details>
          </article>
        )
      })}
      <details>
        <summary>History and credit usage</summary>
        {d.usage.map((u, i) => (
          <p key={i}>
            {label(u.kind)} · {u.state} · {u.consumed} used · {u.reserved} reserved
          </p>
        ))}
        {d.history.map((e, i) => (
          <p key={i}>
            {label(e.kind)} · {new Date(e.at).toLocaleString()}
          </p>
        ))}
      </details>
    </section>
  )
}
