import { Button, TableCell, TableRow, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import type { FormEvent } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { DataTable, EmptyRow, LoadError, Loading, Pagination } from '../../shared/ui'
import { pipelineQuery } from './queries'

export function Pipeline() {
  const { search } = useLocation()
  const navigate = useNavigate()
  const [query] = useSearchParams()
  const pipeline = useQuery(pipelineQuery(search))
  const term = query.get('q') ?? ''

  function searchCompanies(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = new FormData(event.currentTarget).get('q')?.toString().trim() ?? ''
    navigate(value ? { search: new URLSearchParams({ q: value }).toString() } : '/pipeline/')
  }

  return <>
    <header className="page-head"><h1>Pipeline</h1></header>
    <form className="search" role="search" onSubmit={searchCompanies}>
      <TextField id="q" name="q" type="search" key={term} defaultValue={term} label="Find a company or evidence"/>
      <Button type="submit">Search</Button>
    </form>
    {!pipeline.data ? (pipeline.error ?
      <LoadError error={messageFor(pipeline.error, 'Could not load Pipeline.')} retry={() => void pipeline.refetch()}/> :
      <Loading message="Loading Pipeline…"/>) : <>
      {pipeline.error && <LoadError error="Showing the last loaded companies. Refresh failed." retry={() => void pipeline.refetch()}/>}
      <DataTable columns={['Company', 'HQ', 'Opening offer', 'Readiness']}>
        {pipeline.data.companies.length ? pipeline.data.companies.map(company => <TableRow key={company.id}>
          <TableCell><Link to={'/companies/' + company.id + '/'}><strong>{company.name}</strong></Link><br/>
            <span className="muted">{company.domain}</span></TableCell>
          <TableCell>{company.country || 'Unknown'}</TableCell>
          <TableCell>{company.offer ?? 'Pending'}</TableCell>
          <TableCell>{company.readiness || 'Pilot roster verified'}</TableCell>
        </TableRow>) : <EmptyRow columns={4}>No companies match this search.</EmptyRow>}
      </DataTable>
      <Pagination page={pipeline.data.page}/>
    </>}
  </>
}
