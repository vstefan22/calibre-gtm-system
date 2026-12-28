import {useQuery} from '@tanstack/react-query'
import {Button, Stack, TextField} from '@mui/material'
import {useState} from 'react'
import {crmQuery,useCrmWrite} from './api'
import {QueryStatus,WriteMessage,title} from './ui'

type Case={id:string;kind:string;reference:string;offer:string;evidence:string;data:{name:string;rule:string;original:string;population:number}}

export function Audits(){
  const path='intelligence/audits/'
  const pending=useQuery(crmQuery<Case[]>(path))
  const write=useCrmWrite<{selected?:number}>()
  const [note,setNote]=useState('')
  const [position,setPosition]=useState(0)
  const size=pending.data?.length??0
  const row=pending.data?.[position%Math.max(1,size)]
  const assess=(result:string)=>write.mutate({path,data:{id:row?.id,result,evidence:note}},{onSuccess:()=>setNote('')})
  return <details className="ri-item">
    <summary>Random screening audit · {pending.data?.length??'—'} pending</summary>
    {!pending.data?<QueryStatus error={pending.error} retry={()=>void pending.refetch()}/>:row?
      <Stack gap={1.5}>
        <p>{row.data.name} · {title(row.offer)} · {title(row.kind)} · {new Date(row.data.original).toLocaleDateString()}</p>
        <p>Review the original evidence under {row.data.rule}. Source {row.reference} · {row.evidence}</p>
        <TextField multiline label="Independent evidence" value={note} onChange={e=>setNote(e.target.value)}/>
        <Stack direction="row" gap={1}>
          <Button disabled={!note.trim()||write.isPending} onClick={()=>assess('pass')}>Eligible</Button>
          <Button disabled={!note.trim()||write.isPending} onClick={()=>assess('fail')}>Ineligible</Button>
          {size>1&&<Button variant="text" disabled={write.isPending||!!note} onClick={()=>setPosition((position+1)%size)}>Review next</Button>}
        </Stack>
      </Stack>:
      <Button disabled={write.isPending} onClick={()=>write.mutate({path,data:{action:'sample'}})}>Sample up to 30 approvals and 50 rejections</Button>}
    <WriteMessage error={write.error} ok={write.data?.selected===0?'No unsampled decisions available.':undefined}/>
  </details>
}
