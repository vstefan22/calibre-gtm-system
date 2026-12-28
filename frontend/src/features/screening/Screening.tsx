import { Checkbox, FormControlLabel, MenuItem, Stack, TableCell, TableRow, TextField } from '@mui/material'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { messageFor, request } from '../../shared/http'
import { RescueQueue } from './Rescue'
import type { Page } from '../../shared/types'
import { DataTable, EmptyRow, LoadError, Loading, Pagination, shortDate } from '../../shared/ui'

type ScreeningData = {
  offers: Record<string, string>; results: Record<string, string>; page: Page
  rows: {id: string; company_id: string; company: string; domain: string; observed_at: string; source_url: string;
    offers: {offer: string; result: string; checks: string[]}[]}[]
}

export function Screening() {
  const [params, setParams] = useSearchParams()
  const rescue = params.get('offer') === 'rescue' && params.get('history') !== '1'
  const data = useQuery({queryKey: ['screening', params.toString()],
    queryFn: () => request<ScreeningData>('/api/screening/?' + params.toString()), placeholderData: keepPreviousData})
  function edit(name: string, value: string) {
    setParams(previous => {
      const next = new URLSearchParams(previous)
      if (name !== 'candidate') next.delete('page')
      if (name === 'offer' || name === 'queue') next.delete('candidate')
      next.set(name, value)
      return next
    }, {replace: true})
  }
  return <>
    <header className="page-head"><h1>Screening</h1><p>Choose an offer to see its screening decisions. Open a company for its evidence and full history.</p></header>
    <p><Link to="/screening/drupal/">Drupal 7 migration</Link> · <Link to="/operations/">Run company screening</Link> · <Link to="/screening/results/">Screening results</Link> · <Link to="/screening/excluded/">Excluded companies</Link></p>
    <Stack direction="row" flexWrap="wrap" gap={1.5} mb={2}>
      <TextField label="Search company or evidence" value={params.get('q') ?? ''} onChange={event => edit('q', event.target.value)}/>
      <FormControlLabel label="Include past intake decisions" control={<Checkbox checked={params.get('history') === '1'}
        onChange={event => edit('history', event.target.checked ? '1' : '')}/>}/>
      {data.data && <>
        <TextField select label="Offer" value={params.get('offer') ?? ''} onChange={event => edit('offer', event.target.value)} sx={{minWidth: 175}}>
          <MenuItem value="">All offers</MenuItem>
          {Object.entries(data.data.offers).map(([value, name]) => <MenuItem value={value} key={value}>{name}</MenuItem>)}
        </TextField>
        {!rescue && <TextField select label="Screening result" value={params.get('result') ?? 'fail'} onChange={event => edit('result', event.target.value)} sx={{minWidth: 175}}>
          <MenuItem value="">All results</MenuItem>
          {Object.entries(data.data.results).map(([value, name]) => <MenuItem value={value} key={value}>{name}</MenuItem>)}
        </TextField>}
      </>}
    </Stack>
    {rescue ? <RescueQueue params={params} edit={edit}/> : <>
    {data.error && <LoadError error={messageFor(data.error, 'Could not load screening results.')} retry={() => void data.refetch()}/>}
    {data.data ? <div aria-busy={data.isFetching}>
      <DataTable columns={['Company', 'Observed', 'Offer decisions', 'Source']}>
        {data.data.rows.length ? data.data.rows.map(row => <TableRow key={row.id}>
          <TableCell><Link to={`/companies/${row.company_id}/`}>{row.company}</Link><br/>{row.domain}</TableCell>
          <TableCell>{shortDate(row.observed_at)}</TableCell>
          <TableCell>{row.offers.map(item => <div key={item.offer}>
            <strong>{item.offer} · {item.result}</strong>
            {item.checks.length > 0 && <div>{item.checks.join(', ')}</div>}
          </div>)}</TableCell>
          <TableCell>{/^https?:\/\//i.test(row.source_url) && <a href={row.source_url} target="_blank" rel="noreferrer">Evidence source</a>}</TableCell>
        </TableRow>) : <EmptyRow columns={4}>No companies match these filters.</EmptyRow>}
      </DataTable>
      {data.data.page.pages > 1 && <Pagination page={data.data.page}/>}
    </div> : !data.error && <Loading/>}
    </>}
  </>
}
