import { Alert, Button, LinearProgress, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TableSortLabel } from '@mui/material'
import type { ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import type { Page } from './types'

export function Loading({ message = 'Loading workspace…' }: { message?: string }) {
  return <div role="status"><p>{message}</p><LinearProgress aria-label={message}/></div>
}

export function LoadError({ error, retry }: { error: string; retry: () => void }) {
  return <Alert severity="error" action={<Button variant="outlined" color="inherit" onClick={retry}>Try again</Button>}>{error}</Alert>
}

type TableColumn = string | { label: string; direction: 'asc' | 'desc' | false; sort: () => void }

export function DataTable({ columns, children, className }: { columns: TableColumn[]; children: ReactNode; className?: string }) {
  return <TableContainer className="table-wrap">
    <Table className={className}>
      <TableHead><TableRow>{columns.map(column => typeof column === 'string' ?
        <TableCell scope="col" key={column}>{column}</TableCell> :
        <TableCell scope="col" key={column.label} sortDirection={column.direction}>
          <TableSortLabel active={Boolean(column.direction)} direction={column.direction || 'asc'} onClick={column.sort}>
            {column.label}
          </TableSortLabel>
        </TableCell>)}</TableRow></TableHead>
      <TableBody>{children}</TableBody>
    </Table>
  </TableContainer>
}

export function EmptyRow({ columns, children }: { columns: number; children: ReactNode }) {
  return <TableRow><TableCell colSpan={columns}>{children}</TableCell></TableRow>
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
