import { Alert, Button, MenuItem, Stack, TextField } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { RecordDrawer } from '../crm/ui'
import { workspaceKey } from '../../app/queryClient'
import { messageFor } from '../../shared/http'
import { LoadError, Loading } from '../../shared/ui'
import { openerQuery, saveOpener } from './queries'
import type { Opener } from './queries'

export function OpenerEditor({id, close}: {id: string; close: () => void}) {
  const data = useQuery(openerQuery(id))
  return <RecordDrawer label={data.data ? `Call opener for ${data.data.campaign}` : 'Campaign call opener'} close={close}>
    {data.data ? <OpenerForm key={data.data.version ?? id} id={id} opener={data.data} close={close}/> :
      data.error ? <LoadError error={messageFor(data.error, 'Could not load the campaign opener.')} retry={() => void data.refetch()}/> : <Loading/>}
  </RecordDrawer>
}

function OpenerForm({id, opener, close}: {id: string; opener: Opener; close: () => void}) {
  const [selected, setSelected] = useState(opener.experiment ?? '')
  const client = useQueryClient()
  const save = useMutation({
    mutationFn: (values: Pick<Opener, 'version' | 'opener' | 'script' | 'experiment'>) => saveOpener(id, values),
    onSuccess: () => {
      void client.invalidateQueries({queryKey: workspaceKey})
      close()
    },
  })
  return <Stack component="form" gap={2} onSubmit={event => {
    event.preventDefault()
    const input = new FormData(event.currentTarget)
    save.mutate({version: opener.version, opener: String(input.get('opener')), script: String(input.get('script')), experiment: selected || null})
  }}>
    <TextField name="opener" label="Campaign opener" defaultValue={opener.opener} multiline minRows={2} required
      slotProps={{htmlInput: {maxLength: 4000}}}/>
    <TextField name="script" label="Call notes and script" defaultValue={opener.script} multiline minRows={4}
      slotProps={{htmlInput: {maxLength: 12000}}}/>
    <TextField select label="Opener test" value={selected} onChange={event => setSelected(event.target.value)}
      helperText="Set Opener A and Opener B in Tests/Experiments. Eligible calls use the company’s assigned version.">
      <MenuItem value="">Campaign opener only</MenuItem>
      {selected && !opener.experiments.some(test => test.id === selected) && <MenuItem value={selected}>Previously linked test</MenuItem>}
      {opener.experiments.map(test => <MenuItem key={test.id} value={test.id}>{test.code} · {test.status}</MenuItem>)}
    </TextField>
    {save.error && <Alert severity="error">{messageFor(save.error, 'Could not save this opener.')}</Alert>}
    <Stack direction="row"><Button type="submit" disabled={save.isPending}>Save opener</Button></Stack>
  </Stack>
}
