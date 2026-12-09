import { Alert, Button, Stack, TextField } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { workspaceKey } from '../../app/queryClient'
import { messageFor, request } from '../../shared/http'
import { LoadError, Loading } from '../../shared/ui'

type Preferences = { follow_up_days: number }
const settingsKey = [...workspaceKey, 'settings']

export function Settings() {
  const client = useQueryClient()
  const settings = useQuery({
    queryKey: settingsKey,
    queryFn: ({ signal }) => request<Preferences>('/api/settings/', { signal }),
  })
  const [days, setDays] = useState<string>()
  const save = useMutation({
    mutationFn: (data: Preferences) => request<Preferences, Preferences>('/api/settings/', { method: 'POST', data }),
    onSuccess: data => {
      client.setQueryData(settingsKey, data)
      setDays(undefined)
    },
  })

  return <>
    <header className="page-head"><h1>Settings</h1></header>
    {!settings.data ? (settings.error ?
      <LoadError error={messageFor(settings.error, 'Could not load settings.')} retry={() => void settings.refetch()}/> :
      <Loading/>) :
      <Stack component="form" gap={2} alignItems="flex-start" onSubmit={event => {
        event.preventDefault()
        if (days !== undefined && !save.isPending) save.mutate({ follow_up_days: Number(days) })
      }}>
        <TextField type="number" label="Call follow-up delay (days)" required disabled={save.isPending}
          value={days ?? settings.data.follow_up_days}
          onChange={event => { save.reset(); setDays(event.target.value) }}
          slotProps={{ htmlInput: { min: 1, max: 365, step: 1 } }}
          helperText="Calendar days after a call is logged. DNC has no follow-up."/>
        <Button type="submit" disabled={save.isPending || days === undefined}>Save settings</Button>
        {save.error && <Alert severity="error">{messageFor(save.error, 'Could not save settings. Try again.')}</Alert>}
        {save.isSuccess && <Alert severity="success">Settings saved.</Alert>}
      </Stack>}
  </>
}
