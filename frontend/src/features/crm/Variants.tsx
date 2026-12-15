import { Button, MenuItem, Stack, TableCell, TableRow, TextField, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { DataTable, EmptyRow } from '../../shared/ui'
import { crmQuery, useCrmWrite } from './api'
import { CatalogSelect } from './CatalogSelect'
import type { Detail, MessageVariant, VariantChannel } from './types'
import { QueryStatus, RecordDrawer, WriteMessage, display } from './ui'

const options = crmQuery<MessageVariant[]>('variants/')
const channels: VariantChannel[] = ['Email', 'LinkedIn']

export function Variants() {
  const data = useQuery(options)
  const [creating, setCreating] = useState(false)
  const write = useCrmWrite()
  return <>
    <Stack direction="row" gap={1} mb={2}>
      <Button onClick={() => setCreating(true)}>New message variant</Button>
      <Button component={Link} to="/crm/main/" variant="outlined">Open leads to assign variants</Button>
    </Stack>
    {data.data ? <DataTable columns={['Variant', 'Channel', 'Campaign', 'Assigned leads', 'Logged touches', 'Linked replies']}>
      {data.data.length ? data.data.map(item => <TableRow key={item.id}>
        <TableCell><details><summary>{item.name}</summary><p style={{whiteSpace: 'pre-wrap'}}>{item.copy}</p></details></TableCell>
        <TableCell>{item.channel}</TableCell><TableCell>{display(item.campaign)}</TableCell>
        <TableCell>{item.assigned}</TableCell><TableCell>{item.touches}</TableCell><TableCell>{item.replies}</TableCell>
      </TableRow>) : <EmptyRow columns={6}>No variants created yet.</EmptyRow>}
    </DataTable> : <QueryStatus error={data.error} retry={() => void data.refetch()}/>}
    {creating && <RecordDrawer label="New message variant" close={() => setCreating(false)}>
      <Stack component="form" gap={2} onSubmit={event => {
        event.preventDefault()
        const fields = Object.fromEntries(new FormData(event.currentTarget).entries())
        write.mutate({path: 'variants/', data: {...fields, campaign: fields.campaign || null}}, {
          onSuccess: () => setCreating(false),
        })
      }}>
        <TextField name="name" label="Variant name" required/>
        <TextField name="channel" label="Channel" select defaultValue="Email">
          {channels.map(channel => <MenuItem key={channel} value={channel}>{channel}</MenuItem>)}
        </TextField>
        <CatalogSelect name="campaign" field="campaign"/>
        <TextField name="copy" label="Exact message copy" multiline minRows={5} required/>
        <Button type="submit" disabled={write.isPending}>Create variant</Button>
        <WriteMessage error={write.error}/>
      </Stack>
    </RecordDrawer>}
  </>
}

export function VariantAssignments({prospect}: {prospect: Detail}) {
  const data = useQuery(options)
  const write = useCrmWrite()
  return <Stack gap={1} my={2}>
    <Typography variant="h6">Message variants</Typography>
    {data.data ? channels.map(channel => {
      const available = data.data.filter(item => item.channel === channel && (!item.campaign || item.campaign === prospect.campaign))
      const selected = prospect.message_assignments.find(item => item.channel === channel)?.variant_id ?? ''
      return <TextField key={channel} select label={channel + ' variant'} value={selected} disabled={write.isPending}
        onChange={event => write.mutate({path: `prospects/${prospect.id}/variant/`, data: {
          key: crypto.randomUUID(), channel, variant: event.target.value || null,
        }})}>
        <MenuItem value="">Unassigned</MenuItem>
        {available.map(item => <MenuItem value={item.id} key={item.id}>{item.name}</MenuItem>)}
      </TextField>
    }) : <QueryStatus error={data.error} retry={() => void data.refetch()}/>}
    {data.data?.length === 0 && <Link to="/crm/variants/">Create a message variant</Link>}
    <WriteMessage error={write.error} ok={write.isSuccess ? 'Message variant assignment saved.' : undefined}/>
  </Stack>
}
