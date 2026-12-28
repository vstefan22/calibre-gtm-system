import { Alert, Button, Stack, TextField } from '@mui/material'
import { useState } from 'react'
import { useCrmWrite } from './api'
import { WriteMessage, title } from './ui'

type Scenario={cycle:number;p:number;win:number}
const fields={pace:'Planned new companies per working day',annual:'Annual implementation target ($)',implementation_win:'Implementation win probability (%)',
  target_due:'Implementation bookings due ($)',client_goal:'Implementation clients due',loaded_rate:'Selling cost per hour ($)',allowance:'Allowable acquisition cost ($)',profit_plan:'Planned contribution ($)',start_hour:'Staffed start hour (Amsterdam)',end_hour:'Staffed end hour (Amsterdam)'}

export function Planning({config}:{config:Record<string,unknown>}){
  const write=useCrmWrite()
  const [error,setError]=useState('')
  const scenarios=(config.scenarios??{}) as Record<string,Scenario>
  return <Stack gap={2} component="form" onSubmit={e=>{
    e.preventDefault()
    setError('')
    const form=new FormData(e.currentTarget)
    const data:Record<string,unknown>={}
    for(const k of Object.keys(fields))if(form.get(k))data[k]=Number(form.get(k))/(k==='implementation_win'?100:1)
    const next:Record<string,Scenario>={}
    for(const key of ['conservative','base','optimistic']){
      const values=['cycle','p','win'].map(k=>form.get(key+k))
      if(values.every(Boolean)) next[key]={...scenarios[key],cycle:Number(values[0]),p:Number(values[1])/100,win:Number(values[2])/100}
      else if(values.some(Boolean)){setError('Complete all three assumptions for '+key+' or leave them empty.');return}
    }
    data.scenarios=next
    write.mutate({path:'goals/',data:{apply:true,rows:[{kind:'settings',external:crypto.randomUUID(),evidence:String(form.get('reason')),data}]}})
  }}>
    <p>Use your own estimates for any paying customer. Leave an entire scenario blank to disable it. Probabilities assume independent buying units and enough time to sign.</p>
    {(['conservative','base','optimistic'] as const).map(k=><fieldset key={k}>
      <legend>{title(k)}</legend>
      <Stack gap={1.5} mt={1}>
        {(['cycle','p','win'] as const).map((field,i)=><TextField key={field} name={k+field} type="number" label={['Sales cycle (working days)','New company to paid (%)','Qualified to paid by deadline (%)'][i]}
          defaultValue={scenarios[k]?scenarios[k][field]*(i?100:1):''} slotProps={{htmlInput:{min:i?0:1,max:i?100:365,step:i?'any':1}}}/>)}
      </Stack>
    </fieldset>)}
    <p>Portfolio and operating assumptions</p>
    {Object.entries(fields).map(([k,label])=><TextField key={k} name={k} type="number" label={label} slotProps={{htmlInput:{min:0,step:'any'}}}
      defaultValue={config[k]!==undefined?Number(config[k])*(k==='implementation_win'?100:1):({annual:400000,start_hour:9,end_hour:17} as Record<string,number>)[k]??''}/>)}
    <TextField required name="reason" label="Basis for these assumptions" multiline/>
    {error&&<Alert severity="warning">{error}</Alert>}
    <WriteMessage error={write.error} ok={write.isSuccess?'Assumptions saved':undefined}/>
    <Button type="submit" disabled={write.isPending}>Save planning assumptions</Button>
  </Stack>
}
