import { Button, TextField } from '@mui/material'
import type { FormEvent } from 'react'
import type { Work, WorkAction } from './types'

export function OutcomeForm({ work, pending, submit }: { work: Work; pending: boolean; submit: (action: WorkAction) => void }) {
  function record(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    submit({
      kind: 'outcome', key: work.outcome_key, outcome: String(form.get('outcome') ?? ''),
      requested_at: form.get('requested_at')?.toString() || null, notes: String(form.get('notes') ?? ''),
    })
  }

  return <form onSubmit={record}>
    <TextField id={'outcome-' + work.id} name="outcome" select required defaultValue="" label="Outcome"
      slotProps={{ select: { native: true }, inputLabel: { shrink: true } }}>
      <option value="">Choose outcome</option>
      {work.outcomes.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
    </TextField>
    <details><summary>Meeting, callback or follow-up date</summary>
      <TextField id={'follow-up-' + work.id} label="Amsterdam time" type="datetime-local" name="requested_at"
        slotProps={{ inputLabel: { shrink: true } }}/>
    </details>
    <TextField name="notes" label="Outcome notes"/>
    <Button type="submit" disabled={pending}>{pending ? 'Saving…' : 'Save outcome'}</Button>
  </form>
}
