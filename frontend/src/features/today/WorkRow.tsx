import { Button, TableCell, TableRow } from '@mui/material'
import { Link } from 'react-router-dom'
import { dateText, eventTime } from '../../shared/ui'
import { OutcomeForm } from './OutcomeForm'
import { useWorkAction } from './queries'
import type { Work } from './types'
import { useWorkUi } from './workUi'

export function WorkRow({ work }: { work: Work }) {
  const submit = useWorkAction(work)
  const pending = useWorkUi(state => Boolean(state.pending[work.id]))
  const companyUrl = '/companies/' + work.company_id + '/'
  return <TableRow>
    <TableCell><strong>{work.buyer}</strong><br/><span className="muted">{work.role}</span><br/>
      <Link to={companyUrl}>{work.company}</Link>
    </TableCell>
    <TableCell><strong>{work.offer}</strong>
      <details><summary>Why this company</summary><p>{work.evidence}</p>
        <Link to={companyUrl + '#screening'}>Screening and source evidence</Link>
      </details>
    </TableCell>
    <TableCell>
      {work.local_zone ? <>
        {dateText(work.due_at, { weekday: 'short', day: 'numeric', month: 'short' }, work.local_zone)}<br/>
        {new Intl.DateTimeFormat('en-US', {
          timeZone: work.local_zone, hour: '2-digit', minute: '2-digit', timeZoneName: 'short', hourCycle: 'h23',
        }).format(new Date(work.due_at))}
      </> : 'Unknown'}
      <br/><small className="muted">Email 1 {work.email_sent_at && eventTime(work.email_sent_at)}</small>
    </TableCell>
    <TableCell className="action-cell" aria-busy={pending}>
      {work.state === 'started' ? <><strong>Simulation ready</strong><OutcomeForm work={work} pending={pending} submit={submit}/></> :
        work.state === 'done' ? <span className="status ready">{work.state_label}</span> :
        work.reason ? <><span className="status held">Held</span><p className="held-text">{work.reason}</p></> :
        work.state === 'ready' ?
          <Button disabled={pending} onClick={() => submit({ kind: 'start', key: work.start_key })}>
            {pending ? 'Checking…' : 'Start ' + work.channel}
          </Button> :
          <span className="status">{work.state_label}</span>}
    </TableCell>
  </TableRow>
}
