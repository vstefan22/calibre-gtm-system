import { Link, useSearchParams } from 'react-router-dom'
import type { Page } from './contracts'

export function Loading({ message = 'Loading workspace…' }: { message?: string }) {
  return <p role="status">{message}</p>
}

export function LoadError({ error, retry }: { error: string; retry: () => void }) {
  return <div role="alert" className="feedback"><p>{error}</p><button onClick={retry}>Try again</button></div>
}

export function Pagination({ page }: { page: Page }) {
  const [query] = useSearchParams()
  if (page.pages < 2) return null
  function pageUrl(number: number) {
    const next = new URLSearchParams(query)
    next.set('page', String(number))
    return '?' + next.toString()
  }
  return <nav className="pagination" aria-label="Pagination">
    {page.number > 1 && <Link to={pageUrl(page.number - 1)}>Previous</Link>}
    <span>Page {page.number} of {page.pages}</span>
    {page.number < page.pages && <Link to={pageUrl(page.number + 1)}>Next</Link>}
  </nav>
}

const amsterdam = 'Europe/Amsterdam'
export function dateText(value: string, options: Intl.DateTimeFormatOptions, timeZone = amsterdam) {
  return new Intl.DateTimeFormat('en-GB', { timeZone, ...options }).format(new Date(value))
}
export function eventTime(value: string) {
  return dateText(value, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
}
export function shortDate(value: string) {
  return dateText(value, { day: 'numeric', month: 'short', year: 'numeric' })
}
export function capitalize(value: string) {
  return value.charAt(0).toUpperCase() + value.slice(1)
}
