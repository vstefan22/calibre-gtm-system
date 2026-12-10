import { Chip } from '@mui/material'
import { dateText } from '../../shared/ui'
import { countries } from './api'
import type { NetworkingEvent } from './api'
import { calendarDate, publishedTime } from './format'

const formats = { in_person: 'In person', online: 'Online', hybrid: 'Hybrid' }
const availability: Record<string, string> = {
  available: 'Available', sold_out: 'Sold out', cancelled: 'Cancelled', postponed: 'Postponed', unknown: 'Availability unknown',
}

export function EventCard({ event }: { event: NetworkingEvent }) {
  const location = [...new Set([event.venue, event.city, event.region, event.country && countries[event.country]].filter(Boolean))].join(', ')
  const sample = event.sources.every(source => source.fixture)
  const converted = event.instant && event.zone !== event.display_zone
    ? dateText(event.instant, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }, event.display_zone)
    : null
  return <article className="network-event">
    <div className="network-event-head">
      <div>
        <h3>{event.title}</h3>
        <div className="muted">{event.organizer || 'Organizer unknown'}</div>
      </div>
      <div className="network-badges">
        <Chip size="small" variant="outlined" label={formats[event.format]} />
        {sample && <Chip size="small" label="Mock event" />}
        {['cancelled', 'postponed', 'sold_out'].includes(event.availability) &&
          <Chip size="small" color="warning" label={availability[event.availability]} />}
        {event.stale && <Chip size="small" color="warning" variant="outlined" label="Earlier result" />}
      </div>
    </div>
    <dl className="network-facts">
      {event.date_conflict && <div><dt>Date</dt><dd>{event.date_conflict.map(day =>
        calendarDate(day, { day: 'numeric', month: 'short' })).join(' or ')}</dd></div>}
      <div><dt>Starts</dt><dd>{event.agenda_date && event.agenda_date !== event.date &&
        calendarDate(event.date, { day: 'numeric', month: 'short' }) + ' · '}{publishedTime(event)}
        {converted && <span className="muted"> · {converted} in {event.display_zone}</span>}</dd></div>
      <div><dt>Where</dt><dd>{event.format === 'online' ? 'Online' : location || 'Location unknown'}
        {event.format === 'hybrid' && event.remote_public && ' · Public online access'}</dd></div>
      <div><dt>Language</dt><dd>{event.language || 'Unknown'}</dd></div>
      <div><dt>Price</dt><dd>{[event.price, event.price && event.currency].filter(Boolean).join(' ') || 'Unknown'}</dd></div>
      <div><dt>Availability</dt><dd>{availability[event.availability] ?? availability.unknown}</dd></div>
    </dl>
    {event.description && <p>{event.description}</p>}
    {event.notes.length > 0 && <ul className="network-notes">{[...new Set(event.notes)].map(note => <li key={note}>{note}</li>)}</ul>}
    <ul className="network-sources">
      {event.sources.map((source, index) => <li key={source.url}>
        <a href={source.url} target="_blank" rel="noopener noreferrer">{source.fixture ? 'Mock source' : source.organizer
          ? 'Organizer source' : source.opened ? 'Event listing' : 'Cited listing'}{index > 0 ? ' ' + (index + 1) : ''}</a>
        <span className="muted"> · {source.fixture ? 'Fixture evidence' : source.opened ? 'Opened by web search' : 'Listing cited by web search'}
          {' · Checked ' + dateText(source.checked_at, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }, event.display_zone)}</span>
        {source.extract && <div className="network-extract">{source.extract}</div>}
      </li>)}
    </ul>
    {event.registration_url && <a className="network-registration" href={event.registration_url} target="_blank" rel="noopener noreferrer">
      {sample ? 'Mock registration link' : 'Open registration'}
    </a>}
  </article>
}
