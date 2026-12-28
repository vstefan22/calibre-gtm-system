import { Box, Tab, Tabs, Typography } from '@mui/material'
import { Link, Navigate, useLocation, useParams } from 'react-router-dom'
import { Activity } from './Activity'
import { Offers } from './Offers'
import { Experiments } from './Experiments'
import { Main } from './Main'
import { Intelligence } from './Intelligence'
import { Variants } from './Variants'
import { Opportunities } from './Opportunities'

const tabs = [
  ['main','Main CRM',Main],['offers','Offers',Offers],['intelligence','Revenue Intelligence',Intelligence],['experiments','Tests/Experiments',Experiments],
  ['activity','Activity Log',Activity],['opportunities','Opportunities',Opportunities],['variants','Message variants',Variants],
] as const

export function CRM() {
  const {section} = useParams()
  const {search} = useLocation()
  if (section === 'metrics') return <Navigate to={'/crm/intelligence/' + search} replace/>
  if (section === 'campaigns') return <Navigate to={'/crm/offers/' + search} replace/>
  const selected = tabs.find(([key])=>key===section)
  if (!selected) return <Navigate to="/crm/main/" replace/>
  const [key,label,Screen] = selected
  return <>
    <Box sx={{borderBottom:1,borderColor:'divider',mb:3}}>
      <Tabs value={key} variant="scrollable" scrollButtons="auto" aria-label="CRM sections">
        {tabs.map(([value,name])=><Tab component={Link} to={`/crm/${value}/`} key={value} value={value} label={name} id={`crm-tab-${value}`} aria-controls={`crm-panel-${value}`}/>)}
      </Tabs>
    </Box>
    <Typography variant="h4" component="h1" gutterBottom>{label}</Typography>
    <Box role="tabpanel" id={`crm-panel-${key}`} aria-labelledby={`crm-tab-${key}`}><Screen/></Box>
  </>
}
