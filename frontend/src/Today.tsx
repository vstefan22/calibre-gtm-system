import { useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ApiError, api, useResource } from './api'
import type { Summary, TodayData, Touch, Work, WorkUpdate } from './contracts'
import { capitalize, dateText, eventTime, LoadError, Loading, Pagination } from './ui'

const tabs = [
  ['calls', 'Calls'], ['linkedin', 'LinkedIn'], ['replies', 'Replies'], ['held', 'Held'], ['done', 'Completed'],
] as const

export function Today({ csrf }: { csrf: string }) {
  const { search } = useLocation()
  const queue = useResource<TodayData>('/api/today/' + search)
  const data = queue.result

  function update(response: WorkUpdate) {
    queue.update(current => ({
      ...current,
      work: current.work.map(item => item.id === response.work.id ? response.work : item),
      summary: response.summary,
    }))
  }

  return <>
    <header className="page-head"><h1>Today</h1>
      {data && <p>{dateText(data.at, { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })} · Amsterdam</p>}
    </header>
    {queue.error ? <LoadError error={queue.error} retry={queue.retry} /> : !data ? <Loading /> : <>
      <QueueSummary summary={data.summary} />
      <nav className="filters" aria-label="Work queue">
        {tabs.map(([value, name]) =>
          <Link to={'/?show=' + value} key={value} aria-current={data.selected === value ? 'page' : undefined}>{name}</Link>)}
      </nav>
      {data.selected === 'replies' ? <Replies replies={data.replies} /> : <>
        <div className="table-wrap">
          <table className="queue">
            <thead><tr>{['Buyer', 'Offer and evidence', 'Local due time', 'Next action'].map(label =>
              <th scope="col" key={label}>{label}</th>)}</tr></thead>
            <tbody>{data.work.length ? data.work.map(work =>
              <WorkRow key={work.id} work={work} csrf={csrf} onUpdate={update} />) :
              <tr><td colSpan={4}>There are no tasks in this queue.</td></tr>}
            </tbody>
          </table>
        </div>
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
  return <div className="table-wrap"><table>
    <thead><tr>{['Company', 'Contact', 'Event', 'Received'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
    <tbody>{replies.length ? replies.map(reply => <tr key={reply.id}>
      <td><Link to={'/companies/' + reply.company_id + '/'}>{reply.company}</Link></td>
      <td>{reply.contact}</td><td>{capitalize(reply.kind)}</td><td>{eventTime(reply.occurred_at)}</td>
    </tr>) : <tr><td colSpan={4}>No replies or opt-outs recorded.</td></tr>}</tbody>
  </table></div>
}

function WorkRow({ work, csrf, onUpdate }: { work: Work; csrf: string; onUpdate: (result: WorkUpdate) => void }) {
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef(false)
  const companyUrl = '/companies/' + work.company_id + '/'
  const channel = work.channel === 'call' ? 'call' : 'linkedin'

  async function submit(action: 'start' | 'outcome', data: object) {
    if (pending.current) return
    pending.current = true
    setBusy(true)
    setNotice('')
    try {
      onUpdate(await api<WorkUpdate>('/api/work/' + work.id + '/' + action + '/', { method: 'POST', csrf, data }))
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) {
        onUpdate(error.payload as WorkUpdate)
      }
      setNotice(error instanceof ApiError ? error.message : 'Could not save this action. Try again.')
    } finally {
      pending.current = false
      setBusy(false)
    }
  }

  function recordOutcome(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void submit('outcome', {
      key: work.outcome_key, outcome: form.get('outcome'), requested_at: form.get('requested_at') || null,
    })
  }

  return <tr>
    <td><strong>{work.buyer}</strong><br/><span className="muted">{work.role}</span><br/>
      <Link to={companyUrl}>{work.company}</Link>
    </td>
    <td><strong>{work.offer}</strong>
      <details><summary>Why this company</summary><p>{work.evidence}</p>
        <Link to={companyUrl + '#screening'}>Screening and source evidence</Link>
      </details>
    </td>
    <td>
      {work.local_zone ? <>
        {dateText(work.due_at, { weekday: 'short', day: 'numeric', month: 'short' }, work.local_zone)}<br/>
        {new Intl.DateTimeFormat('en-US', {
          timeZone: work.local_zone, hour: '2-digit', minute: '2-digit', timeZoneName: 'short', hourCycle: 'h23',
        }).format(new Date(work.due_at))}
      </> : 'Unknown'}
      <br/><small className="muted">Email 1 {work.email_sent_at && eventTime(work.email_sent_at)}</small>
    </td>
    <td className="action-cell" aria-busy={busy}>
      {notice && <p className="held-text" role="status">{notice}</p>}
      {work.state === 'started' ? <>
        <strong>Simulation ready</strong>
        <form onSubmit={recordOutcome}>
          <label htmlFor={'outcome-' + work.id} className="sr-only">Outcome for {work.buyer}</label>
          <select id={'outcome-' + work.id} name="outcome" required defaultValue="">
            <option value="">Choose outcome</option>
            {work.outcomes.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
          <details><summary>Agreed follow-up date</summary><label>Amsterdam time <input type="datetime-local" name="requested_at"/></label></details>
          <button disabled={busy}>{busy ? 'Saving…' : 'Save outcome'}</button>
        </form>
      </> : work.state === 'done' ? <span className="status ready" role="status">{work.state_label}</span> :
        work.reason ? <><span className="status held">Held</span><p className="held-text">{work.reason}</p></> :
        work.state === 'ready' ?
          <button disabled={busy} onClick={() => void submit('start', { key: work.start_key })}>{busy ? 'Checking…' : 'Start ' + channel}</button> :
          <span className="status">{work.state_label}</span>}
    </td>
  </tr>
}
