import { Box, Button, MenuItem, Stack, TableCell, TableRow, TextField } from '@mui/material'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { OpenerEditor } from '../dialer/OpenerEditor'
import { DataTable, EmptyRow } from '../../shared/ui'
import { offersQuery, useCrmWrite } from './api'
import { campaignStatuses } from './types'
import type { Campaign, CampaignCounts } from './types'
import { QueryStatus, RecordDrawer, WriteMessage } from './ui'

const headings = ['Offer', 'Qualification criteria', 'Status', 'Active companies', 'Replies', 'Open Opportunities', 'Call opener']

function StatusOptions() {
  return Object.entries(campaignStatuses).map(([value, name]) => <MenuItem key={value} value={value}>{name}</MenuItem>)
}

function OfferRow({ campaign, editOpener }: { campaign: CampaignCounts; editOpener: () => void }) {
  const client = useQueryClient()
  const write = useCrmWrite<Campaign>()
  const filter = new URLSearchParams({campaign: campaign.name}).toString()
  const columns = [
    { count: campaign.active_companies, to: `/crm/main/?${filter}&active=1`, name: 'active companies' },
    { count: campaign.replies, to: `/crm/activity/?${filter}&replies=1`, name: 'replies' },
    { count: campaign.open_opportunities, to: `/crm/opportunities/?${filter}&open=1`, name: 'open opportunities' },
  ]
  return <TableRow sx={{"& > td, & > th": {verticalAlign: "top"}}}>
    <TableCell component="th" scope="row" sx={{fontWeight: 600, minWidth: '11rem'}}>{campaign.name}</TableCell>
    <TableCell sx={{minWidth: '20rem', maxWidth: '40ch'}}>
      {campaign.criteria.length ? <Box component="ul" sx={{m: 0, pl: 2.5, '& li + li': {mt: .5}}}>
        {campaign.criteria.map(criterion => <li key={criterion}>{criterion}</li>)}
      </Box> : 'No built-in screening criteria'}
    </TableCell>
    <TableCell>
      <TextField select size="small" value={campaign.status}
        label={`Status for ${campaign.name}`} disabled={write.isPending}
        onChange={event => write.mutate({path: `offers/${campaign.id}/`, data: {status: event.target.value}}, {
          onSuccess: saved => client.setQueryData(offersQuery.queryKey, rows =>
            rows?.map(row => row.id === saved.id ? {...row, status: saved.status} : row)),
        })}>
        {StatusOptions()}
      </TextField>
      <WriteMessage error={write.error}/>
    </TableCell>
    {columns.map(column => <TableCell key={column.name}>
      <Link to={column.to} aria-label={`${column.count} ${column.name} for ${campaign.name}`}>{column.count}</Link>
    </TableCell>)}
    <TableCell><Button variant="text" onClick={editOpener}>Edit opener</Button></TableCell>
  </TableRow>
}

export function Offers() {
  const campaigns = useQuery(offersQuery)
  const [params, setParams] = useSearchParams()
  const opener = params.get('opener')
  function editOpener(id?: string) {
    const next = new URLSearchParams(params)
    if (id) next.set('opener', id)
    else next.delete('opener')
    setParams(next)
  }
  const [creating, setCreating] = useState(false)
  const write = useCrmWrite<Campaign>()
  return <>
    <Button onClick={() => {write.reset(); setCreating(true)}} sx={{mb: 2}}>New offer</Button>
    {!campaigns.data ? <QueryStatus error={campaigns.error} retry={() => void campaigns.refetch()}/> :
      <DataTable columns={headings}>
        {campaigns.data.length ? campaigns.data.map(campaign => <OfferRow key={campaign.id} campaign={campaign} editOpener={() => editOpener(campaign.id)}/>) :
          <EmptyRow columns={headings.length}>No offers are available.</EmptyRow>}
      </DataTable>}
    {opener && <OpenerEditor key={opener} id={opener} close={() => editOpener()}/>}
    {creating && <RecordDrawer label="New offer" close={() => setCreating(false)}>
      <Stack component="form" gap={2} onSubmit={event => {
        event.preventDefault()
        const fields = new FormData(event.currentTarget)
        write.mutate({path: 'offers/', data: {name: fields.get('name'), status: fields.get('status')}},
          {onSuccess: () => setCreating(false)})
      }}>
        <TextField name="name" label="Offer name" required autoFocus slotProps={{htmlInput: {maxLength: 180}}}/>
        <TextField select name="status" label="Status" defaultValue="in_preparation">{StatusOptions()}</TextField>
        <Button type="submit" disabled={write.isPending}>Create offer</Button>
        <WriteMessage error={write.error}/>
      </Stack>
    </RecordDrawer>}
  </>
}
