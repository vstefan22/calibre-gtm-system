import { DiscoveryPanel } from '../contacts/Contacts'
import { Ledger } from './Ledger'
import { useQuery } from '@tanstack/react-query'
import { messageFor } from '../../shared/http'
import { capitalize, eventTime, LoadError, Loading } from '../../shared/ui'
import { CompanyIntake } from '../screening/CompanyIntake'
import { operationsQuery } from './queries'

export function Operations() {
  const operations = useQuery(operationsQuery)
  const data = operations.data
  return <>
    <header className="page-head"><h1>Operations</h1></header>
    <DiscoveryPanel/>
    <CompanyIntake/>
    <Ledger/>
    <h2>Outreach health</h2><p>Outreach activity is simulated.</p>
    {!data ? (operations.error ? <LoadError error={messageFor(operations.error, 'Could not load Operations.')} retry={() => void operations.refetch()}/> : <Loading/>) : <>
      {operations.error && <LoadError error="Showing the last loaded Operations data. Refresh failed." retry={() => void operations.refetch()}/>}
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
