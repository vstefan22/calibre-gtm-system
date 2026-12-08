import { Alert, Button, Checkbox, Stack, TextField } from '@mui/material'
import { useState } from 'react'
import { useCrmWrite } from './api'
import { CatalogSelect } from './CatalogSelect'
import type { Report } from './types'
import { WriteMessage } from './ui'

export function ImportPanel() {
  const [raw, setRaw] = useState('')
  const [snapshot, setSnapshot] = useState('')
  const [campaign, setCampaign] = useState('')
  const [kind, setKind] = useState<'history' | 'apollo'>('history')
  const [mapping, setMapping] = useState('')
  const [header, setHeader] = useState(true)
  const [problem, setProblem] = useState('')
  const action = useCrmWrite<Report>()
  function send(apply: boolean, schedule = false) {
    setProblem('')
    try {
      if (kind === 'apollo') action.mutate({ path: 'apollo/import/', data: { csv: raw, snapshot, campaign, apply, schedule, has_header: header, mapping: mapping ? JSON.parse(mapping) : null } })
      else action.mutate({ path: 'import/', data: { data: JSON.parse(raw), apply } })
    } catch { setProblem('Provide valid JSON for the snapshot or positional map.') }
  }
  return <Stack spacing={2} my={2}>
    <Stack direction="row" gap={1}>
      <Button variant={kind === 'history' ? 'contained' : 'outlined'} onClick={() => {setKind('history'); action.reset()}}>Five-tab snapshot</Button>
      <Button variant={kind === 'apollo' ? 'contained' : 'outlined'} onClick={() => {setKind('apollo'); action.reset()}}>Apollo CSV staging</Button>
    </Stack>
    {kind === 'apollo' && <>
      <TextField label="Snapshot identifier" value={snapshot} onChange={e => {setSnapshot(e.target.value); action.reset()}}/>
      <CatalogSelect field="campaign" selected={campaign} assignment change={value => {setCampaign(value); action.reset()}}/>
      <label><Checkbox checked={header} onChange={(_,checked)=>{setHeader(checked);action.reset()}}/>CSV includes a header</label>
      <TextField label="Positional column map (optional)" value={mapping} onChange={e=>{setMapping(e.target.value);action.reset()}}
        placeholder={'{"Company":1,"Contact Name":2,"Email":3}'}/>
    </>}
    <TextField multiline minRows={4} label={kind === 'apollo' ? 'Apollo CSV' : 'Five-tab JSON'} value={raw}
      onChange={e => {setRaw(e.target.value); action.reset()}}/>
    <Stack direction="row" gap={1}>
      <Button onClick={() => send(false)} disabled={!raw || action.isPending}>Dry run</Button>
      <Button onClick={() => send(true)} disabled={!action.data?.dry_run || action.isPending}>Apply snapshot</Button>
      {kind === 'apollo' && <Button variant="outlined" disabled={!action.data?.dry_run || action.isPending}
        onClick={() => send(false,true)}>Queue for worker</Button>}
    </Stack>
    {problem && <Alert severity="error">{problem}</Alert>}
    <WriteMessage error={action.error}/>
    {action.data && <><Alert severity="info">{action.data.scheduled ? `Worker import is ${action.data.scheduled}.` : action.data.replay ? 'Snapshot already applied' : action.data.dry_run ? 'Dry run. No rows written.' : 'Snapshot applied.'}</Alert>
      {Object.entries(action.data.tabs).map(([gid, totals]) => <div key={gid}>{gid} — {Object.entries(totals).map(([status, count]) => `${count} ${status}`).join(', ') || 'No rows'}</div>)}
      {action.data.issues.map(issue => <Alert key={issue.gid + ':' + issue.row} severity="warning">Tab {issue.gid}, row {issue.row} · {issue.message}</Alert>)}
    </>}
  </Stack>
}
