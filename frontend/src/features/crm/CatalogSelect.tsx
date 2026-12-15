import { MenuItem, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { catalogQuery } from './api'
import { campaignStatuses } from './types'

export function CatalogSelect({ field, name = field, selected = '', assignment = false, disabled = false, change }: {
  field: 'campaign' | 'experiment' | 'country' | 'role' | 'status' | 'experiment_status' | 'linkedin_status' | 'next_action' | 'stage'
  name?: string
  selected?: string
  assignment?: boolean
  disabled?: boolean
  change?: (value: string) => void
}) {
  const catalog = useQuery(catalogQuery)
  const campaigns = catalog.data?.campaigns ?? []
  const options = {
    campaign: campaigns.filter(c => !assignment || ['active', 'in_preparation'].includes(c.status) || c.name === selected)
      .map(c => ({ value: c.name, label: c.status === 'active' ? c.name : `${c.name} · ${campaignStatuses[c.status]}` })),
    experiment: (catalog.data?.experiments ?? []).map(e => ({ value: e.code, label: e.code })),
    country: (catalog.data?.countries ?? []).map(country => ({value: country, label: country})),
    role: (catalog.data?.roles ?? []).map(role => ({value: role, label: role})),
    next_action: (catalog.data?.next_actions ?? []).map(action => ({value: action, label: action})),
    stage: (catalog.data?.opportunity_stages ?? []).map(stage => ({value: stage, label: stage})),
    status: (catalog.data?.prospect_statuses ?? []).map(status => ({value: status, label: status})),
    experiment_status: (catalog.data?.experiment_statuses ?? []).map(status => ({value: status, label: status})),
    linkedin_status: (catalog.data?.linkedin_statuses ?? []).map(status => ({value: status, label: status})),
  }[field]
  const label = {campaign: 'Campaign', experiment: 'Experiment', country: 'Country', role: 'Role', status: 'Status',
    experiment_status: 'Status', linkedin_status: 'LinkedIn Status', next_action: 'Next action', stage: 'Stage'}[field]
  const emptyOptions = {
    campaign: ['Unassigned', 'All campaigns'],
    experiment: ['Unassigned', 'All experiments'],
    country: ['Not specified', 'All countries'],
    role: ['Not specified', 'Any role'],
    status: ['Select status', 'All statuses'],
    next_action: ['Not specified', 'All next actions'],
    stage: ['Not specified', 'All stages'],
    experiment_status: ['Select status', 'All statuses'],
    linkedin_status: ['Not specified', 'All statuses'],
  }
  const empty = emptyOptions[field][assignment ? 0 : 1]
  const state = change ? { value: selected, onChange: (event: React.ChangeEvent<HTMLInputElement>) => change(event.target.value) }
    : { defaultValue: selected }
  return <TextField select name={name} label={label} {...state}
    disabled={disabled || !catalog.data} error={Boolean(catalog.error)}
    helperText={catalog.error ? `Could not load ${label.toLowerCase()} choices.` : undefined}
    slotProps={{inputLabel: {shrink: true}, select: {displayEmpty: true}}}>
    <MenuItem value="" disabled={field === 'status' && assignment}>{empty}</MenuItem>
    {selected && !options.some(option => option.value === selected) &&
      <MenuItem value={selected} disabled={assignment && (field === 'role' || field === 'status')}>{selected}</MenuItem>}
    {options.map(option => <MenuItem key={option.value} value={option.value}>{option.label}</MenuItem>)}
  </TextField>
}
