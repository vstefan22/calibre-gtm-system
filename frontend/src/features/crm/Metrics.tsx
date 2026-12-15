import { Box, Chip, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useLocation } from 'react-router-dom'
import { crmQuery } from './api'
import type { Section } from './types'
import { display, FactsTable, Filters, QueryStatus } from './ui'

export function Metrics() {
  const {search} = useLocation()
  const data = useQuery(crmQuery<{as_of: string; sections: Section[]}>('metrics/' + search))
  return <>
    <Filters names={['start', 'end', 'campaign', 'experiment', 'role']}/>
    {!data.data ? <QueryStatus error={data.error} retry={() => void data.refetch()}/> : <>
      {data.data.sections.filter(section => section.code === 'current').map(section =>
        <Box component="section" id="metrics-current" key={section.code} mb={3}>
          <Typography variant="h6" component="h2" mb={1}>{section.title}</Typography>
          <dl className="summary metrics-current-state">
            {section.rows.map(item => <div key={String(item.label)}><dt>{item.label}</dt><dd>{display(item.value)}</dd></div>)}
          </dl>
        </Box>)}
      <Stack component="nav" direction="row" flexWrap="wrap" gap={1} my={2} aria-label="Metrics sections">
        {data.data.sections.filter(section => section.code !== 'current').map(section => <Chip key={section.code}
          component="a" href={`#metrics-${section.code}`} clickable label={section.title}/>)}
      </Stack>
      {data.data.sections.filter(section => section.code !== 'current').map(section =>
        <Box component="section" id={`metrics-${section.code}`} key={section.code} mb={4}>
          <Typography variant="h6" component="h2" mb={1}>{section.title}</Typography>
          <FactsTable rows={section.rows}/>
        </Box>)}
    </>}
  </>
}
