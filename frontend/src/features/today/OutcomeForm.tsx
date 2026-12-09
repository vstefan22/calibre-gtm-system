import { Button, TextField } from '@mui/material'
import { useState } from 'react'
import type { FormEvent } from 'react'
import type { Work, WorkAction } from './types'

export function OutcomeForm({ work, operatorZone, pending, submit }: {
  work: Work; operatorZone: string; pending: boolean; submit: (action: WorkAction) => void
}) {
  const [outcome, setOutcome] = useState('')
  const meeting = outcome === 'crm_meeting'
  const manualFollowUp = work.channel === 'linkedin' && outcome === 'follow_up'

  function record(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const time = form.get('requested_at')?.toString()
    submit({ kind: 'outcome', key: work.outcome_key, outcome, operator_zone: operatorZone,
      requested_at: time && manualFollowUp ? new Date(time).toISOString() : time ? time + 'T12:00:00' : null,
      notes: String(form.get('notes') ?? '') })
  }

  return <form onSubmit={record}>
    <TextField id={'outcome-' + work.id} name="outcome" select required value={outcome} label="Outcome"
      onChange={event => setOutcome(event.target.value)}
      slotProps={{ select: { native: true }, inputLabel: { shrink: true } }}>
      <option value="">Choose outcome</option>
      {work.outcomes.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
    </TextField>
    {(meeting || manualFollowUp) && <TextField id={'follow-up-' + work.id} required name="requested_at"
      label={meeting ? 'Meeting date' : 'Follow-up date and time'} type={meeting ? 'date' : 'datetime-local'}
      slotProps={{ inputLabel: { shrink: true } }}/>}
    <TextField name="notes" label="Outcome notes"/>
    <Button type="submit" disabled={pending || !outcome}>{pending ? 'Saving…' : 'Save outcome'}</Button>
  </form>
}
