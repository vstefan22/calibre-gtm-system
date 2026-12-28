import { QuoteCardProfileEditor } from './QuoteCards'
import { Alert, Box, Button, Checkbox, FormControlLabel, MenuItem, Stack, TextField, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { messageFor } from '../../shared/http'
import { editorialQuery, useEditorialWrite } from './api'
import type { Material, Voice } from './api'
import { editorialLabel } from './format'

const kinds = ['note', 'transcript', 'case', 'public', 'asset']

export function Materials() {
  const data = useQuery(editorialQuery<Material[]>('materials/'))
  const save = useEditorialWrite()
  const [kind, setKind] = useState('note')
  return <Stack gap={2} sx={{maxWidth: 720}}>
    <Typography variant="h5" component="h2">Source material and assets</Typography>
    <Stack component="form" gap={1.5} onSubmit={event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      if (!fields.get('file') || kind !== 'asset') fields.delete('file')
      const form = event.currentTarget
      save.mutate({path: 'materials/', data: fields}, {onSuccess: () => form.reset()})
    }}>
      <TextField select name="kind" label="Material type" value={kind} onChange={event => setKind(event.target.value)}>
        {kinds.map(value => <MenuItem key={value} value={value}>{editorialLabel(value)}</MenuItem>)}
      </TextField>
      <TextField name="title" label="Title" required/>
      <TextField name="provenance" label="Where it came from" required/>
      {kind === 'asset' ? <label>Upload asset <input type="file" name="file" accept=".png,.jpg,.jpeg,.pdf" required/></label> : <>
        <TextField name="url" type="url" label="Source URL"/>
        <TextField name="excerpt" label="Pasted notes or source excerpt" multiline minRows={3}/>
        <TextField name="retrieved_on" type="date" label="Retrieved date" slotProps={{inputLabel: {shrink: true}}}/>
      </>}
      <FormControlLabel control={<Checkbox name="permitted" value="true"/>} label="Cleared for publication"/>
      {['note','transcript','case'].includes(kind) &&
        <FormControlLabel control={<Checkbox name="author_confirmed" value="true"/>} label="The author confirms these first-person details"/>}
      <Box><Button type="submit" disabled={save.isPending}>Add material</Button></Box>
      {save.isError && <Alert severity="error">{messageFor(save.error, 'Could not save this material.')}</Alert>}
      {save.isSuccess && <Alert severity="success">Material added.</Alert>}
    </Stack>
    {data.isError && <Alert severity="error">Could not load materials.</Alert>}
    <Stack component="ul" gap={1} sx={{m: 0, pl: 3}}>
      {data.data?.map(item => <li key={item.id}>
        <strong>{item.title}</strong> · {editorialLabel(item.kind)} · {item.permitted ? 'Cleared' : 'Needs permission'} · {item.access}
        {item.download && <> · <a href={item.download}>Download</a></>}
        {item.excerpt && <details><summary>Excerpt</summary><Typography>{item.excerpt}</Typography></details>}
      </li>)}
    </Stack>
  </Stack>
}

export function Voices() {
  const voices = useQuery(editorialQuery<Voice[]>('voices/'))
  const [id, setId] = useState('')
  const current = voices.data?.find(voice => voice.id === id)
  return <Stack gap={2} sx={{maxWidth: 720}}>
    <Typography variant="h5" component="h2">Voice profiles</Typography>
    {voices.isError && <Alert severity="error">Could not load voice profiles.</Alert>}
    <TextField select label="Voice profile" value={id} onChange={event => setId(event.target.value)}>
      <MenuItem value="">Add an alternate voice</MenuItem>
      {voices.data?.map(voice => <MenuItem key={voice.id} value={voice.id}>{voice.label}{voice.default ? ' (default)' : ''}</MenuItem>)}
    </TextField>
    {current && <QuoteCardProfileEditor key={current.id} voice={current}/>}
    <VoiceEditor key={(current?.id ?? 'new') + (current?.version ?? '')} voice={current} select={setId}/>
  </Stack>
}

function VoiceEditor({voice, select}: {voice?: Voice; select: (id: string) => void}) {
  const save = useEditorialWrite()
  const confirm = useEditorialWrite()
  const split = (value: FormDataEntryValue | null, separator: RegExp) => String(value ?? '').split(separator).map(s => s.trim()).filter(Boolean)
  const [instruction, setInstruction] = useState('')
  const [suggestion, setSuggestion] = useState('')
  return <>
    {voice?.reference_url && <Alert severity="info">
      LinkedIn reference unverified. {voice.samples.length ? 'The writer uses the approved samples below.' : 'Add approved sample text before running this voice.'}
    </Alert>}
    {voice && !voice.default && !voice.reference_url && !voice.samples.length &&
      <Alert severity="info">Add approved sample text before running this voice.</Alert>}
    <Stack component="form" gap={1.5} onSubmit={event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      save.mutate({path: voice ? 'voices/' + voice.id + '/' : 'voices/', data: {
        label: fields.get('label'), reference_url: fields.get('reference_url'), expected: voice?.version,
        samples: split(fields.get('samples'), /\n---\n/), preferences: split(fields.get('preferences'), /\n/),
      }}, {onSuccess: result => select((result as Voice).id)})
    }}>
      <TextField name="label" label="Voice name" defaultValue={voice?.label} required/>
      <TextField name="reference_url" label="LinkedIn profile URL" type="url" defaultValue={voice?.reference_url}
        helperText="A reference can guide style. Supply sample text for the writer."/>
      <TextField name="samples" label="Approved writing samples" multiline minRows={4}
        defaultValue={voice?.samples.join('\n---\n')} helperText="Put --- on a separate line between samples."/>
      <TextField name="preferences" label="Confirmed voice instructions" multiline minRows={2}
        defaultValue={voice?.preferences.join('\n')} helperText="One instruction per line."/>
      <Box><Button type="submit" disabled={save.isPending}>Save voice</Button></Box>
      {save.isError && <Alert severity="error">{messageFor(save.error, 'Could not save the voice.')}</Alert>}
    </Stack>
    {!!voice?.suggestions.length && <>
      <Typography variant="h6" component="h3">Suggestions from revisions</Typography>
      <TextField select label="Suggested preference" value={suggestion} onChange={event => setSuggestion(event.target.value)}>
        <MenuItem value="">Choose a suggestion</MenuItem>
        {voice.suggestions.map(item => <MenuItem value={item.id} key={item.id}>{item.text} ({item.revision_id.slice(0,8)})</MenuItem>)}
      </TextField>
      {suggestion && <Stack direction="row" gap={1}>
        <TextField label="Instruction to confirm" value={instruction} onChange={event => setInstruction(event.target.value)} fullWidth/>
        <Button disabled={!instruction.trim() || confirm.isPending} onClick={() => confirm.mutate({
          path: 'voices/' + voice.id + '/preferences/', data: {expected: voice.version, suggestion, text: instruction.trim()},
        })}>Confirm</Button>
      </Stack>}
      {confirm.isError && <Alert severity="error">{messageFor(confirm.error, 'Could not confirm the preference.')}</Alert>}
    </>}
  </>
}
