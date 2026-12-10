import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { NetworkingEvent } from './api'
import { EventCard } from './EventCard'
import { dateRange, matchesFormat, moveDate } from './format'

const event: NetworkingEvent = {
  id: 'one', title: 'Founders meetup', organizer: '', date: '2026-12-14', time: '11:30', zone: '',
  instant: null, display_zone: 'Europe/Amsterdam', format: 'hybrid', remote_public: true,
  in_person_eligible: false, stale: true, country: 'BA', city: 'Banja Luka', region: '', venue: '',
  language: '', price: '', currency: '', description: '', registration_url: '', availability: 'unknown', notes: [],
  sources: [{ url: 'https://events.example.test/e/1', organizer: false, opened: false,
    checked_at: '2026-12-13T10:00:00Z', extract: '14 December 2026', fixture: false }],
}

describe('Networking week', () => {
  it('navigates calendar dates across the daylight-saving boundary', () => {
    expect(moveDate('2026-03-23', 7)).toBe('2026-03-30')
    expect(dateRange('2026-12-28', '2027-01-03', true)).toBe('28 Dec – 3 Jan 2027')
  })

  it('shows hybrid events online outside the configured physical location', () => {
    expect(matchesFormat(event, 'online')).toBe(true)
    expect(matchesFormat(event, 'in_person')).toBe(false)
    expect(matchesFormat(event, 'all')).toBe(true)
  })

  it('renders prominent source links, checked evidence and unknown times honestly', () => {
    const html = renderToStaticMarkup(<EventCard event={event} />)
    expect(html).toContain('Time zone unconfirmed')
    expect(html).toContain('Earlier result')
    expect(html).toContain('Cited listing')
    expect(html).toContain('https://events.example.test/e/1')
    expect(html).toContain('14 December 2026')
    expect(html).not.toContain('Open registration')
    expect(renderToStaticMarkup(<EventCard event={{ ...event, time: '' }} />)).toContain('Time not listed')
  })
})
