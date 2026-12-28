import { IssueBadge } from '../crm/Issues'
import { Alert, Button, TableCell, TableRow } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import type { Touch } from '../../shared/types'
import { capitalize, DataTable, dateText, EmptyRow, eventTime, LoadError, Loading, Pagination } from '../../shared/ui'
import type { Summary } from './types'
import { todayQuery } from './queries'
import { WorkRow } from './WorkRow'
import { CallPanel } from '../dialer/CallPanel'
import { deskQuery } from '../dialer/queries'

const tabs = [
  ['calls', 'Calls'], ['linkedin', 'LinkedIn'], ['replies', 'Replies'], ['held', 'Held'], ['done', 'Completed'],
] as const

export function Today() {
  const { search } = useLocation()
  const navigate = useNavigate()
  const dialer = useQuery(deskQuery)
  const params = new URLSearchParams(search)
  const workId = params.get('dial') || ''
  const attemptId = params.get('attempt') || ''
  const plainParams = new URLSearchParams(search)
  plainParams.delete('dial')
  plainParams.delete('attempt')
  const queue = useQuery(todayQuery(plainParams.size ? '?' + plainParams.toString() : ''))
  function openCall(key: string, value: string, replace = false) {
    const target = new URLSearchParams(plainParams)
    target.set(key, value)
    navigate('/?' + target.toString(), {replace})
  }
  const data = queue.data
  const operatorZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Europe/Amsterdam'

  return <>
    <header className="page-head"><h1>Today</h1>
      {data && <p>{dateText(data.at, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }, operatorZone)}</p>}
    </header>
    {!data ? (queue.error ? <LoadError error={messageFor(queue.error, 'Could not load Today.')} retry={() => void queue.refetch()}/> : <Loading />) : <>
      {queue.error && <LoadError error="Showing the last loaded queue. Refresh failed." retry={() => void queue.refetch()}/>}
      <IssueBadge today/>
      <QueueSummary summary={data.summary} />
      {dialer.data?.issue && <Alert severity="warning">{dialer.data.issue}</Alert>}
      {(dialer.data?.pending?.length ?? 0) > 0 && <div className="call-recovery" aria-label="Outstanding calls">
        {dialer.data?.pending?.map(item => <Button key={item.id} variant="outlined" onClick={() => openCall('attempt', item.id)}>
          Resume call · {item.company}</Button>)}
      </div>}
      {(dialer.data?.callbacks?.length ?? 0) > 0 && <details>
        <summary>Agreed callbacks</summary>
        <ul>{dialer.data?.callbacks?.map(item => <li key={item.id}><Button variant="text"
          onClick={() => openCall('attempt', item.id)}>{item.company} · {dateText(item.at, {
            dateStyle: 'medium', timeStyle: 'short',
          }, item.zone)} ({item.zone})</Button>{item.at <= data.at && <strong> Due</strong>}</li>)}</ul>
      </details>}
      {(dialer.data?.experiments?.length ?? 0) > 0 && <details>
        <summary>Call opener experiment results</summary>
        <ul>{dialer.data?.experiments?.map(arm =>
          <li key={String(arm.context__experiment_id) + arm.context__arm}>Arm {arm.context__arm} · {arm.assigned} assigned,
            {' '}{arm.target} target conversations, {arm.exposure} heard, {arm.continuation} continued, {arm.meetings} meetings,
            {' '}{arm.no_answer} no answer, {arm.voicemail} voicemail, {arm.gatekeeper} gatekeeper</li>,
        )}</ul>
      </details>}
      <nav className="filters" aria-label="Work queue">
        {tabs.map(([value, name]) =>
          <Link to={'/?show=' + value} key={value} aria-current={data.selected === value ? 'page' : undefined}>{name}</Link>)}
      </nav>
      {data.selected === 'replies' ? <Replies replies={data.replies} /> : <>
        <DataTable className="queue" columns={['Buyer', 'Offer', 'Due time', 'Next action']}>
          {data.work.length ? data.work.map(work => <WorkRow key={work.id} work={work} operatorZone={operatorZone} openDial={() => openCall('dial', work.id)}/>) :
            <EmptyRow columns={4}>There are no tasks in this queue.</EmptyRow>}
        </DataTable>
        {data.page && <Pagination page={data.page} />}
      </>}
    </>}
    {(workId || attemptId) && <CallPanel work={workId} attemptId={attemptId}
      operatorZone={operatorZone} close={() => navigate('/?' + plainParams.toString())}
      onAdvance={id => openCall('attempt', id, true)}/>}
  </>
}

function QueueSummary({ summary }: { summary: Summary }) {
  const quota = summary.quota
  return <>
    {quota && <section aria-label="My quota today">
      <h2>My quota today</h2>
      <dl className="summary" aria-live="polite">
        <div><dt>Calls</dt><dd>{quota.calls.completed} <small>/ {quota.calls.goal} today</small></dd><small>{quota.calls.due} due</small></div>
        <div><dt>Emails sent</dt><dd>{quota.emails.sent}</dd><small>Confirmed sends · Apollo has no scheduled total in GTM</small></div>
        <div><dt>LinkedIn actions</dt><dd>{quota.linkedin.completed} <small>/ {quota.linkedin.goal} today</small></dd><small>{quota.linkedin.due} due</small></div>
      </dl>
    </section>}
    <dl className="summary" aria-live="polite">
    <div><dt>Calls in queue</dt><dd>{summary.queued}</dd></div>
    <div><dt>Calls logged today</dt><dd>{summary.completed}</dd></div>
    <div><dt>Held tasks</dt><dd>{summary.held}</dd></div>
  </dl></>
}

function Replies({ replies }: { replies: Touch[] }) {
  return <DataTable columns={['Company', 'Contact', 'Event', 'Received']}>
    {replies.length ? replies.map(reply => <TableRow key={reply.id}>
      <TableCell><Link to={'/companies/' + reply.company_id + '/'}>{reply.company}</Link></TableCell>
      <TableCell>{reply.contact}</TableCell><TableCell>{capitalize(reply.kind)}</TableCell>
      <TableCell>{eventTime(reply.occurred_at)}</TableCell>
    </TableRow>) : <EmptyRow columns={4}>No replies or opt-outs recorded.</EmptyRow>}
  </DataTable>
}
