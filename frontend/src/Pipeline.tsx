import type { FormEvent } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useResource } from './api'
import type { PipelineData } from './contracts'
import { LoadError, Loading, Pagination } from './ui'

export function Pipeline() {
  const { search } = useLocation()
  const navigate = useNavigate()
  const [query] = useSearchParams()
  const pipeline = useResource<PipelineData>('/api/pipeline/' + search)
  const term = query.get('q') ?? ''

  function searchCompanies(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const value = new FormData(event.currentTarget).get('q')?.toString().trim() ?? ''
    navigate(value ? { search: new URLSearchParams({ q: value }).toString() } : '/pipeline/')
  }

  return <>
    <header className="page-head"><h1>Pipeline</h1></header>
    <form className="search" role="search" onSubmit={searchCompanies}>
      <label htmlFor="q">Find a company or evidence</label>
      <div><input id="q" name="q" type="search" key={term} defaultValue={term}/> <button>Search</button></div>
    </form>
    {pipeline.error ? <LoadError error={pipeline.error} retry={pipeline.retry} /> :
      !pipeline.result ? <Loading message="Loading Pipeline…"/> : <>
      <div className="table-wrap">
        <table>
          <thead><tr>{['Company', 'HQ', 'Opening offer', 'Readiness'].map(label => <th scope="col" key={label}>{label}</th>)}</tr></thead>
          <tbody>{pipeline.result.companies.length ? pipeline.result.companies.map(company => <tr key={company.id}>
            <td><Link to={'/companies/' + company.id + '/'}><strong>{company.name}</strong></Link><br/>
              <span className="muted">{company.domain}</span></td>
            <td>{company.country || 'Unknown'}</td>
            <td>{company.offer ?? 'Pending'}</td>
            <td>{company.readiness || 'Pilot roster verified'}</td>
          </tr>) : <tr><td colSpan={4}>No companies match this search.</td></tr>}</tbody>
        </table>
      </div>
      <Pagination page={pipeline.result.page} />
    </>}
  </>
}
