import { TableCell, TableRow } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Link, useLocation } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import type { Touch } from '../../shared/types'
import { capitalize, DataTable, dateText, EmptyRow, eventTime, LoadError, Loading, Pagination } from '../../shared/ui'
import type { Summary } from './types'
import { todayQuery } from './queries'
import { WorkRow } from './WorkRow'

const tabs = [
  ['calls', 'Calls'], ['linkedin', 'LinkedIn'], ['replies', 'Replies'], ['held', 'Held'], ['done', 'Completed'],
] as const

export function Today() {
  const { search } = useLocation()
  const queue = useQuery(todayQuery(search))
  const data = queue.data
  const operatorZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Europe/Amsterdam'

  return <>
    <header className="page-head"><h1>Today</h1>
      {data && <p>{dateText(data.at, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }, operatorZone)}</p>}
    </header>
    {!data ? (queue.error ? <LoadError error={messageFor(queue.error, 'Could not load Today.')} retry={() => void queue.refetch()}/> : <Loading />) : <>
      {queue.error && <LoadError error="Showing the last loaded queue. Refresh failed." retry={() => void queue.refetch()}/>}
      <QueueSummary summary={data.summary} />
      <nav className="filters" aria-label="Work queue">
        {tabs.map(([value, name]) =>
          <Link to={'/?show=' + value} key={value} aria-current={data.selected === value ? 'page' : undefined}>{name}</Link>)}
      </nav>
      {data.selected === 'replies' ? <Replies replies={data.replies} /> : <>
        <DataTable className="queue" columns={['Buyer', 'Offer', 'Due time', 'Next action']}>
          {data.work.length ? data.work.map(work => <WorkRow key={work.id} work={work} operatorZone={operatorZone}/>) :
            <EmptyRow columns={4}>There are no tasks in this queue.</EmptyRow>}
        </DataTable>
        {data.page && <Pagination page={data.page} />}
      </>}
    </>}
  </>
}

function QueueSummary({ summary }: { summary: Summary }) {
  return <dl className="summary" aria-live="polite">
    <div><dt>Calls in queue</dt><dd>{summary.queued}</dd></div>
    <div><dt>Calls logged today</dt><dd>{summary.completed} <small>/ {summary.target} target</small></dd></div>
    <div><dt>Held tasks</dt><dd>{summary.held}</dd></div>
  </dl>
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
