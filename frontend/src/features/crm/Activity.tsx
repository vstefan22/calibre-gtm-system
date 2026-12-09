import { Button, Stack, TableCell, TableRow, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { DataTable, EmptyRow, Pagination } from '../../shared/ui'
import { crmList, useCrmWrite } from './api'
import { SourceEvidence } from './Main'
import type { Event } from './types'
import { display, Facts, Filters, QueryStatus, RecordDrawer, WriteMessage } from './ui'

export function Activity() {
  const {search} = useLocation()
  const records = useQuery(crmList<Event>('activity',search))
  const [detail,setDetail] = useState<Event>()
  return <>
    <Filters names={['q','start','end','company','person','role','channel','type','response','campaign','experiment','group','source','sync']}/>
    {!records.data ? <QueryStatus error={records.error} retry={() => void records.refetch()}/> : <>
      <DataTable columns={['Date','Company','Contact','Campaign','Experiment','Channel','Activity','Response','Source','Sync']}>
        {records.data.rows.length ? records.data.rows.map(record => <TableRow key={record.id}>
          <TableCell>{display(record.date)}</TableCell><TableCell>{display(record.company_label)}</TableCell>
          <TableCell>{display(record.contact_name)}</TableCell><TableCell>{display(record.campaign)}</TableCell>
          <TableCell>{display(record.test)}</TableCell><TableCell>{display(record.channel)}</TableCell>
          <TableCell><Button variant="text" onClick={() => setDetail(record)}>{record.kind}</Button></TableCell>
          <TableCell>{display(record.response)}</TableCell><TableCell>{record.source}</TableCell><TableCell>{display(record.sync_status)}</TableCell>
        </TableRow>) : <EmptyRow columns={10}>No matching activity.</EmptyRow>}
      </DataTable><Pagination page={records.data.page}/>
    </>}
    {detail && <ActivityDetail key={detail.id} entry={detail} close={() => setDetail(undefined)}/>}
  </>
}

function ActivityDetail({ entry, close }: {entry: Event; close: () => void}) {
  const write = useCrmWrite()
  return <RecordDrawer label={entry.kind} close={close}>
    <Stack direction="row" gap={2} mb={2}>
      {entry.prospect && <Link to={`/crm/main/?prospect=${entry.prospect}`}>Open prospect</Link>}
      {entry.dial_attempt && <Link to={`/?show=done&attempt=${entry.dial_attempt}`}>Open call review</Link>}
      {entry.deal && <Link to={`/crm/opportunities/?deal=${entry.deal}`}>Open opportunity</Link>}
    </Stack>
    <Facts data={entry} omit={['id','prospect','deal','company','contact','touch','dial_attempt']}/>
    <SourceEvidence id={entry.id}/>
    <Stack component="form" gap={2} mt={2} onSubmit={event => {
      event.preventDefault()
      if (write.isPending) return
      const notes = new FormData(event.currentTarget).get('notes')
      write.mutate({path:`activity/${entry.id}/amend/`,data:{key:crypto.randomUUID(),notes}})
    }}>
      <TextField name="notes" label="Amendment note" required multiline/>
      <Button type="submit" disabled={write.isPending}>Add audit amendment</Button>
      <WriteMessage error={write.error} ok={write.isSuccess ? 'Amendment added to Activity Log.' : undefined}/>
    </Stack>
  </RecordDrawer>
}
