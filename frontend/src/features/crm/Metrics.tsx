import { Alert, Box, Chip, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { Link, useLocation } from 'react-router-dom'
import { crmQuery } from './api'
import type { Section } from './types'
import { FactsTable, Filters, QueryStatus } from './ui'

export function Metrics() {
  const {search} = useLocation()
  const data = useQuery(crmQuery<{as_of:string;version:string;sections:Section[]}>('metrics/'+search))
  const params = new URLSearchParams(search)
  const dimensions = new URLSearchParams()
  for (const field of ['campaign', 'experiment']) {
    const value = params.get(field)
    if (value) dimensions.set(field, value)
  }
  return <>
    <Filters names={['start','end','campaign','experiment','role']}/>
    {!data.data ? <QueryStatus error={data.error} retry={() => void data.refetch()}/> : <>
      <Typography color="text.secondary">Amsterdam · {data.data.as_of} · {data.data.version}</Typography>
      <Stack component="nav" direction="row" flexWrap="wrap" gap={1} my={2} aria-label="Metrics sections">
        {data.data.sections.map(section => <Chip key={section.code} component="a" href={`#metrics-${section.code}`}
          clickable label={section.code + ' ' + section.title}/>)}
      </Stack>
      {data.data.sections.map(section => <Box component="section" id={`metrics-${section.code}`} key={section.code} mb={4}>
        <Stack direction="row" alignItems="center" gap={1} flexWrap="wrap" mb={1}>
          <Typography variant="h6" component="h2">{section.code} · {section.title}</Typography>
          <Chip label={section.validation} size="small" variant="outlined"/>
        </Stack>
        <Typography variant="body2" color="text.secondary" mb={1}>{section.grain} · {section.timestamp} · {section.predicate}</Typography>
        {section.limits.map(limit => <Alert severity="info" key={limit}>{limit}</Alert>)}
        <FactsTable rows={section.rows} drill={row=>row.id ? (
          section.code === 'O' || String(row.label).startsWith('Stale:') ? `/crm/opportunities/?deal=${row.id}` :
          ['M','N'].includes(section.code) && !['Orphan opportunity','Closed Lost missing reason','Proposal without qualification','Impossible milestone order'].includes(String(row.label)) ?
            `/crm/main/?prospect=${row.id}` : undefined) : undefined}/>
        {section.comparators.length > 0 && <details><summary>Imported workbook comparator</summary>
          <pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(section.comparators,null,2)}</pre></details>}
        <Link to={{pathname: section.drilldown, search: dimensions.toString()}}>Open related records</Link>
      </Box>)}
    </>}
  </>
}
