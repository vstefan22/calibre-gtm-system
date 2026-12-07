import { useResource } from './api'
import type { OperationsData } from './contracts'
import { capitalize, eventTime, LoadError, Loading } from './ui'

export function Operations() {
  const operations = useResource<OperationsData>('/api/operations/')
  const data = operations.result
  return <>
    <header className="page-head"><h1>Operations</h1><p>Apollo activity is simulated in this workspace.</p></header>
    {operations.error ? <LoadError error={operations.error} retry={operations.retry}/> : !data ? <Loading/> : <>
      <div className="detail-grid">
        <section>
          <h2>Simulator feed coverage</h2>
          {data.coverage.length ? <dl className="facts">{data.coverage.map(feed => <div key={feed.feed}>
            <dt>{capitalize(feed.feed)}</dt><dd>{eventTime(feed.observed_at)}</dd>
          </div>)}</dl> : <p>Run the demo or worker to populate coverage.</p>}
        </section>
        <section>
          <h2>Dual-qualified SaaS allocation</h2>
          <dl className="facts">{data.offer_totals.map(offer =>
            <div key={offer.label}><dt>{offer.label}</dt><dd>{offer.count}</dd></div>)}</dl>
        </section>
      </div>
      <section>
        <h2>Unresolved external actions</h2>
        {data.uncertain.length ? data.uncertain.map(action =>
          <p key={action.id}>{action.company} · {action.operation} · Awaiting provider readback</p>) :
          <p>All dispatched actions have a simulator result.</p>}
      </section>
      <section>
        <h2>Pending stops and cancellations</h2>
        {data.paused.length ? data.paused.map(action =>
          <p key={action.id}>{action.company} · {action.operation} · {action.state_label}</p>) :
          <p>No pending stops or cancellations.</p>}
      </section>
    </>}
  </>
}
