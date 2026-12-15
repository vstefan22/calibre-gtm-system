import { Alert, Button, Chip, MenuItem, Stack, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { getBlog, label, stages, statuses, useBlogWrite } from './api'
import type { ArticleSummary, Run } from './api'

export function ErrorNote({ error }: {error: unknown}) {
  return error ? <Alert severity="error">{messageFor(error, 'The Blog request could not be completed.')}</Alert> : null
}

export function RunLine({run}: {run: Run}) {
  const [detail, setDetail] = useState(false)
  const audit = useQuery({ queryKey: ['blog', 'run', run.id], queryFn: () => getBlog<RunAudit>(`runs/${run.id}/`), enabled: detail })
  const retry = useBlogWrite(`runs/${run.id}/`)
  return <div className="blog-run">
    <strong>{stages[run.stage]} <span className="blog-muted">{label(run.status)}</span></strong>
    {run.error && <p>{run.error}</p>}
    {run.result_article && <Link to={`/blog/${run.result_article}/`}>Open proposed brief</Link>}
    {['failed', 'blocked'].includes(run.status) && run.attempts < 3 &&
      <Button variant="outlined" disabled={retry.isPending} onClick={() => retry.mutate({})}>Retry {stages[run.stage].toLowerCase()}</Button>}
    {run.attempts > 0 && <Button variant="text" onClick={() => setDetail(!detail)}>
      {detail ? 'Hide run details' : 'View run details'}
    </Button>}
    {detail && audit.data && <div>
      <p>{(audit.data.provider === 'openai_chatgpt' ? 'ChatGPT subscription' : label(audit.data.provider))} · {audit.data.model} · Input v{audit.data.input_version}</p>
      {audit.data.history.map(attempt => <details key={attempt.number} className="blog-run">
        <summary>Attempt {attempt.number} · {label(attempt.status)}</summary>
        <p>{attempt.usage.estimated_microusd ? `Reserved estimate US$${(attempt.usage.estimated_microusd / 1e6).toFixed(4)}` : attempt.usage.provider === 'openai_chatgpt' ? 'ChatGPT plan usage' : 'Fixture run'}</p>
        <p>Search calls {attempt.usage.research?.search_calls ?? 0} · Extraction tokens {attempt.usage.extraction?.total_tokens ?? 0}</p>
        {attempt.usage.reused_research && <p>Reused completed research</p>}
        {attempt.error && <p>{attempt.error}</p>}
        {attempt.evidence.annotations?.map((ref, index) => <p key={index}><a href={ref.url} target="_blank" rel="noreferrer">{ref.title || ref.url}</a></p>)}
        {attempt.evidence.texts?.length ? <details><summary>Research notes</summary>
          {attempt.evidence.texts.map((text, index) => <p key={index}>{text}</p>)}</details> : null}
      </details>)}
    </div>}
    <ErrorNote error={retry.error || audit.error}/>
  </div>
}

export function Status({item}: {item: ArticleSummary}) {
  const status = item.ready ? statuses.ready : statuses[item.state]
  return <Stack direction="row" flexWrap="wrap" useFlexGap gap={0.75}>
    <Chip size="small" color={item.ready || item.state === 'approved' ? 'success' : item.state === 'needs_input' ? 'warning' : 'default'} label={status}/>
    {item.live && <Chip size="small" variant="outlined" color="success" label={`Live v${item.live.number}`}/>}
    {item.rechecks.length > 0 && <Chip size="small" variant="outlined" color="warning" label="Recheck due"/>}
  </Stack>
}

export function FieldSelect({label: title, value, options, onChange, empty, required = false}: {
  label: string; value: string; options: Record<string, string>; onChange: (value: string) => void; empty?: string; required?: boolean
}) {
  return <TextField select fullWidth label={title} value={value} onChange={event => onChange(event.target.value)} required={required}>
    {empty && <MenuItem value="">{empty}</MenuItem>}
    {Object.entries(options).map(([key, text]) => <MenuItem key={key} value={key}>{text}</MenuItem>)}
  </TextField>
}



type RunAudit = Run & {
  input_version: number
  history: {
    number: number; status: string; error: string
    usage: {provider?: string; estimated_microusd?: number; reused_research?: boolean; research?: {search_calls?: number}; extraction?: {total_tokens?: number}}
    evidence: {annotations?: {url: string; title: string}[]; texts?: string[]}
  }[]
}
