import { Alert, Button, Stack, TextField } from '@mui/material'
import { useState } from 'react'
import { useCrmWrite } from './api'
import type { Report } from './types'
import { WriteMessage } from './ui'

export function ImportPanel() {
  const [raw, setRaw] = useState('')
  const [snapshot, setSnapshot] = useState('')
  const [kind, setKind] = useState<'history' | 'apollo'>('history')
  const [problem, setProblem] = useState('')
  const action = useCrmWrite<Report>()
  function send(apply: boolean) {
    setProblem('')
    try {
      if (kind === 'apollo') action.mutate({ path: 'apollo/import/', data: { csv: raw, snapshot, apply } })
      else action.mutate({ path: 'import/', data: { data: JSON.parse(raw), apply } })
    } catch { setProblem('Provide a valid five-tab JSON snapshot.') }
  }
  return <Stack spacing={2} my={2}>
    <Stack direction="row" gap={1}>
      <Button variant={kind === 'history' ? 'contained' : 'outlined'} onClick={() => {setKind('history'); action.reset()}}>Five-tab snapshot</Button>
      <Button variant={kind === 'apollo' ? 'contained' : 'outlined'} onClick={() => {setKind('apollo'); action.reset()}}>Apollo CSV staging</Button>
    </Stack>
    {kind === 'apollo' && <TextField label="Snapshot identifier" value={snapshot} onChange={e => {setSnapshot(e.target.value); action.reset()}}/>}
    <TextField multiline minRows={4} label={kind === 'apollo' ? 'Apollo CSV' : 'Five-tab JSON'} value={raw}
      onChange={e => {setRaw(e.target.value); action.reset()}}/>
    <Stack direction="row" gap={1}>
      <Button onClick={() => send(false)} disabled={!raw || action.isPending}>Dry run</Button>
      <Button onClick={() => send(true)} disabled={!action.data?.dry_run || action.isPending}>Apply snapshot</Button>
    </Stack>
    {problem && <Alert severity="error">{problem}</Alert>}
    <WriteMessage error={action.error}/>
    {action.data && <><Alert severity="info">{action.data.replay ? 'Snapshot already applied' : action.data.dry_run ? 'Dry run. No rows written.' : 'Snapshot applied.'}</Alert>
      {Object.entries(action.data.tabs).map(([gid, totals]) => <div key={gid}>{gid} — {Object.entries(totals).map(([status, count]) => `${count} ${status}`).join(', ') || 'No rows'}</div>)}
      {action.data.issues.map(issue => <Alert key={issue.gid + ':' + issue.row} severity="warning">Tab {issue.gid}, row {issue.row} · {issue.message}</Alert>)}
    </>}
  </Stack>
}
