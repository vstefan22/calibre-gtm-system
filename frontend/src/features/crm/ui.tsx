import { Alert, Box, Button, Chip, Drawer, Stack, TextField, Typography } from '@mui/material'
import type { FormEvent, ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { DataTable, EmptyRow, LoadError, Loading } from '../../shared/ui'
import { TableCell, TableRow } from '@mui/material'
import { CatalogSelect } from './CatalogSelect'
import type { Fields, Value } from './types'

export const title = (field: string) => field.replace(/campaigns?/g, term => term === 'campaigns' ? 'offers' : 'offer').replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())
export const display = (value: Value | undefined) => value === null || value === undefined || value === '' ? '—' : String(value)

export function Filters({ names, prospectStatuses = false, experimentStatuses = false, automatic = false }: {
  names: string[]; prospectStatuses?: boolean; experimentStatuses?: boolean; automatic?: boolean
}) {
  const [values, setValues] = useSearchParams()
  const sort = values.get('sort')
  const views = {active: 'Active companies', replies: 'Replies only', open: 'Open opportunities', intake: 'Company intake'}
  const scoped = Object.entries(views).filter(([field]) => values.get(field) === '1')
  function update(name: string, value: string) {
    setValues(previous => {
      const next = new URLSearchParams(previous)
      next.delete('page')
      if (value) next.set(name, value)
      else next.delete(name)
      return next
    }, {replace: true})
  }
  return <Stack component="form" direction="row" gap={1.5} flexWrap="wrap" alignItems="center" mb={2}
    key={automatic ? 'automatic' : values.toString()}
    onSubmit={event => {
      event.preventDefault()
      if (automatic) return
      const next = new URLSearchParams()
      if (sort) next.set('sort', sort)
      for (const [field, value] of new FormData(event.currentTarget).entries()) {
        if (typeof value === 'string' && value.trim()) next.set(field, value.trim())
      }
      setValues(next)
    }}>
    {names.map(name => name === 'campaign' || name === 'experiment' || name === 'country' || name === 'role' || name === 'next_action' || name === 'stage' ||
      (name === 'status' && (prospectStatuses || experimentStatuses))
      ? <CatalogSelect key={name} field={name === 'status' && experimentStatuses ? 'experiment_status' : name}
        name={name} selected={values.get(name) ?? ''} change={automatic ? value => update(name, value) : undefined}/>
      : <TextField key={name} name={name} label={name === 'q' ? 'Search' : title(name)}
      type={['date', 'start', 'end'].includes(name) ? 'date' : 'text'}
      {...(automatic ? {value: values.get(name) ?? '', onChange: event => update(name, event.target.value)}
        : {defaultValue: values.get(name) ?? ''})}
      slotProps={{ inputLabel: { shrink: true } }}/>)}
    {scoped.map(([field, label]) => <Box key={field}>
      <input type="hidden" name={field} value="1"/>
      <Chip label={label} onDelete={() => {
        const next = new URLSearchParams(values)
        next.delete(field)
        setValues(next)
      }}/>
    </Box>)}
    {!automatic && <Button type="submit">Apply filters</Button>}
    <Button variant="text" onClick={() => setValues(sort ? {sort} : {})}>Clear</Button>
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

export function TextForm({ fields, values = {}, pending, label = 'Save', submit, children, beforeFields, labels = {}, required = [] }: {
  fields: string[]; values?: Fields; pending: boolean; label?: string; submit: (values: Fields) => void
  children?: ReactNode; beforeFields?: ReactNode; labels?: Record<string, string>; required?: string[]
}) {
  const selectionValues: Fields = {
    ...values,
    country: values.country_option ?? values.country ?? '',
    buyer_role: values.role_option || values.buyer_role || '',
  }
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending) return
    const form = Object.fromEntries(new FormData(event.currentTarget).entries())
    const changes: Fields = {}
    for (const field of fields) {
      if (!(field in form)) continue
      const current = form[field]?.toString() ?? ''
      if (current === String(selectionValues[field] ?? '')) continue
      changes[field] = current === '' && (['campaign', 'test'].includes(field) || field.endsWith('_date') || /spend|count|revenue|collected|days|value|users/.test(field)) ? null : current
    }
    submit(changes)
  }
  return <Stack component="form" spacing={2} onSubmit={save} my={2}>
    {beforeFields}
    {fields.map(field => field === 'campaign' || field === 'country' || field === 'buyer_role' || field === 'linkedin_status' ||
      field === 'test' || field === 'next_action' || field === 'stage'
      ? <CatalogSelect key={field} field={field === 'buyer_role' ? 'role' : field === 'test' ? 'experiment' : field} name={field}
        selected={String(selectionValues[field] ?? '')} assignment/>
      : <TextField key={field} name={field} label={field === 'linkedin' ? 'LinkedIn URL' :
        field === 'linkedin_status' ? 'LinkedIn status' : labels[field] ?? title(field)} defaultValue={String(values[field] ?? '')}
      required={required.includes(field)}
      type={field.endsWith('_date') || field.startsWith('enrollment_') ? 'date' : 'text'}
      multiline={['notes', 'personalization', 'problem', 'pain', 'integrations', 'risk_notes', 'decision'].includes(field)}
      slotProps={{ inputLabel: { shrink: true } }}/>)}
    {children}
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
