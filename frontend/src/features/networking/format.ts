import { dateText } from '../../shared/ui'
import { countries } from './api'
import type { Format, Location, NetworkingEvent } from './api'

export function moveDate(date: string, days: number) {
  const offset = new Date(date + 'T12:00:00Z')
  offset.setUTCDate(offset.getUTCDate() + days)
  return offset.toISOString().slice(0, 10)
}

export function calendarDate(date: string, options: Intl.DateTimeFormatOptions) {
  return dateText(date + 'T12:00:00Z', options, 'UTC')
}

export function dateRange(start: string, end: string, showYear = false) {
  const options = { day: 'numeric', month: 'short' } as const
  const first = calendarDate(start, options)
  const last = calendarDate(end, showYear ? { ...options, year: 'numeric' } : options)
  return start === end ? last : first + ' – ' + last
}

export function matchesFormat(event: Pick<NetworkingEvent, 'format' | 'remote_public' | 'in_person_eligible'>, filter: Format) {
  return filter === 'all' || (filter === 'online'
    ? event.format === 'online' || event.format === 'hybrid' && event.remote_public
    : event.in_person_eligible)
}

export function locationName(location: Location) {
  if (location.uncertain) return 'Location uncertain · online search'
  return [location.city, countries[location.country]].filter(Boolean).join(', ')
}

export function publishedTime(event: NetworkingEvent) {
  if (!event.time) return 'Time not listed'
  const time = event.published_time || event.time
  const label = event.published_zone || event.zone
  return time + (label ? ' ' + label : '') + (event.zone ? '' : ' · Time zone unconfirmed')
}
