import { Button, TableCell, TableRow } from '@mui/material'
import { Link } from 'react-router-dom'
import { dateText } from '../../shared/ui'
import { OutcomeForm } from './OutcomeForm'
import { useWorkAction } from './queries'
import type { Work } from './types'
import { useWorkUi } from './workUi'

export function WorkRow({ work, operatorZone, openDial }: { work: Work; operatorZone: string; openDial: () => void }) {
  const submit = useWorkAction(work)
  const pending = useWorkUi(state => Boolean(state.pending[work.id]))
  const companyUrl = '/companies/' + work.company_id + '/'
  return <TableRow>
    <TableCell><strong>{work.buyer}</strong><br/>
      <Link to={companyUrl}>{work.company}</Link>
    </TableCell>
    <TableCell>{work.offer}</TableCell>
    <TableCell>
      {dateText(work.due_at, { weekday: 'short', day: 'numeric', month: 'short' }, operatorZone)}<br/>
      {dateText(work.due_at, { hour: '2-digit', minute: '2-digit', timeZoneName: 'short', hourCycle: 'h23' }, operatorZone)}
    </TableCell>
    <TableCell className="action-cell" aria-busy={pending}>
      {work.state === 'started' ? <>
        {work.channel === 'call' && <Button onClick={openDial} variant="outlined">Open dialer</Button>}
        <OutcomeForm work={work} operatorZone={operatorZone} pending={pending} submit={submit}/>
      </> :
        work.state === 'done' ? <>
          <span className="status ready">{work.state_label}</span>
          {work.channel === 'call' && <Button onClick={openDial} variant="text">Call review</Button>}
          {work.follow_up_at && <p>Follow up {dateText(work.follow_up_at, { day: 'numeric', month: 'short', year: 'numeric' }, operatorZone)}</p>}
        </> :
        work.reason ? <><span className="status held">Held</span><p className="held-text">{work.reason}</p></> :
        work.state === 'ready' ?
          <Button disabled={pending} onClick={() => work.channel === 'call' ? openDial() : submit({ kind: 'start', key: work.start_key })}>
            {pending ? 'Checking…' : 'Start ' + work.channel}
          </Button> :
          <span className="status">{work.state_label}</span>}
    </TableCell>
  </TableRow>
}
