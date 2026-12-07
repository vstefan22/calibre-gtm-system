import { Alert, Box, Button, Drawer, Stack, TextField, Typography } from '@mui/material'
import type { FormEvent, ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { DataTable, EmptyRow, LoadError, Loading } from '../../shared/ui'
import { TableCell, TableRow } from '@mui/material'
import type { Fields, Value } from './types'

export const title = (field: string) => field.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())
export const display = (value: Value | undefined) => value === null || value === undefined || value === '' ? '—' : String(value)

export function Filters({ names }: { names: string[] }) {
  const [values, setValues] = useSearchParams()
  return <Stack component="form" direction="row" gap={1.5} flexWrap="wrap" alignItems="center" mb={2} key={values.toString()}
    onSubmit={event => {
      event.preventDefault()
      const next = new URLSearchParams()
      for (const [field, value] of new FormData(event.currentTarget).entries()) {
        if (typeof value === 'string' && value.trim()) next.set(field, value.trim())
      }
      setValues(next)
    }}>
    {names.map(name => <TextField key={name} name={name} label={name === 'q' ? 'Search' : title(name)}
      type={['date', 'start', 'end'].includes(name) ? 'date' : 'text'} defaultValue={values.get(name) ?? ''}
      slotProps={{ inputLabel: { shrink: true } }}/>)}
    <Button type="submit">Apply filters</Button>
    <Button variant="text" onClick={() => setValues({})}>Clear</Button>
  </Stack>
}

export function RecordDrawer({ label, close, children }: { label: string; close: () => void; children: ReactNode }) {
  return <Drawer anchor="right" open onClose={close} slotProps={{ paper: { sx: { width: 'min(660px,100vw)', p: 3 } } }}>
    <Stack direction="row" justifyContent="space-between" alignItems="center" mb={2}>
      <Typography variant="h5" component="h2">{label}</Typography><Button variant="outlined" onClick={close}>Close</Button>
    </Stack>
    {children}
  </Drawer>
}

export function QueryStatus({ error, retry }: { error: unknown; retry: () => void }) {
  return error ? <LoadError error={messageFor(error, 'Could not load CRM data.')} retry={retry}/> : <Loading/>
}

export function WriteMessage({ error, ok }: { error: unknown; ok?: string }) {
  return error ? <Alert severity="error">{messageFor(error, 'The operation could not be confirmed. Refresh before retrying.')}</Alert> :
    ok ? <Alert severity="success">{ok}</Alert> : null
}

export function Facts({ data, omit = [] }: { data: Fields; omit?: string[] }) {
  return <Box component="dl" sx={{ display: 'grid', gridTemplateColumns: 'minmax(120px, 1fr) 2fr', columnGap: 2, rowGap: .5, m: 0 }}>
    {Object.entries(data).filter(([field, value]) => !omit.includes(field) && ['string', 'number', 'boolean'].includes(typeof value) || (
      value === null && !omit.includes(field)
    )).map(([field, value]) => <Box key={field} sx={{ display: 'contents' }}>
      <Box component="dt" sx={{ color: 'text.secondary' }}>{title(field)}</Box>
      <Box component="dd" sx={{ m: 0, overflowWrap: 'anywhere', whiteSpace: 'pre-wrap' }}>{display(value)}</Box>
    </Box>)}
  </Box>
}

export function TextForm({ fields, values = {}, pending, label = 'Save', submit }: {
  fields: string[]; values?: Fields; pending: boolean; label?: string; submit: (values: Fields) => void
}) {
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const form = Object.fromEntries(new FormData(event.currentTarget).entries())
    const changes: Fields = {}
    for (const field of fields) {
      const current = form[field]?.toString() ?? ''
      if (current === String(values[field] ?? '')) continue
      changes[field] = current === '' && (field.endsWith('_date') || /spend|count|revenue|collected|days|value|users/.test(field)) ? null : current
    }
    submit(changes)
  }
  return <Stack component="form" spacing={2} onSubmit={save} my={2}>
    {fields.map(field => <TextField key={field} name={field} label={title(field)} defaultValue={String(values[field] ?? '')}
      type={field.endsWith('_date') || field.startsWith('enrollment_') ? 'date' : 'text'}
      multiline={['notes', 'personalization', 'problem', 'pain', 'integrations', 'risk_notes', 'decision', 'checkpoint'].includes(field)}
      slotProps={{ inputLabel: { shrink: true } }}/>)}
    <Button type="submit" disabled={pending}>{label}</Button>
  </Stack>
}

export function FactsTable({ rows, drill }: { rows: Fields[]; drill?: (item: Fields) => string | undefined }) {
  const columns = [...new Set(rows.flatMap(item => Object.keys(item)))].filter(field => field !== 'id')
  return <DataTable columns={columns.length ? columns.map(title) : ['Result']}>
    {rows.length ? rows.map((item, index) => <TableRow key={String(item.id ?? index)}>
      {columns.map(field => <TableCell key={field}>
        {field === 'label' && drill?.(item) ? <Link to={drill(item)!}>{display(item[field])}</Link> : display(item[field])}
      </TableCell>)}
    </TableRow>) : <EmptyRow columns={1}>No matching records.</EmptyRow>}
  </DataTable>
}
