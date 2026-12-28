import { Alert, Avatar, Box, Button, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Stack, TextField, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { messageFor } from '../../shared/http'
import { editorialQuery, useEditorialWrite } from './api'
import type { Detail, Voice } from './api'
import { labels, matches, wordCount } from './cards'
import type { Card, Cards, Profile, Suggestion } from './cards'

const profiles = editorialQuery<Profile[]>('quote-profiles/')

export function QuoteCardProfileEditor({voice}: {voice: Voice}) {
  const query = useQuery(profiles)
  const profile = query.data?.find(p => p.voice_id === voice.id)
  const save = useEditorialWrite()
  if (query.isError) return <Alert severity="error">Could not load the quote card profile.</Alert>
  if (!query.data) return null
  return <Stack component="form" gap={1.5} key={profile?.version ?? 0} onSubmit={event => {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    data.set('version', String(profile?.version ?? 0))
    if (!(data.get('avatar') as File)?.size) data.delete('avatar')
    save.mutate({path: 'voices/' + voice.id + '/quote-profile/', data})
  }}>
    <Typography variant="h6">Quote card profile</Typography>
    <Stack direction="row" alignItems="center" gap={2}>
      <Avatar src={profile?.avatar ?? undefined} sx={{width: 64, height: 64, bgcolor: '#29323A'}}>
        {(profile?.display_name ?? voice.label).slice(0,1)}
      </Avatar>
      <Box sx={{minWidth: 0}}>
        <Typography variant="body2" component="label" htmlFor="card-avatar">Profile picture · JPEG or PNG up to 5 MB</Typography>
        <input id="card-avatar" name="avatar" type="file" accept="image/png,image/jpeg" style={{display:'block', maxWidth:'100%'}}/>
        {profile?.avatar && <FormControlLabel control={<Checkbox name="remove"/>} label="Remove picture and use initials"/>}
      </Box>
    </Stack>
    <Stack direction={{xs:'column',sm:'row'}} gap={1.5}>
      <TextField fullWidth label="Display name" name="display_name" required defaultValue={profile?.display_name ?? voice.label}/>
      <TextField fullWidth label="Handle" name="handle" placeholder="@name" required defaultValue={profile?.handle}/>
    </Stack>
    <FormControlLabel control={<Checkbox name="auto_generate" defaultChecked={profile?.auto_generate ?? false}/>}
      label="Automatically generate previews for new text drafts"/>
    <Box><Button type="submit" disabled={save.isPending}>Save card profile</Button></Box>
    {save.isSuccess && <Alert severity="success">Card profile saved.</Alert>}
    {save.isError && <Alert severity="error">{messageFor(save.error, 'Could not save this profile.')}</Alert>}
  </Stack>
}

function Preview({card, onLoad}: {card: Card; onLoad?: () => void}) {
  if (!card.preview_url) return null
  return <Box component="a" href={card.preview_url} target="_blank" rel="noreferrer" title="Open full-size PNG" sx={{display:'block'}}>
    <Box component="img" onLoad={onLoad} src={card.preview_url} alt={card.name + ' · ' + card.handle + ' — ' + card.quote}
      sx={{display:'block', width:'100%', aspectRatio:'1'}}/>
  </Box>
}

export function QuoteCardPanel({slot}: {slot: Detail}) {
  const path = 'slots/' + slot.id + '/quote-cards/'
  const authors = useQuery(profiles)
  const repair = useEditorialWrite()
  const query = useQuery({...editorialQuery<Cards>(path),
    refetchInterval: q => q.state.data?.previews.some(c => c.status === 'pending') ? 2000 : false})
  const [open, setOpen] = useState(false)
  const data = query.data
  if (query.isError || authors.isError) return <Alert severity="error">Could not load quote cards. Reload the draft.</Alert>
  if (!data || !authors.data || data.revision_id !== slot.revision?.id) return null
  const card = data.attached ?? data.previews.find(c => c.preview_url) ?? data.previews[0]
  const history = [...data.previews, ...data.history].filter(c => c.download_url && c.id !== card?.id)
  return <Stack gap={1.25} sx={{py:2, borderBlock:'1px solid', borderColor:'divider'}}>
    <Stack direction="row" justifyContent="space-between" alignItems="center">
      <Typography fontWeight={650}>Quote card</Typography>
      {card && <Typography variant="body2" color="text.secondary" role="status">{labels[data.attached && card.preview_url ? 'attached' : card.status]}</Typography>}
    </Stack>
    <Stack direction={{xs:'column',sm:'row'}} gap={2} alignItems="start">
      {card?.preview_url && <Box sx={{width:'100%',maxWidth:300}}><Preview card={card}/></Box>}
      <Stack gap={1} alignItems="start">
        {!authors.data.length ? <Typography variant="body2">Choose a voice in Voices and save its quote card profile to get started.</Typography> : <>
          {card?.status === 'failed' && (card.applied ? <>
            <Alert severity="warning">The attached PNG is unavailable.</Alert>
            <Button disabled={repair.isPending} onClick={() => repair.mutate({path:'quote-cards/' + card.id + '/repair/',data:{}})}>
              Restore exact PNG
            </Button>
            {repair.isError && <Alert severity="error">{messageFor(repair.error,'Could not restore this image.')}</Alert>}
          </> : <Alert severity="warning">Couldn’t generate this image. Open the editor to retry.</Alert>)}
          {card?.status === 'needs_input' && <Typography>Write a short quote to create a card.</Typography>}
          <Button variant="outlined" onClick={() => setOpen(true)}>
            {card?.preview_url ? data.attached ? 'Edit or replace card' : 'Review or edit card' : 'Generate quote card'}
          </Button>
        </>}
        {card?.download_url && <Button component="a" variant="text" href={card.download_url}>Download PNG</Button>}
      </Stack>
    </Stack>
    {history.length > 0 && <details><summary>Previous cards</summary>{history.map(c =>
      <Typography key={c.id} variant="body2"><a href={c.download_url!}>{c.quote}</a></Typography>)}</details>}
    {open && <QuoteCardEditor path={path} slot={slot} data={data} authors={authors.data} close={() => setOpen(false)}/>}
  </Stack>
}

type EditorProps = {path: string; slot: Detail; data: Cards; authors: Profile[]; close: () => void}

function QuoteCardEditor({path, slot, data, authors, close}: EditorProps) {
  const initial = data.previews.find(c => c.preview_url) ?? data.previews[0] ?? data.attached
  const revision = slot.revision!
  const [version] = useState(slot.version)
  const [preview, setPreview] = useState<Card | undefined>(initial?.applied ? undefined : initial)
  const [author, setAuthor] = useState(initial?.profile_id ?? authors.find(a => a.voice_id === revision.voice_id)?.id ?? authors[0].id)
  const [input, setInput] = useState<Suggestion>(initial?.quote ? initial : data.suggestions[0] ?? {quote:'',quote_source:'custom'})
  const [loaded, setLoaded] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const generate = useEditorialWrite()
  const apply = useEditorialWrite()
  const replace = revision.format !== 'text' || slot.assets.length > 0
  const busy = generate.isPending || apply.isPending
  const shown = preview?.status === 'pending' ? data.previews.find(c => c.id === preview.id) : preview
  const current = loaded === shown?.id && matches(shown, authors.find(p => p.id === author), input.quote) && slot.version === version
  const base = {version, revision_id: revision.id}
  function change(next: Suggestion) {
    setConfirmed(false)
    setInput(next)
  }
  return <Dialog open maxWidth="md" fullWidth onClose={busy ? undefined : close}>
    <DialogTitle>Quote card</DialogTitle>
    <DialogContent dividers>
      <Stack direction={{xs:'column',md:'row'}} gap={3}>
        <Stack gap={1.5} sx={{flex:1,minWidth:0}}>
          <TextField select label="Author" value={author} disabled={busy} onChange={e => {setAuthor(e.target.value); setConfirmed(false)}}>
            {authors.map(p => <MenuItem value={p.id} key={p.id}>{p.display_name} · {p.handle}</MenuItem>)}
          </TextField>
          <Typography variant="body2" fontWeight={650}>Suggestions · up to 15 words</Typography>
          {data.suggestions.map(s => <Button variant="outlined" sx={{textAlign:'left',justifyContent:'start',whiteSpace:'normal'}}
            key={s.quote} disabled={busy} onClick={() => change(s)}>{s.quote}</Button>)}
          <Button variant="text" disabled={busy} onClick={() => change({quote:revision.copy,quote_source:'full'})}>Use full post</Button>
          <TextField label="Quote" multiline minRows={4} maxRows={9} disabled={busy} value={input.quote}
            onChange={e => change({quote:e.target.value, quote_source:'custom'})}
            helperText={wordCount(input.quote) + ' words · ' + input.quote.length + ' characters · Edits leave the post unchanged'}/>
          <Button disabled={busy || !input.quote.trim() || slot.version !== version} onClick={() => {
            setConfirmed(false)
            generate.mutate({path,data:{...base,profile_id:author,quote:input.quote,quote_source:input.quote_source}},
              {onSuccess: result => {const card = result as Card; setPreview(card); change(card)}})
          }}>{generate.isPending ? 'Generating…' : preview ? 'Regenerate preview' : 'Generate preview'}</Button>
          {generate.isError && <Alert severity="error">{messageFor(generate.error,'Could not generate a preview.')}</Alert>}
        </Stack>
        <Stack gap={1} sx={{flex:1,minWidth:0}}>
          {shown?.preview_url ? <Preview key={shown.id} card={shown} onLoad={() => setLoaded(shown.id)}/> : data.attached?.preview_url ? <Preview card={data.attached}/> : null}
          {shown?.stale && <Alert severity="info">This author profile changed. Regenerate the preview.</Alert>}
          {shown?.status === 'pending' && <Typography role="status">Rendering image…</Typography>}
          <Typography variant="body2" color="text.secondary">{current ? '1600 × 1600 PNG · Open image for full size' :
            'Generate a preview with your current wording and author before applying.'}</Typography>
          {shown?.download_url && <Button component="a" variant="text" href={shown.download_url}>Download preview PNG</Button>}
        </Stack>
      </Stack>
      {(replace || slot.approved || slot.scheduling !== 'unconfirmed') && <Alert severity="warning" sx={{mt:2}}>
        {replace && 'This replaces current attachments in a new revision. '}Approval will reset. Update any existing LinkedIn schedule manually.
      </Alert>}
      {slot.version !== version && <Alert severity="warning">The draft changed. Close and reopen this editor.</Alert>}
      <FormControlLabel sx={{mt:1}} control={<Checkbox disabled={!current || busy} checked={confirmed && current}
        onChange={e => setConfirmed(e.target.checked)}/>} label="I have reviewed the wording, attribution and image rights and confirm this card is suitable for publication."/>
      {apply.isError && <Alert severity="error">{messageFor(apply.error,'Could not apply this preview.')}</Alert>}
    </DialogContent>
    <DialogActions>
      <Button variant="text" disabled={busy} onClick={close}>Cancel</Button>
      <Button disabled={!confirmed || !current || busy} onClick={() => apply.mutate({
        path:path + shown!.id + '/apply/', data:{...base,confirmed,replace}
      }, {onSuccess:close})}>Apply as new revision</Button>
    </DialogActions>
  </Dialog>
}
