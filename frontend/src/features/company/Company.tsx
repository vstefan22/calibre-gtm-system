import { DecisionMakers } from '../contacts/Contacts'
import { useEffect } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { messageFor } from '../../shared/http'
import { capitalize, eventTime, LoadError, Loading, shortDate } from '../../shared/ui'
import { companyQuery } from './queries'

export function Company() {
  const { companyId } = useParams()
  const { hash } = useLocation()
  const info = useQuery(companyQuery(companyId ?? ''))
  const company = info.data

  useEffect(() => {
    if (company && hash === '#screening') document.getElementById('screening')?.scrollIntoView()
  }, [company, hash])

  if (!company && info.error) return <><Link to="/crm/main/">Back to CRM</Link><LoadError error={messageFor(info.error, 'Could not load the company.')} retry={() => void info.refetch()}/></>
  if (!company) return <Loading message="Loading company…"/>

  return <>
    {info.error && <LoadError error="Showing the last loaded company. Refresh failed." retry={() => void info.refetch()}/>}
    <header className="page-head"><Link to="/crm/main/">Back to CRM</Link>
      <h1>{company.name}</h1><p>{company.domain} · {company.country || 'HQ unknown'}</p>
    </header>
    <div className="detail-grid">
      <section>
        <h2>Opening offer</h2>
        {company.offer && <p><strong>{company.offer}</strong></p>}
        <p>{company.routing}</p>{company.readiness && <p className="held-text">{company.readiness}</p>}
      </section>
      <section>
        <h2>Verified roles</h2>
        <ol className="roster">
          {company.roster.length ? company.roster.map(slot => <li key={slot.id} value={slot.rank}>
            <strong>{slot.name}</strong> · {slot.role}{slot.ended_at && ' (past role)'}<br/>
            <span className="muted">Verified {shortDate(slot.verified_at)}</span>
          </li>) : <li>No verified roles yet.</li>}
        </ol>
      </section>
    </div>
    {company.offer && company.domain.endsWith(".example") && <DecisionMakers id={company.id}/>}
    <section id="screening">
      <h2>Screening and source evidence</h2>
      {company.rescue?.map(product => <p key={product.id}><Link to={'/screening/?' + new URLSearchParams({
        offer: 'rescue', queue: product.status, candidate: product.id,
      }).toString()}>Software Rescue evidence for {product.name}</Link></p>)}
      {company.screens.length ? company.screens.map((screen, index) => <article className="evidence" key={screen.id}>
        <header><strong>{screen.current ? capitalize(screen.reason) + ' screening' : 'Historical screening'}</strong>
          {' '}<span className="muted">{screen.version} · evidence observed {shortDate(screen.observed_at)}</span>
        </header>
        <p>{screen.excerpt}</p>
        {screen.drupal_property && <p><Link to={'/screening/drupal/?property=' + screen.drupal_property}>View Drupal verification and AI evidence</Link></p>}
        <p className="source-url">{screen.url}<br/><small className="muted">{screen.source} · {screen.source_key}</small></p>
        {screen.offers.map(offer => <details key={offer.code} open={screen.current && index === 0}>
          <summary>{offer.label} <span className={'status ' + offer.status}>{capitalize(offer.status)}</span></summary>
          <ul className="checks">{offer.checks.map(check => <li key={check.code}>
            {check.label} <span className={'status ' + check.status}>{capitalize(check.status)}</span>
          </li>)}</ul>
        </details>)}
      </article>) : !company.rescue?.length && <p>There are no screening records.</p>}
    </section>
    <section>
      <h2>Outreach history</h2>
      {company.events.length ? company.events.map(event => <p key={event.id}>
        {eventTime(event.occurred_at)} · {event.contact} · {capitalize(event.kind)}
      </p>) : <p>No outreach events yet.</p>}
    </section>
  </>
}
