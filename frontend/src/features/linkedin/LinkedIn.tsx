import { StylePicker, StyleDetail, WritingStyles } from '../../shared/WritingStyles'
import { QuoteCardPanel } from './QuoteCards'
import { labels } from './cards'
import { Alert, Box, Button, Chip, Divider, FormControlLabel, Checkbox, MenuItem, Stack, Tab, Tabs, TextField, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { Loading } from '../../shared/ui'
import { editorialQuery, useEditorialWrite } from './api'
import type { Detail, Material, Voice, Week } from './api'
import { cutoffLabel, dateLabel, editorialLabel } from './format'
import { Materials, Voices } from './Library'
import { ChatGPTConnection, chatGPTUsage } from './ChatGPTConnection'

type TabName = 'week' | 'materials' | 'voices'
const canStop = (status?: string) => ['queued', 'running', 'waiting', 'retry'].includes(status ?? '')
const statusColors = {ready: 'success', blocked: 'warning', changes_requested: 'warning'} as const
const dayFormat = {weekday: 'short', day: 'numeric', month: 'short'} as const

export function LinkedIn() {
  const [tab, setTab] = useState<TabName>('week')
  return <>
    <header className="page-head"><h1>LinkedIn Content</h1></header>
    <Tabs value={tab} onChange={(_, value: TabName) => setTab(value)} aria-label="LinkedIn Content" sx={{mb: 2}}>
      <Tab value="week" label="Weekly review"/>
      <Tab value="materials" label="Materials"/>
      <Tab value="voices" label="Voices"/>
    </Tabs>
    {tab === 'week' ? <WeeklyReview/> : tab === 'materials' ? <><WritingStyles channel="linkedin" materials/><Materials/></> : <><WritingStyles channel="linkedin"/><Voices/></>}
  </>
}

function WeeklyReview() {
  const [params, setParams] = useSearchParams()
  const monday = params.get('week')
  const [picked, setPicked] = useState('')
  const [style,setStyle] = useState('')
  const [voice, setVoice] = useState('')
  const query = useQuery({
    ...editorialQuery<Week>('week/' + (monday ? '?monday=' + encodeURIComponent(monday) : '')),
    refetchInterval: query => query.state.data?.slots.some(s => s.card_status === 'pending') || canStop(query.state.data?.run?.status) ? 3000 : false,
  })
  const voices = useQuery(editorialQuery<Voice[]>('voices/'))
  const write = useEditorialWrite()
  const week = query.data
  if (query.isError && !week) return <Alert severity="error"
    action={<Button onClick={() => void query.refetch()}>Retry</Button>}>{messageFor(query.error, 'Could not load the week.')}</Alert>
  if (!week) return <Loading/>
  const selected = week.slots.find(slot => slot.id === picked) ?? week.slots[0]
  const choices = [...new Set([week.current, week.upcoming, week.monday, ...week.weeks])]
  const hasSlots = week.slots.some(slot => slot.id)
  const busy = ['queued', 'running'].includes(week.run?.status ?? '')
  const saved = week.run?.steps.filter(step => step.status === 'done').length ?? 0
  const resume = saved > 0 && ['failed', 'stopped', 'retry'].includes(week.run?.status ?? '')
  const correction = week.run?.steps.some(step => step.stage === 'write' && step.item.includes(':') && step.status !== 'done')
  const lastDay = week.slots.at(-1)?.day ?? week.monday
  return <Stack gap={2.5}>
    <ChatGPTConnection/>
    {query.isError && <Alert severity="error" action={<Button onClick={() => void query.refetch()}>Retry</Button>}>
      Could not refresh generation status. The last known status is shown.
    </Alert>}
    {week.provider === 'disabled' && <Alert severity="warning">
      LinkedIn generation is off. Open ChatGPT subscription above, sign in if needed and select Enable subscription usage.
    </Alert>}
    {week.run?.worker_delayed && week.provider === 'openai_chatgpt' && <Alert severity="warning">
      {week.run.status === 'running' ? 'This step has gone five minutes without an update.' :
        'The worker has not picked up this step within 30 seconds of it becoming due.'}
      {' '}The worker may be busy or offline. If it isn’t running, open a terminal in the project folder and run
      <Box component="code" sx={{display: 'block', overflowWrap: 'anywhere'}}>./.venv/bin/python manage.py runworker --editorial --loop</Box>
    </Alert>}
    <Box sx={{bgcolor: 'background.paper', borderTop: '3px solid', borderColor: 'primary.main', p: {xs: 2, sm: 3}}}>
      <Stack direction={{xs: 'column', md: 'row'}} gap={2} justifyContent="space-between">
        <Box>
          <Typography variant="h5" component="h2">{dateLabel(week.monday, {day: 'numeric', month: 'long'})} – {dateLabel(lastDay, {day: 'numeric', month: 'long', year: 'numeric'})}</Typography>
          <Typography color="text.secondary">Review cutoff {cutoffLabel(week.cutoff)} Amsterdam{week.provisional ? ' (provisional)' : ''}</Typography>
          <Typography sx={{mt: 1.5, fontWeight: 700}}>{week.ready} of 7 posts ready</Typography>
        </Box>
        <Stack direction="row" gap={1} flexWrap="wrap" alignItems="flex-start">
          <TextField select label="Week" value={week.monday} onChange={event => {
            setParams(event.target.value === week.upcoming ? {} : {week: event.target.value})
            setPicked('')
          }} sx={{minWidth: 140}}>
            {choices.map(day => <MenuItem key={day} value={day}>{day === week.upcoming ? 'Upcoming week' : day === week.current ? 'Current week' : dateLabel(day, {day: 'numeric', month: 'long', year: 'numeric'})}</MenuItem>)}
          </TextField>
          {(!week.run || (week.run.status==='stopped' && week.run.has_styles===false)) && <StylePicker channel="linkedin" voice={voice||voices.data?.find(v=>v.default)?.id} value={style} onChange={setStyle}/>}
          {!week.run && <TextField select label="Generation voice" value={voice} onChange={event => {setVoice(event.target.value); setStyle("")}} sx={{minWidth: 165}}>
            <MenuItem value="">Stefan (default)</MenuItem>
            {voices.data?.filter(item => !item.default).map(item => <MenuItem key={item.id} value={item.id}>{item.label}</MenuItem>)}
          </TextField>}
          {!hasSlots && <Button variant="outlined" disabled={write.isPending}
            onClick={() => write.mutate({path: 'week/', data: {action: 'open', monday: week.monday}})}>Open week</Button>}
          {!week.released_at && !busy && <Button disabled={write.isPending || week.provider === 'disabled'} onClick={() => write.mutate({
            path: 'week/', data: {monday: week.monday, style, ...(voice && !week.run ? {voice_id: voice} : {})},
          })}>{resume ? 'Resume generation' : week.run ? 'Run now' : 'Prepare week'}</Button>}
          {!week.released_at && canStop(week.run?.status) && <Button color="error" disabled={write.isPending}
            onClick={() => write.mutate({path: 'week/', data: {action: 'stop', monday: week.monday}})}>
            Stop generation
          </Button>}
        </Stack>
      </Stack>
      {week.provider === 'openai_chatgpt' && week.run?.provider !== 'fixture' && <Typography color="text.secondary" sx={{mt: 1}}>OpenAI · ChatGPT subscription</Typography>}
      {week.run?.provider === 'fixture' && week.run.steps.some(step => step.status === 'done') &&
        <Alert severity="warning">This week contains sample content. Choose an unused week for ChatGPT.</Alert>}
      {week.run && <Box sx={{mt: 1}}>
        <Typography role="status">{editorialLabel(week.run.status)} · {editorialLabel(week.run.stage)}</Typography>
        {resume && <Typography>
          {saved} completed steps saved. {correction ? 'Next up is a draft revision.' : 'Generation will continue from the unfinished step.'}
          {' '}Only remaining work can use additional credits.
        </Typography>}
        {week.run.error && <Alert severity="warning" action={week.run.error.startsWith('ChatGPT usage is limited') ?
          <Button href={chatGPTUsage} target="_blank" rel="noreferrer">Manage usage</Button> : undefined}>{week.run.error}</Alert>}
        {!!week.run.steps.length && <details><summary>Run history and feedback used</summary>
          <ul>{week.run.steps.map(step => <li key={step.stage + step.item}>
            {step.item === 'public-research' ? 'Public web research' : editorialLabel(step.stage)} · {step.status} · {step.attempts} attempt{step.attempts === 1 ? '' : 's'}{step.error && ' · ' + step.error}
            {step.output?.usage?.model && ' · ' + step.output.usage.model}
            {step.output?.citations?.length ? <ul>{step.output.citations.map(source =>
              <li key={source.url}><a href={source.url} target="_blank" rel="noreferrer">{source.title || source.url}</a>
                {' · '}{source.searched_on}{' · Topic research'}</li>)}</ul> : null}
          </li>)}</ul>
          <Typography>Voice version {week.run.voice_version}</Typography>
          {week.run.feedback_used.length ? <ul>{week.run.feedback_used.map(item => <li key={item.id}>{item.text}</li>)}</ul> :
            <Typography>No confirmed topic directions were used.</Typography>}
        </details>}
      </Box>}
      {write.isError && <Alert severity="error">{messageFor(write.error, 'Could not update this week.')}</Alert>}
      {!!week.held.length && <details><summary>Drafts held back ({week.held.length})</summary>
        {week.held.map(item => <details key={item.id}>
          <summary>{item.angle}</summary>
          <Typography>{item.reason} {item.gaps.join(' ')}</Typography>
          {item.revision && <Typography sx={{whiteSpace: 'pre-wrap'}}>{item.revision.copy}</Typography>}
        </details>)}
      </details>}
    </Box>
    <Box sx={{display: 'grid', gridTemplateColumns: {xs: '1fr', lg: 'minmax(350px, 0.85fr) minmax(0, 1.2fr)'}, gap: 2.5, alignItems: 'start'}}>
      <Stack component="nav" aria-label="Publication days" sx={{bgcolor: 'background.paper', border: 1, borderColor: 'divider'}}>
        {week.slots.map(slot => <Box key={slot.day} sx={{
          borderBottom: 1, borderColor: 'divider', bgcolor: selected?.id && selected.id === slot.id ? 'action.selected' : 'transparent',
        }}>
          <Button fullWidth variant="text" disabled={!slot.id} onClick={() => setPicked(slot.id ?? '')}
            aria-current={selected?.id && selected.id === slot.id ? 'true' : undefined}
            sx={{justifyContent: 'start', textAlign: 'left', px: 2, py: 1.25, color: 'text.primary'}}>
            <Box sx={{display: 'grid', gridTemplateColumns: '95px minmax(0,1fr)', width: '100%', gap: 1}}>
              <Typography fontWeight={650}>{dateLabel(slot.day, dayFormat)}</Typography>
              <Box>
                <Typography fontWeight={650}>{slot.revision?.angle ?? editorialLabel(slot.state)}</Typography>
                {slot.revision && <Typography variant="body2" color="text.secondary" sx={{overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap'}}>
                  {slot.revision.copy.split('\n')[0]}
                </Typography>}
                <Stack direction="row" alignItems="center" gap={.75} flexWrap="wrap" sx={{mt: .5}}>
                  <Chip size="small" label={editorialLabel(slot.state)} color={statusColors[slot.state as keyof typeof statusColors]}/>
                  {slot.revision && <Typography variant="caption">{slot.revision.voice} · {editorialLabel(slot.revision.format)}</Typography>}
                  {slot.card_status && <Typography variant="caption">Card · {labels[slot.card_status]}</Typography>}
                  {slot.approved && <Typography variant="caption">Approved</Typography>}
                  {slot.scheduling === 'scheduled' && <Typography variant="caption">Scheduled</Typography>}
                  {slot.scheduling === 'update_needed' && <Chip size="small" color="warning" label="Update needed in LinkedIn"/>}
                </Stack>
                {slot.state === 'blocked' && <Typography variant="caption" color="text.secondary">{slot.reason}</Typography>}
              </Box>
            </Box>
          </Button>
        </Box>)}
      </Stack>
      {selected?.id ? <SlotDetail key={selected.id} id={selected.id} week={week}/> :
        <Alert severity="info" sx={{alignSelf: 'start'}}>Open the week to add a draft, or prepare it using the selected provider.</Alert>}
    </Box>
    <WeekSettings key={week.monday + week.cutoff} week={week} hasSlots={hasSlots}
      openDay={day => {setPicked(''); setParams({week: day})}}/>
  </Stack>
}

function SlotDetail({id, week}: {id: string; week: Week}) {
  const query = useQuery(editorialQuery<Detail>('slots/' + id + '/'))
  const voices = useQuery(editorialQuery<Voice[]>('voices/'))
  const write = useEditorialWrite()
  const [mode, setMode] = useState('')
  const [text, setText] = useState('')
  const [target, setTarget] = useState('')
  const [ack, setAck] = useState(false)
  const [schedule, setSchedule] = useState<{version: number; revision: string; number: number} | null>(null)
  const [copied, setCopied] = useState(false)
  const slot = query.data
  if (!slot) return query.isError ? <Alert severity="error">{messageFor(query.error, 'Could not load the draft.')}</Alert> : <Loading/>
  const revision = slot.revision
  const destination = week.slots.find(day => day.id === target)
  const selectedVoice = voices.data?.find(item => item.id === revision?.voice_id)
  function act(action: string, data = {}) {
    write.mutate({path: 'slots/' + id + '/', data: {action, version: slot!.version, ...data}}, {onSuccess: () => {
      setMode('')
      setText('')
      setTarget('')
      setAck(false)
      setCopied(false)
    }})
  }
  return <Stack component="section" aria-label="Selected draft" gap={1.75} sx={{bgcolor: 'background.paper', p: {xs: 2, md: 3}, border: 1, borderColor: 'divider'}}>
    <Box>
      <Typography variant="overline" sx={{letterSpacing: 0}}>{dateLabel(slot.day, {weekday: 'long', day: 'numeric', month: 'long'})}</Typography>
      <Typography variant="h5" component="h3">{revision?.angle ?? 'Empty publication slot'}</Typography>
      {revision && <Typography color="text.secondary">{revision.voice} · {editorialLabel(revision.format)} · Revision {revision.number}</Typography>}
    </Box>
    {revision && <Typography component="div" sx={{whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', fontSize: '1.05rem', lineHeight: 1.65, maxWidth: '64ch'}}>{revision.copy}</Typography>}
    <StyleDetail style={revision?.style} instructions={revision?.instructions}/>
    {revision && mode !== 'edit' && <QuoteCardPanel key={revision.id} slot={slot}/>}
    {slot.scheduling === 'update_needed' && <Alert severity="warning">Update needed in LinkedIn. The previous confirmation is saved below.</Alert>}
    <Typography role="status" color="text.secondary">
      {editorialLabel(slot.state)}{slot.approved ? ' · Approved' : ''}{slot.scheduling === 'scheduled' ? ' · Scheduled in LinkedIn' : ''}
      {slot.reason && ' · ' + slot.reason}
    </Typography>
    <Stack direction="row" gap={1} flexWrap="wrap">
      <Button variant={mode === 'edit' ? 'contained' : 'outlined'} onClick={() => setMode(mode === 'edit' ? '' : 'edit')}>
        {revision ? 'Edit' : 'Add draft'}
      </Button>
      <Button variant="outlined" disabled={!revision || slot.state === 'ready' || write.isPending} onClick={() => act('review')}>Run editorial review</Button>
      <Button variant="outlined" disabled={!revision || write.isPending} onClick={() => setMode('request_changes')}>Request changes</Button>
      <Button disabled={slot.state !== 'ready' || slot.approved || write.isPending} onClick={() => act('approve')}>Approve</Button>
      <Button variant="outlined" onClick={() => {setMode('move'); setTarget('')}}>Move or replace</Button>
      <Button variant="outlined" disabled={!slot.can_copy || !revision} onClick={() => {
        void navigator.clipboard.writeText(revision!.copy).then(() => setCopied(true), () => setMode('copy'))
      }}>Copy approved text</Button>
      <Button variant="outlined" disabled={!slot.can_copy || slot.scheduling === 'scheduled'} onClick={() => {
        if (!revision) return
        setAck(false)
        setSchedule({version: slot.version, revision: revision.id, number: revision.number})
        setMode('schedule')
      }}>Mark as scheduled</Button>
      <Button variant="text" disabled={!revision} onClick={() => setMode('feedback')}>Give feedback</Button>
    </Stack>
    {copied && <Alert severity="success">Approved text copied.</Alert>}
    {mode === 'copy' && revision && <TextField label="Approved text to copy" value={revision.copy} multiline minRows={3} slotProps={{input: {readOnly: true}}}/>}
    {mode === 'edit' && <DraftEditor slot={slot} close={() => setMode('')}/>}
    {(mode === 'request_changes' || mode === 'feedback' || mode === 'voice') && <Stack gap={1}>
      <TextField label={mode === 'request_changes' ? 'What should change?' : mode === 'voice' ? 'Confirmed voice instruction' : 'Feedback on this revision'}
        multiline value={text} onChange={event => setText(event.target.value)}/>
      <Stack direction="row" gap={1}>
        <Button disabled={!text.trim() || write.isPending} onClick={() => {
          if (mode === 'voice' && selectedVoice) {
            write.mutate({path: 'voices/' + selectedVoice.id + '/preferences/', data: {
              expected: selectedVoice.version, text: text.trim(),
            }}, {onSuccess: () => {setText(''); setMode('')}})
          } else {
            act(mode, {text: text.trim()})
          }
        }}>Save feedback</Button>
        {mode === 'feedback' && selectedVoice && <Button variant="text" onClick={() => setMode('voice')}>Apply to {selectedVoice.label}’s voice</Button>}
      </Stack>
    </Stack>}
    {mode === 'move' && <Stack gap={1}>
      <Stack direction={{xs: 'column', sm: 'row'}} gap={1}>
        <TextField select label="Swap with date" value={target} onChange={event => setTarget(event.target.value)} sx={{minWidth: 165}}>
          <MenuItem value="">Choose a day</MenuItem>
          {week.slots.filter(item => item.id && item.id !== id).map(item => <MenuItem key={item.day} value={item.id!}>{dateLabel(item.day, dayFormat)}</MenuItem>)}
        </TextField>
        <Button disabled={!destination?.id || write.isPending} onClick={() => act('swap', {other_id: destination?.id, other_version: destination?.version})}>Swap days</Button>
      </Stack>
      {slot.backups.length ? slot.backups.map(backup => <Box key={backup.id}>
        <Typography fontWeight={650}>{backup.angle}</Typography>
        <Typography color="text.secondary" variant="body2">{backup.copy.split('\n')[0]}</Typography>
        <Button variant="text" disabled={write.isPending} onClick={() => act('replace', {revision_id: backup.id})}>Use this backup</Button>
      </Box>) : <Typography color="text.secondary">There are no cleared backups for this date.</Typography>}
    </Stack>}
    {mode === 'schedule' && schedule && <Stack gap={1}>
      <FormControlLabel control={<Checkbox checked={ack} onChange={(_, checked) => setAck(checked)}/>}
        label={`I scheduled revision ${schedule.number} in LinkedIn for ${dateLabel(slot.day, dayFormat)}.`}/>
      {slot.version !== schedule.version && <Alert severity="warning">This slot changed. Open the scheduling confirmation again.</Alert>}
      <Box><Button disabled={!ack || slot.version !== schedule.version || write.isPending}
        onClick={() => act('schedule', {version: schedule.version, revision_id: schedule.revision})}>Confirm schedule</Button></Box>
    </Stack>}
    {write.isError && <Alert severity="error">{messageFor(write.error, 'Could not update this slot.')}</Alert>}
    <Divider/>
    <SlotEvidence slot={slot}/>
  </Stack>
}

function DraftEditor({slot, close}: {slot: Detail; close: () => void}) {
  const catalog = useQuery(editorialQuery<Material[]>('materials/'))
  const voices = useQuery(editorialQuery<Voice[]>('voices/'))
  const save = useEditorialWrite()
  const [version] = useState(slot.version)
  const [sources, setSources] = useState(slot.sources.map(item => item.id))
  const hasCard = slot.assets.some(item => item.generated)
  const [assets, setAssets] = useState(slot.assets.filter(item => !item.generated).map(item => item.id))
  return <Stack component="form" gap={1.25} onSubmit={event => {
    event.preventDefault()
    const values = Object.fromEntries(new FormData(event.currentTarget).entries())
    if (!values.voice_id) delete values.voice_id
    save.mutate({path: 'slots/' + slot.id + '/drafts/', data: {
      ...values, version, source_ids: sources, asset_ids: assets,
    }}, {onSuccess: close})
  }}>
    {!slot.revision && <TextField name="angle" label="Topic or angle" slotProps={{htmlInput: {maxLength: 220}}}/>}
    {hasCard && <Alert severity="info">Saving a new draft leaves the current card on the previous revision. Generate or apply a new card after saving.</Alert>}
    <TextField name="copy" label="Full draft" defaultValue={slot.revision?.copy} multiline minRows={6} required
      slotProps={{htmlInput: {maxLength: 3000}}}/>
    <Stack direction={{xs: 'column', sm: 'row'}} gap={1}>
      <TextField name="format" select label="Format" defaultValue={hasCard ? 'text' : slot.revision?.format ?? 'text'} sx={{minWidth: 130}}>
        {['text', 'image', 'document'].map(value => <MenuItem key={value} value={value}>{editorialLabel(value)}</MenuItem>)}
      </TextField>
      <TextField name="voice_id" select label="Voice" defaultValue="" sx={{minWidth: 145}}
        slotProps={{select: {displayEmpty: true}, inputLabel: {shrink: true}}}>
        <MenuItem value="">Keep {slot.revision?.voice ?? 'default'}</MenuItem>
        {voices.data?.map(item => <MenuItem key={item.id} value={item.id}>{item.label}</MenuItem>)}
      </TextField>
    </Stack>
    <details><summary>Choose evidence and assets</summary>
      {catalog.data?.map(item => {
        const isAsset = item.kind === 'asset'
        const selected = isAsset ? assets : sources
        const update = isAsset ? setAssets : setSources
        return <Box key={item.id}>
          <FormControlLabel label={item.title + (item.permitted ? '' : ' · Needs clearance')}
            control={<Checkbox checked={selected.includes(item.id)} onChange={(_, checked) =>
              update(current => checked ? [...current, item.id] : current.filter(value => value !== item.id))}/>}/>
        </Box>
      })}
    </details>
    <Stack direction="row" gap={1}><Button type="submit" disabled={save.isPending}>Save revision</Button>
      <Button variant="text" onClick={close}>Cancel</Button></Stack>
    {save.isError && <Alert severity="error">{messageFor(save.error, 'Could not save this revision.')}</Alert>}
  </Stack>
}

function SlotEvidence({slot}: {slot: Detail}) {
  const sourceNames = new Map(slot.sources.map(source => [source.id, source.title]))
  return <Stack gap={1}>
    <details open={Boolean(slot.assets.length)}><summary>Assets ({slot.assets.length})</summary>
      {slot.assets.map(asset => <Typography key={asset.id}>
        {asset.title} · {asset.permitted ? 'Cleared' : 'Needs permission'} · {asset.download ? <a href={asset.download}>Download</a> : 'Unavailable'}
      </Typography>)}
    </details>
    <details><summary>Editorial review and evidence</summary>
      {slot.review && <>
        <Typography>{slot.review.rationale} · Checked {cutoffLabel(slot.review.checked_at)}</Typography>
        {slot.review.claims.map(claim => <Box key={claim.start} sx={{py: 1}}>
          <Typography fontWeight={650}>{claim.text}</Typography>
          <Typography>{editorialLabel(claim.kind)} · {claim.finding}{claim.source_id && ' · ' + sourceNames.get(claim.source_id)}</Typography>
          <Typography variant="body2">{claim.rationale}</Typography>
        </Box>)}
      </>}
      {slot.sources.map(source => <Box key={source.id} sx={{py: 1}}>
        <Typography fontWeight={650}>{source.title}</Typography>
        <Typography>{source.excerpt}</Typography>
        <Typography variant="body2">{source.provenance}{source.retrieved_on && ' · Retrieved ' + source.retrieved_on}</Typography>
        {source.url && /^https?:\/\//i.test(source.url) && <a href={source.url} target="_blank" rel="noopener noreferrer">Open source</a>}
      </Box>)}
      {slot.brief && <Typography variant="body2">
        For {slot.brief.reader}. {slot.brief.takeaway} {slot.brief.gaps.join(' ')}
      </Typography>}
    </details>
    <details><summary>Revision history and scheduling confirmations</summary>
      {slot.history.map(revision => <details key={revision.id}><summary>Revision {revision.number} · {revision.angle}</summary>
        <Typography sx={{whiteSpace: 'pre-wrap'}}>{revision.copy}</Typography>
      </details>)}
      {slot.confirmations.map(item => <Typography key={item.confirmed_at}>
        Revision {item.revision.number} confirmed for {item.day} · {cutoffLabel(item.confirmed_at)}
      </Typography>)}
      {slot.feedback.map(item => <Typography key={item.created_at}>
        {editorialLabel(item.kind)}{item.text && ' · ' + item.text}
      </Typography>)}
    </details>
  </Stack>
}

function WeekSettings({week, hasSlots, openDay}: {week: Week; hasSlots: boolean; openDay: (day: string) => void}) {
  const [cutoff, setCutoff] = useState(week.cutoff_setting ?? '09:00')
  const [direction, setDirection] = useState('')
  const [recover, setRecover] = useState('')
  const save = useEditorialWrite()
  return <details>
    <summary>Cutoff and future topics</summary>
    <Stack gap={1.5} sx={{maxWidth: 650, mt: 1.5}}>
      <Stack direction="row" gap={1} alignItems="center" flexWrap="wrap">
        <TextField type="time" label="Saturday cutoff in Amsterdam" value={cutoff}
          onChange={event => setCutoff(event.target.value)} slotProps={{inputLabel: {shrink: true}}}/>
        <Button variant="outlined" disabled={save.isPending || !cutoff} onClick={() => save.mutate({
          path: 'cutoff/', data: {cutoff},
        })}>Save cutoff</Button>
      </Stack>
      {hasSlots && <Stack direction="row" gap={1}>
        <TextField label="Direction for future weeks" fullWidth value={direction} onChange={event => setDirection(event.target.value)}/>
        <Button variant="outlined" disabled={save.isPending || !direction.trim()} onClick={() => save.mutate({
          path: 'week/' + week.monday + '/direction/', data: {text: direction.trim()},
        }, {onSuccess: () => setDirection('')})}>Save direction</Button>
      </Stack>}
      <Stack direction="row" gap={1} alignItems="center">
        <TextField type="date" label="Find a week by its Monday" value={recover}
          onChange={event => setRecover(event.target.value)} slotProps={{inputLabel: {shrink: true}}}/>
        <Button variant="outlined" disabled={!recover || new Date(recover + 'T12:00:00Z').getUTCDay() !== 1}
          onClick={() => openDay(recover)}>View week</Button>
      </Stack>
      {save.isError && <Alert severity="error">{messageFor(save.error, 'Could not save your settings.')}</Alert>}
      {save.isSuccess && <Alert severity="success">Saved.</Alert>}
    </Stack>
  </details>
}
