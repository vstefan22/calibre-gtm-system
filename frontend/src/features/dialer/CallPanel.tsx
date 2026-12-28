import { Alert, Button, Checkbox, Chip, Divider, Drawer, FormControlLabel, Stack, TextField } from '@mui/material'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link } from 'react-router-dom'
import type { Call, Device } from '@twilio/voice-sdk'
import { workspaceKey } from '../../app/queryClient'
import { messageFor } from '../../shared/http'
import { dateText, Loading } from '../../shared/ui'
import { attemptQuery, callAction, nextProspectQuery, requestToken, reserveDial, workDialQuery } from './queries'
import type { Attempt, Context, Segment } from './queries'
import './dialer.css'

const labels: Record<string, string> = {
  reserved: 'Preparing', dialing: 'Calling', ringing: 'Ringing', connected: 'Connected', completed: 'Call ended',
  'no-answer': 'No answer', busy: 'Busy', failed: 'Failed', canceled: 'Canceled', ended: 'Ended',
  uncertain: 'Needs reconciliation', setup_failed: 'Setup ended', not_applicable: 'Not applicable',
  externally_completed: 'Completed in Apollo', blocked: 'Held', audio_ready: 'Audio ready',
  not_recorded: 'Not recorded', in_progress: 'In progress',
}

const dispositions: Record<string, string> = {
  no_answer: 'No answer', crm_voicemail: 'Voicemail', crm_gatekeeper: 'Gatekeeper', connected: 'Connected',
  wrong_person: 'Wrong person', crm_wrong_number: 'Wrong number', crm_callback: 'Agreed callback',
  crm_meeting: 'Meeting booked', crm_email_interest: 'Slight interest / send email', crm_negative: 'Negative',
  crm_dnc: 'Do not call', crm_other: 'Other', follow_up: 'Follow-up agreed',
}

function label(value: string) {
  return labels[value] ?? value.replaceAll('_', ' ').replace(/^./, char => char.toUpperCase())
}

function zonedTime(stamp: string, zone: string) {
  return dateText(stamp, { dateStyle: 'medium', timeStyle: 'short' }, zone)
}

export function CallPanel({ work, attemptId, operatorZone, close, onAdvance }: {
  work: string; attemptId: string; operatorZone: string; close: () => void; onAdvance: (attempt: string) => void
}) {
  const client = useQueryClient()
  const details = useQuery(workDialQuery(work))
  const [picked, setPicked] = useState('')
  const id = picked || attemptId || details.data?.attempt?.id || ''
  const attemptRead = useQuery(attemptQuery(id))
  const attempt = attemptRead.data ?? details.data?.attempt ?? null
  const context = attempt?.context ?? details.data?.context
  const mode = attempt?.mode ?? details.data?.mode
  const active = Boolean(attempt?.line_open)
  const next = useQuery(nextProspectQuery(id, Boolean(attempt?.receipt.value) && !active))
  const prospect = next.data?.prospect
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [voiceState, setVoiceState] = useState('')
  const [muted, setMuted] = useState(false)
  const [override, setOverride] = useState('')
  const [evidenceRef, setEvidenceRef] = useState('')
  const [elapsed, setElapsed] = useState(0)
  const [connectedAt, setConnectedAt] = useState(0)
  const device = useRef<Device | null>(null)
  const call = useRef<Call | null>(null)
  const request = useRef<{work: string; key: string} | null>(null)
  const activeDial = useRef('')
  const submitting = useRef(false)
  const panelOpen = useRef(true)

  useEffect(() => {
    panelOpen.current = true
    return () => {
      panelOpen.current = false
      device.current?.destroy()
    }
  }, [])

  useEffect(() => {
    if (!active || !connectedAt) return
    const timer = window.setInterval(() => setElapsed(Math.floor((Date.now() - connectedAt) / 1000)), 1000)
    return () => window.clearInterval(timer)
  }, [active, connectedAt])

  function publish(value: Attempt) {
    client.setQueryData(attemptQuery(value.id).queryKey, value)
    if (panelOpen.current) setPicked(value.id)
  }

  async function changes(action: string, data: Record<string, unknown> = {}) {
    if (!id || submitting.current) return
    submitting.current = true
    setBusy(true)
    setError('')
    try {
      if (action === 'hangup') call.current?.disconnect()
      const result = await callAction(id, action, data)
      publish(result)
      await client.invalidateQueries({queryKey: workspaceKey, refetchType: 'active'})
    } catch (reason) {
      setError(messageFor(reason, 'Could not confirm the action. Refresh the call before trying again.'))
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  async function dial(target = work, openerOverride = override) {
    if (!target || submitting.current) return
    submitting.current = true
    setBusy(true)
    setError('')
    setVoiceState('')
    try {
      if (mode !== 'simulation') {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error('Microphone access requires a secure browser context.')
        try {
          const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
          stream.getTracks().forEach(track => track.stop())
        } catch {
          throw new Error('Allow microphone access in this browser before dialing.')
        }
      }
      if (request.current?.work !== target) request.current = {work: target, key: crypto.randomUUID()}
      const reservation = await reserveDial(target, request.current.key, openerOverride)
      if (!panelOpen.current) return
      const callId = reservation.attempt.id
      activeDial.current = callId
      setConnectedAt(0)
      setElapsed(0)
      setMuted(false)
      setOverride('')
      publish(reservation.attempt)
      if (target !== work) onAdvance(callId)
      if (!reservation.grant) return
      if (reservation.attempt.mode === 'simulation') {
        publish(await callAction(callId, 'simulate'))
        setConnectedAt(Date.now())
        return
      }
      const [{Device: VoiceDevice}, {token}] = await Promise.all([import('@twilio/voice-sdk'), requestToken(callId)])
      if (!panelOpen.current) return
      device.current?.destroy()
      const line = new VoiceDevice(token)
      device.current = line
      const recover = () => {
        if (panelOpen.current && activeDial.current === callId) {
          void callAction(callId, 'reconcile').then(value => {
            if (panelOpen.current && activeDial.current === callId) publish(value)
          }).catch(() => {
            if (panelOpen.current) setError('Call status is uncertain. Reconcile before dialing again.')
          })
        }
      }
      line.on('error', () => { setVoiceState('Voice interrupted'); recover() })
      line.on('tokenWillExpire', () => {
        void requestToken(callId).then(fresh => line.updateToken(fresh.token)).catch(() => {
          if (panelOpen.current) setError('Voice token refresh failed. Reconcile the current call.')
        })
      })
      const connection = await line.connect({params: {DialGrant: reservation.grant}})
      call.current = connection
      connection.on('ringing', () => setVoiceState('Ringing'))
      connection.on('accept', () => { setVoiceState('Audio connected'); setConnectedAt(Date.now()) })
      connection.on('reconnecting', () => setVoiceState('Reconnecting audio'))
      connection.on('reconnected', () => setVoiceState('Audio reconnected'))
      connection.on('warning', () => setVoiceState('Voice quality warning'))
      connection.on('warning-cleared', () => setVoiceState(''))
      connection.on('error', () => { setVoiceState('Voice interrupted'); recover() })
      connection.on('disconnect', () => { setVoiceState('Audio disconnected'); recover() })
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Dial setup could not be confirmed.')
    } finally {
      submitting.current = false
      setBusy(false)
      if (panelOpen.current) void client.invalidateQueries({queryKey: workspaceKey, refetchType: 'active'})
    }
  }

  const loadedError = details.error || attemptRead.error
  return <Drawer anchor="right" open onClose={active || busy ? undefined : close} slotProps={{
    paper: {className: 'call-panel', 'aria-labelledby': 'call-panel-heading', role: 'dialog', 'aria-modal': true},
  }}>
    <div className="call-panel-inner">
      <header className="call-panel-header">
        <div><h2 id="call-panel-heading">{context?.buyer ?? 'Call desk'}</h2>
          {context && <p>{context.company} / {context.role}</p>}</div>
        <Button variant="text" onClick={close} disabled={active || busy}>Close</Button>
      </header>
      {mode === 'simulation' && <Alert severity="info">Synthetic call preview. Audio and provider activity are simulated.</Alert>}
      {(error || loadedError) && <Alert severity="error">{error || messageFor(loadedError, 'Could not load this call.')}</Alert>}
      {!context && !loadedError && <Loading/>}
      {context && <>
        <div className="call-strip">
          <div><span>Destination</span><strong>{attempt?.destination || details.data?.destination || 'Unavailable'}</strong></div>
          <div><span>Caller ID</span><strong>{attempt?.caller_id || details.data?.caller_id}</strong></div>
          <div><span>Transport</span><strong>{attempt ? label(attempt.state) : 'Ready to dial'}</strong></div>
          {active && connectedAt > 0 && <strong className="call-timer">{Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, '0')}</strong>}
        </div>
        {voiceState && active && <p role="status">{voiceState}</p>}
        {(attempt ? attempt.issue : details.data?.issue) &&
          <Alert severity="warning">{attempt ? attempt.issue : details.data?.issue}</Alert>}
        {active && attempt && <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          <Button color="error" disabled={busy} onClick={() => void changes('hangup')}>{attempt.state === 'reserved' ? 'Cancel setup' : 'Hang up'}</Button>
          <Button variant="outlined" disabled={busy} onClick={() => void changes('reconcile')}>Reconcile call</Button>
          {mode === 'simulation' && attempt.state !== 'reserved' &&
            <Button disabled={busy} variant="outlined" onClick={() => void changes('hangup', {status: 'no-answer'})}>Simulate no answer</Button>}
          {mode !== 'simulation' && call.current && <Button variant="outlined" onClick={() => {
            call.current?.mute(!muted)
            setMuted(!muted)
          }}>{muted ? 'Unmute' : 'Mute'}</Button>}
        </Stack>}
        {active && attempt?.issue.includes('no visible destination leg') && <Stack direction="row" spacing={1}>
          <TextField label="Provider investigation reference" value={evidenceRef}
            onChange={event => setEvidenceRef(event.target.value)}/>
          <Button variant="outlined" disabled={busy || evidenceRef.length < 8}
            onClick={() => void changes('reviewed-empty', {evidence: evidenceRef})}>Clear reviewed setup</Button>
        </Stack>}
        {active && attempt?.state === 'connected' && <RecordingControls attempt={attempt} busy={busy} change={changes}/>}
        {!attempt && work && !details.data?.issue && <Stack direction="row" spacing={1}>
          <Button disabled={busy} onClick={() => void dial()}>{busy ? 'Preparing…' : 'Dial'}</Button>
          {context.experiment_id && <TextField label="Reason to use the offer opener" value={override}
            onChange={event => setOverride(event.target.value)} inputProps={{maxLength: 200}}/>}
        </Stack>}
        {attempt?.wrap_up && !active && <WrapUp key={attempt.id} attempt={attempt} operatorZone={operatorZone}
          busy={busy} submit={data => void changes('outcome', data)}/>}
        {attempt?.receipt.value && <div className="call-outcome">
          <strong>{dispositions[attempt.receipt.value] || label(attempt.receipt.value)} saved</strong>
          {attempt.follow_up_at && <p>{attempt.receipt.callback_zone ? 'Agreed callback' : 'Follow-up'} {zonedTime(
            attempt.follow_up_at, attempt.receipt.callback_zone || operatorZone,
          )}{attempt.receipt.callback_zone ? ` (${attempt.receipt.callback_zone})` : ''}</p>}
          {attempt.receipt.callback_zone && attempt.follow_up_at && attempt.receipt.callback_zone !== operatorZone &&
            <p>Your time {zonedTime(attempt.follow_up_at, operatorZone)} ({operatorZone})</p>}
          <Chip label={`Apollo · ${label(attempt.sync)}`} size="small"/>
          <div className="next-prospect">
            <h3>Next prospect</h3>
            {prospect ? <Stack direction="row" justifyContent="space-between" alignItems="center" gap={2}>
              <div><strong>{prospect.buyer}</strong><p>{prospect.company}{prospect.role && ` · ${prospect.role}`}</p></div>
              <Button disabled={busy} onClick={() => void dial(prospect.work, '')}
                aria-label={`Dial ${prospect.buyer}`}>Dial</Button>
            </Stack> : next.error ? <Button variant="outlined" onClick={() => void next.refetch()}>Retry next prospect</Button> :
              <p>{next.isPending ? 'Finding the next eligible call…' : 'No eligible calls are ready.'}</p>}
          </div>
        </div>}
        <CallContext context={context}/>
        {mode === 'simulation' && context.campaign_id && !active && !busy && <Button variant="text" component={Link}
          to={`/crm/offers/?opener=${context.campaign_id}`}>Edit offer opener</Button>}
        {attempt && !active && <MediaReview attempt={attempt} busy={busy} change={changes}/>}
      </>}
    </div>
  </Drawer>
}

function RecordingControls({ attempt, busy, change }: {
  attempt: Attempt; busy: boolean; change: (action: string, data?: Record<string, unknown>) => Promise<void>
}) {
  const record = attempt.recording
  const permitted = Boolean(attempt.context.recording_policy && attempt.context.disclosure)
  return <section className="call-section">
    <h3>Recording</h3>
    {!permitted && attempt.mode !== 'simulation' && <p>Recording is off under the current policy.</p>}
    {attempt.mode !== 'simulation' && permitted && !record && <>
      <p>{attempt.context.disclosure}</p>
      <Stack direction="row" spacing={1}>
        <Button variant="outlined" disabled={busy} onClick={() => void change('record', {consent: true})}>Consent confirmed · Start recording</Button>
        <Button variant="text" disabled={busy} onClick={() => void change('record', {consent: false})}>Declined</Button>
      </Stack>
    </>}
    {record && <p role="status">{label(record.status)} {record.error}</p>}
    {record && ['requested', 'capturing'].includes(record.status) &&
      <Button color="error" variant="outlined" disabled={busy} onClick={() => void change('stop-recording')}>Stop recording</Button>}
  </section>
}

function CallContext({ context }: {context: Context}) {
  return <>
    <section className="call-section call-script">
      <h3>Opener {context.arm && <Chip label={`Arm ${context.arm}`} size="small"/>}</h3>
      <blockquote>{context.opener}</blockquote>
      {context.override && <p>Override {context.override}</p>}
      <Divider/>
      <h3>{context.campaign} <small>{context.script_version}</small></h3>
      <p className="call-script-text">{context.script}</p>
    </section>
    <section className="call-section">
      <h3>Company brief</h3>
      <p>{context.evidence || 'Company evidence unavailable.'}</p>
      <small>Evidence observed {zonedTime(context.evidence_at, context.buyer_zone || 'UTC')}</small>
      {context.prepared_at && context.buyer_zone && <small>Buyer time at preparation {zonedTime(
        context.prepared_at, context.buyer_zone,
      )} ({context.buyer_zone})</small>}
      <h3>Recent activity</h3>
      {context.activity.length ? <ul className="call-activity">{context.activity.map((item, index) =>
        <li key={item.kind + item.at + index}><span>{label(item.kind)}</span> <time>{zonedTime(item.at, context.buyer_zone || 'UTC')}</time></li>,
      )}</ul> : <p>No activity recorded.</p>}
    </section>
  </>
}

function WrapUp({ attempt, operatorZone, busy, submit }: {
  attempt: Attempt; operatorZone: string; busy: boolean; submit: (data: Record<string, unknown>) => void
}) {
  const [value, setValue] = useState('')
  const [target, setTarget] = useState(false)
  const [heard, setHeard] = useState(false)
  const [continued, setContinued] = useState(false)
  const key = useRef('')
  const canBeTarget = !['no_answer', 'crm_voicemail', 'crm_gatekeeper', 'crm_wrong_number'].includes(value)

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    key.current ||= crypto.randomUUID()
    const form = Object.fromEntries(new FormData(event.currentTarget))
    submit({...form, key: key.current, value, operator_zone: operatorZone, target: canBeTarget && target ? true : null,
      heard: canBeTarget && target && heard ? true : null, continued: canBeTarget && target && heard && continued ? true : null})
  }

  return <Stack component="form" className="call-section" gap={1.5} onSubmit={save}>
    <h3>Wrap up</h3>
    <TextField select required label="Disposition" value={value} onChange={event => setValue(event.target.value)}
      slotProps={{select: {native: true}, inputLabel: {shrink: true}}}>
      <option value="">Choose disposition</option>
      {Object.entries(dispositions).map(([code, description]) => <option value={code} key={code}>{description}</option>)}
    </TextField>
    {value === 'crm_callback' && <Stack gap={1.5}>
      <TextField type="datetime-local" name="callback_local" required label="Agreed local date and time"
        slotProps={{inputLabel: {shrink: true}}}/>
      <TextField name="callback_zone" required label="Agreed time zone" defaultValue={attempt.context.buyer_zone || operatorZone}
        helperText="Use a time zone such as America/New_York."/>
      <TextField select name="callback_occurrence" label="If the clocks repeat" defaultValue=""
        slotProps={{select: {native: true}, inputLabel: {shrink: true}}}>
        <option value="">No repeated time</option><option value="first">First occurrence</option><option value="second">Second occurrence</option>
      </TextField>
    </Stack>}
    {value === 'crm_meeting' && <TextField type="date" name="meeting_date" required label="Meeting date"
      slotProps={{inputLabel: {shrink: true}}}/>}
    <TextField name="notes" label="Outcome notes" multiline maxRows={4}/>
    {canBeTarget && <FormControlLabel control={<Checkbox checked={target} onChange={event => setTarget(event.target.checked)}/>}
      label="Reached the target contact"/>}
    {canBeTarget && target && <FormControlLabel control={<Checkbox checked={heard} onChange={event => setHeard(event.target.checked)}/>}
      label="Target heard the opener"/>}
    {canBeTarget && target && heard && <FormControlLabel control={<Checkbox checked={continued}
      onChange={event => setContinued(event.target.checked)}/>} label="Target answered a substantive question"/>}
    {canBeTarget && target && <details><summary>Commercial details</summary>
      <Stack gap={1.5} mt={1}>
        <TextField select name="ask" label="Meeting request" defaultValue="unknown" slotProps={{select:{native:true},inputLabel:{shrink:true}}}>
          {['unknown','not asked','accepted','declined','postponed'].map(x=><option key={x}>{x}</option>)}
        </TextField>
        <TextField name="objection" label="Buyer-confirmed objection"/>
        <TextField select name="line_type" label="Telephone route" defaultValue="unknown" slotProps={{select:{native:true},inputLabel:{shrink:true}}}>
          {['unknown','direct','switchboard'].map(x=><option key={x}>{x}</option>)}
        </TextField>
      </Stack>
    </details>}
    {['consented', 'automatic_preview'].includes(attempt.recording?.decision ?? '') && <TextField select name="opener_capture" label="Opener in the recording"
      defaultValue="unknown" slotProps={{select: {native: true}, inputLabel: {shrink: true}}}>
      <option value="unknown">Unknown</option><option value="captured">Captured</option><option value="absent">Not captured</option>
    </TextField>}
    <Button type="submit" disabled={busy || !value}>Save outcome</Button>
  </Stack>
}

function MediaReview({ attempt, busy, change }: {
  attempt: Attempt; busy: boolean; change: (action: string) => Promise<void>
}) {
  const record = attempt.recording
  const audio = useRef<HTMLAudioElement>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  function seek(segment: Segment) {
    if (audio.current) audio.current.currentTime = segment.start_ms / 1000
  }
  return <section className="call-section">
    <h3>Recording and review</h3>
    {!record ? <p>No recording was requested.</p> : <>
      <p>{label(record.status)}{record.stage && record.status !== 'deleted' ? ` · ${label(record.stage)}` : ''}</p>
      {record.error && <Alert severity="warning">{record.error}</Alert>}
      {record.started_at && <p>Capture began {zonedTime(record.started_at, attempt.context.buyer_zone || 'UTC')}. Audio before capture is unavailable.</p>}
      {attempt.receipt.opener_capture && <p>Opener coverage {label(attempt.receipt.opener_capture)}</p>}
      {record.audio && <audio ref={audio} controls preload="metadata" src={record.audio}/>}
      {record.segments.length > 0 && <ol className="call-transcript">{record.segments.map(segment =>
        <li key={segment.id}><Button variant="text" onClick={() => seek(segment)}>
          {(segment.start_ms / 1000).toFixed(1)}s</Button> <span>{segment.speaker && `${segment.speaker} · `}{segment.text}</span></li>,
      )}</ol>}
      {record.coaching.improvement && <div className="call-coaching"><h3>Coaching suggestion</h3>
        <p>{record.coaching.improvement}</p>
        <blockquote>{record.coaching.quote}</blockquote>
        {record.coaching.objection && <p>{record.coaching.objection}</p>}
        {record.segments.find(segment => segment.id === record.coaching.segment_id) && <Button variant="text"
          onClick={() => {
            const segment = record.segments.find(item => item.id === record.coaching.segment_id)
            if (segment) seek(segment)
          }}>Seek to cited audio</Button>}
      </div>}
      {record.status !== 'deleted' && <Stack direction="row" spacing={1} alignItems="center">
        {(record.error || record.status === 'unavailable') && <Button variant="outlined" disabled={busy}
          onClick={() => void change('retry-media')}>Retry media</Button>}
        {record.status !== 'deleting' && <Button variant="text" color="error" disabled={busy} onClick={() => {
          if (confirmDelete) void change('delete-media')
          setConfirmDelete(!confirmDelete)
        }}>{confirmDelete ? 'Confirm deletion' : 'Delete recording'}</Button>}
        {confirmDelete && <Button variant="text" onClick={() => setConfirmDelete(false)}>Cancel</Button>}
      </Stack>}
    </>}
  </section>
}
