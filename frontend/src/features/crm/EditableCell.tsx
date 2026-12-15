import { Alert, Button, TableCell, TextField } from '@mui/material'
import { useState } from 'react'
import { messageFor } from '../../shared/http'
import { useCrmWrite } from './api'
import { display } from './ui'

type Props = {
  id: string
  field: string
  label: string
  value: string | null
  options?: string[]
}

export function EditableCell(props: Props) {
  const [editing, setEditing] = useState(false)
  return <TableCell>
    {editing ? <CellEditor {...props} close={() => setEditing(false)}/> :
      <Button variant="text" size="small" fullWidth sx={{minWidth: 0, textAlign: 'left', justifyContent: 'flex-start'}}
        onClick={() => setEditing(true)} aria-label={`Edit ${props.label}: ${display(props.value)}`}>
        {display(props.value)}
      </Button>}
  </TableCell>
}

function CellEditor({id, field, label, value, options, close}: Props & {close: () => void}) {
  const [draft, setDraft] = useState(value ?? '')
  const write = useCrmWrite()
  const date = field === 'next_action_date'
  function save(valueToSave = draft) {
    if (write.isPending) return
    const changed = valueToSave.trim()
    if (changed === (value ?? '')) {
      close()
      return
    }
    const key = crypto.randomUUID()
    if (field === 'status') {
      write.mutate({path: `prospects/${id}/action/`, data: {key, action: 'status', value: changed}}, {onSuccess: close})
    } else {
      write.mutate({path: `prospects/${id}/`, data: {
        key, changes: {[field]: changed || (date || ['campaign','test'].includes(field) ? null : '')},
      }}, {onSuccess: close})
    }
  }
  return <>
    <TextField autoFocus size="small" value={draft} type={date ? 'date' : 'text'} select={Boolean(options)}
      error={Boolean(write.error)} sx={{minWidth: options || date ? 145 : 110}}
      slotProps={{select: {native: true, inputProps: {'aria-label': label}}, htmlInput: {'aria-label': label}}}
      onBlur={() => {if (!options) save()}} onChange={event => {
        write.reset()
        setDraft(event.target.value)
        if (options) save(event.target.value)
      }}
      onKeyDown={event => {
        if (event.key === 'Escape' && !write.isPending) {
          event.preventDefault()
          close()
        }
        if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
          event.preventDefault()
          save()
        }
      }}>
      {options && <>
        <option value="" disabled={['status', 'buyer_role'].includes(field)}>—</option>
        {draft && !options.includes(draft) && <option value={draft}>{draft}</option>}
        {options.map(option => <option key={option} value={option}>{option}</option>)}
      </>}
    </TextField>
    {write.error && <Alert severity="error">{messageFor(write.error, 'Could not save this cell.')}</Alert>}
  </>
}
