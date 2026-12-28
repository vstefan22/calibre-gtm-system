import { Alert, Button, Checkbox, FormControlLabel, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { getBlog, lines, offers, categories, suitability, destinations, label, useBlogWrite } from './api'
import type { Brief, Source, LinkedInBrief, Settings, Copy, Destination } from './api'
import { ErrorNote, FieldSelect } from './Controls'

function SourcesSelect({value, onChange, sources, assets = false}: {
  value: string[]; onChange: (value: string[]) => void; sources: Source[]; assets?: boolean
}) {
  const relevant = sources.filter(item => (item.kind === 'asset') === assets)
  return relevant.length > 0 && <fieldset><legend>{assets ? 'Assets' : 'Blog source selection'}</legend>
    {relevant.map(item => <div key={item.id}>
      <FormControlLabel control={<Checkbox checked={value.includes(item.id)} disabled={item.superseded && !value.includes(item.id)}
        onChange={event => onChange(event.target.checked ? [...value, item.id] : value.filter(id => id !== item.id))}/>}
        label={`${item.title} (${item.superseded ? 'Superseded' : label(item.access)})`}/>
    </div>)}
  </fieldset>
}

export function BriefForm({id, brief, onSaved}: {id?: string; brief?: Brief; onSaved: (id: string) => void}) {
  const [values, setValues] = useState({
    title: brief?.title ?? '', reader: brief?.reader ?? '', question: brief?.question ?? '',
    takeaway: brief?.takeaway ?? '', artifact: brief?.artifact ?? '', offer: brief?.offer ?? '',
    category: brief?.category ?? 'engineering', suitability: brief?.suitability ?? 'unknown',
    research_leads: brief?.research_leads.join('\n') ?? '', founder_inputs: brief?.founder_inputs.join('\n') ?? '',
    source_ids: brief?.source_ids ?? [],
  })
  const library = useQuery({queryKey: ['blog', 'sources'], queryFn: () => getBlog<Source[]>('sources/')})
  const save = useBlogWrite<{id: string}>(id ? `articles/${id}/` : '', item => onSaved(item.id))
  type BriefText = 'title' | 'reader' | 'question' | 'takeaway' | 'artifact' | 'research_leads' | 'founder_inputs'
  const field = (key: BriefText, title: string, required = true, multiline = false) =>
    <TextField label={title} value={values[key]} required={required} multiline={multiline} minRows={multiline ? 2 : undefined}
      onChange={event => setValues({...values, [key]: event.target.value})}/>
  return <form className="blog-form" onSubmit={event => {
    event.preventDefault()
    save.mutate({...values, version: brief?.version, research_leads: lines(values.research_leads), founder_inputs: lines(values.founder_inputs)})
  }}>
    {field('title', 'Working title')}
    <div className="blog-form-grid">{field('reader', 'Primary reader')}{field('question', 'Reader decision or question')}</div>
    {field('takeaway', 'What the reader can do after reading', true, true)}
    {field('artifact', 'Worksheet, checklist or example', true, true)}
    <div className="blog-form-grid">
      <FieldSelect label="Category" value={values.category} options={categories} onChange={category =>
        setValues({...values, category: category as Brief['category']})}/>
      <FieldSelect label="Offer" value={values.offer} options={offers} empty="Standalone guide" onChange={offer =>
        setValues({...values, offer: offer as Brief['offer']})}/>
    </div>
    <FieldSelect label="Channel suitability" value={values.suitability} options={suitability} onChange={value =>
      setValues({...values, suitability: value as Brief['suitability']})}/>
    {field('research_leads', 'Research leads, one per line', false, true)}
    {field('founder_inputs', 'Open questions, one per line', false, true)}
    <SourcesSelect value={values.source_ids} onChange={source_ids => setValues({...values, source_ids})} sources={library.data ?? []}/>
    <ErrorNote error={save.error || library.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={save.isPending}>{id ? 'Save brief changes' : 'Add brief'}</Button></div>
  </form>
}

export function TopicForm({onSaved}: {onSaved: () => void}) {
  const [note, setNote] = useState('')
  const [urls, setUrls] = useState('')
  const run = useBlogWrite('topics/', onSaved)
  return <form className="blog-form" onSubmit={event => {
    event.preventDefault()
    run.mutate({note, urls: lines(urls)})
  }}>
    <TextField label="Buyer question or approved professional notes" value={note} onChange={event => setNote(event.target.value)} multiline minRows={4}
      helperText="Use notes cleared for Blog research."/>
    <TextField label="Original public source URLs, one per line" value={urls} onChange={event => setUrls(event.target.value)} multiline minRows={2}/>
    <ErrorNote error={run.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={run.isPending}>Queue topic discovery</Button></div>
  </form>
}

export function ImportForm({onSaved}: {onSaved: (id: string) => void}) {
  const [selected, setSelected] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const briefs = useQuery({queryKey: ['blog', 'linkedin'], queryFn: () => getBlog<LinkedInBrief[]>('linkedin/')})
  const imported = useBlogWrite<{id: string}>('linkedin/', result => onSaved(result.id))
  const brief = briefs.data?.find(item => item.id === selected)
  return <form className="blog-form" onSubmit={event => {
    event.preventDefault()
    imported.mutate({brief: selected, suitability: 'professional'})
  }}>
    {briefs.data?.length === 0 && <Alert severity="info">Create a professional topic in LinkedIn Content first.</Alert>}
    <FieldSelect label="LinkedIn brief" value={selected} options={Object.fromEntries((briefs.data ?? []).map(item => [item.id, item.angle]))}
      empty="Select a brief" onChange={id => {setSelected(id); setConfirmed(false)}}/>
    {brief && <p>{brief.reader} · {brief.takeaway}</p>}
    <FormControlLabel label="I confirm this is a professional topic suitable for the Blog." control={<Checkbox checked={confirmed}
      onChange={event => setConfirmed(event.target.checked)}/>}/>
    <p>Review the expanded angle and select sources with Blog permission before drafting.</p>
    <ErrorNote error={imported.error || briefs.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={!selected || !confirmed || imported.isPending}>Import brief</Button></div>
  </form>
}

export function ShareForm({path, onSaved}: {path: string; onSaved: () => void}) {
  const [confirmed, setConfirmed] = useState(false)
  const save = useBlogWrite(path, onSaved)
  return <form className="blog-form" onSubmit={event => {
    event.preventDefault()
    save.mutate({confirmed})
  }}>
    <p>LinkedIn Content will receive this reference in its material library for separate editorial review.</p>
    <FormControlLabel label="I confirm the reference can be shared for LinkedIn review."
      control={<Checkbox checked={confirmed} onChange={event => setConfirmed(event.target.checked)}/>}/>
    <ErrorNote error={save.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={!confirmed || save.isPending}>Share for review</Button></div>
  </form>
}

export function SourceForm({onSaved, source}: {onSaved: (source: Source) => void; source?: Source}) {
  const [kind, setKind] = useState(source?.kind ?? 'primary')
  const [access, setAccess] = useState(source?.access ?? 'private')
  const [classification, setClassification] = useState(source?.suitability ?? 'unknown')
  const save = useBlogWrite<Source>('sources/', onSaved)
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    form.set('kind', kind)
    form.set('access', access)
    form.set('suitability', classification)
    if (source) form.set('previous', source.id)
    for (const [key, value] of form.entries()) {
      if (!value || value instanceof File && !value.size) form.delete(key)
    }
    save.mutate(form)
  }
  return <form className="blog-form" onSubmit={submit}>
    <TextField name="title" label="Source title" defaultValue={source?.title} required inputProps={{maxLength: 200}}/>
    <div className="blog-form-grid">
      <FieldSelect label="Source type" value={kind} onChange={setKind} options={{primary: 'Primary source', lead: 'Research lead', note: 'Founder note',
        case: 'Project material', offer: 'Offer facts', asset: 'Asset'}}/>
      <FieldSelect label="Channel suitability" value={classification} onChange={setClassification} options={suitability}/>
      <FieldSelect label="Access and permitted use" value={access} onChange={setAccess} options={{private: 'Private',
        public: 'Public source', cleared: 'Approved for public use'}}/>
      <TextField name="url" type="url" label="Canonical HTTPS URL" defaultValue={source?.url} required={access === 'public'}/>
      <TextField name="provenance" label="Provenance" defaultValue={source?.provenance} required/>
      <TextField name="permission" label="Blog permission or public use basis" defaultValue={source?.permission} required={access !== 'private'}/>
      <TextField name="checked_on" type="date" label="Checked on" defaultValue={source?.checked_on} required={access !== 'private'} slotProps={{inputLabel: {shrink: true}}}/>
      <TextField name="expires_on" type="date" label="Recheck by" defaultValue={source?.expires_on} slotProps={{inputLabel: {shrink: true}}}/>
    </div>
    <TextField name="locator" label="Section, version or other locator" defaultValue={source?.locator}/>
    <TextField name="excerpt" label="Supporting excerpt or note" defaultValue={source?.excerpt} multiline minRows={3}/>
    {kind === 'asset' && <><label>Asset file <input name="file" type="file" required/></label>
      <TextField name="alt" label="Alternative text" defaultValue={source?.alt} required/></>}
    <ErrorNote error={save.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={save.isPending}>{source ? 'Save new source version' : 'Add source'}</Button></div>
  </form>
}

export function SettingsForm({settings, onSaved, panel}: {panel:'settings'|'voices'|'materials'; settings: Settings; onSaved: () => void}) {
  const [value, setValue] = useState(settings)
  const library = useQuery({queryKey: ['blog', 'sources'], queryFn: () => getBlog<Source[]>('sources/')})
  const save = useBlogWrite('settings/', onSaved)
  const [sourceOpen, setSourceOpen] = useState(false)
  const [source, setSource] = useState<Source>()
  const [shareId, setShareId] = useState('')
  function mapDestination(key: string, update: Partial<Destination>) {
    const current = value.destinations[key] ?? {url: '', checked: false}
    const next = {...current, ...(update.url !== undefined && update.url !== current.url ? {checked: false} : {}), ...update}
    setValue({...value, destinations: {...value.destinations, [key]: next}})
  }
  return <>
    <form className="blog-form" onSubmit={event => {
      event.preventDefault()
      save.mutate({...value, samples: value.samples.filter(sample => sample.trim()), destinations: Object.fromEntries(Object.entries(value.destinations).filter(([, item]) => item.url))})
    }}>
      {panel==='settings' && <><h3>Website handoff</h3>
      <div className="blog-form-grid">
        <TextField label="Allowed website hostname" value={value.site_host} placeholder="www.example.test" onChange={event =>
          setValue({...value, site_host: event.target.value})}/>
        <FormControlLabel label="Website ready for manual publication" control={<Checkbox checked={value.site_ready} onChange={event =>
          setValue({...value, site_ready: event.target.checked})}/>}/>
      </div>
      {Object.entries(destinations).map(([key, title]) => <div className="blog-source-row" key={key}>
        <TextField label={title} type="url" placeholder="https://" value={value.destinations[key]?.url ?? ''}
          onChange={event => mapDestination(key, {url: event.target.value})}/>
        <FormControlLabel label="Link checked" control={<Checkbox checked={value.destinations[key]?.checked ?? false}
          disabled={!value.destinations[key]?.url} onChange={event => mapDestination(key, {checked: event.target.checked, rechecked: event.target.checked})}/>}/>
      </div>)}
      <h3>Cadence</h3>
      <FormControlLabel label="Queue one article proposal per interval after launch" control={<Checkbox checked={value.scheduling}
        onChange={event => setValue({...value, scheduling: event.target.checked})}/>}/>
      <div className="blog-form-grid">
        <TextField label="Cadence in days" type="number" value={value.cadence_days} slotProps={{htmlInput: {min: 1, max: 90}}}
          onChange={event => setValue({...value, cadence_days: Number(event.target.value)})}/>
        <TextField label="Proposed launch batch" type="number" value={value.launch_batch} slotProps={{htmlInput: {min: 1, max: 12}}}
          onChange={event => setValue({...value, launch_batch: Number(event.target.value)})}/>
      </div>
      </>}
      {panel==='voices' && <><h3>Long-form voice v{value.voice_version}</h3>
      <TextField label="Confirmed style guidance" value={value.guidance} onChange={event =>
        setValue({...value, guidance: event.target.value})} multiline minRows={3}/>
      {[0, 1, 2, 3].map(index => <TextField key={index} label={`Approved writing sample ${index + 1}`}
        value={value.samples[index] ?? ''} multiline onChange={event =>
          setValue({...value, samples: Array.from({length: 4}, (_, position) =>
            position === index ? event.target.value : value.samples[position] ?? '')})}/>)}
      </>}
      {panel==='materials' && <SourcesSelect value={value.source_ids} onChange={source_ids => setValue({...value, source_ids})} sources={library.data ?? []}/>}
      <ErrorNote error={save.error || library.error}/>
      <div className="blog-form-actions"><Button type="submit" disabled={save.isPending}>Save Blog settings</Button></div>
    </form>
    {panel==='materials' && <section className="blog-panel">
      <h3>Source library</h3>
      <Button variant="outlined" onClick={() => {setSource(undefined); setSourceOpen(true)}}>Add source or asset</Button>
      <ul className="blog-list">{library.data?.map(item => <li key={item.id}>{item.title} ({item.superseded ? 'superseded' : label(item.access)})
        {!item.superseded && <Button variant="text" onClick={() => {setSource(item); setSourceOpen(true)}}>Update evidence</Button>}
        {!item.superseded && !item.fixture && item.access !== 'private' && item.suitability === 'professional' &&
          !['asset', 'lead'].includes(item.kind) && <Button variant="text" onClick={() => setShareId(item.id)}>Share with LinkedIn</Button>}
      </li>)}</ul>
      {shareId && <ShareForm key={shareId} path={`sources/${shareId}/linkedin/`} onSaved={() => setShareId('')}/>}
      {sourceOpen && <SourceForm key={source?.id ?? 'new'} source={source} onSaved={() => setSourceOpen(false)}/>}
    </section>}
  </>
}

export function CopyForm({path, copy, revision, sourceIds, onSaved}: {
  path: string; copy: Copy; revision: string; sourceIds: string[]; onSaved: () => void
}) {
  const [value, setValue] = useState(copy)
  const [instruction, setInstruction] = useState('')
  const [sources, setSources] = useState(sourceIds)
  const library = useQuery({queryKey: ['blog', 'sources'], queryFn: () => getBlog<Source[]>('sources/')})
  const save = useBlogWrite(path, onSaved)
  const field = (key: 'title' | 'summary' | 'slug' | 'description' | 'byline' | 'reviewer' | 'cta' | 'body',
    title: string, required = true, rows?: number) => <TextField label={title} value={value[key]} required={required}
    multiline={!!rows} minRows={rows} onChange={event => setValue({...value, [key]: event.target.value})}/>
  return <form className="blog-form" onSubmit={event => {
    event.preventDefault()
    save.mutate({revision, copy: {...value, claim_candidates: value.claim_candidates.filter(claim => value.body.includes(claim))},
      instruction, source_ids: Array.from(new Set([...sources, ...value.assets]))})
  }}>
    {field('title', 'Title')}{field('body', 'Article Markdown', true, 14)}
    <div className="blog-form-grid">{field('summary', 'Summary')}{field('description', 'Page description')}
      {field('slug', 'Suggested slug')}{field('byline', 'Actual byline', false)}
      {field('reviewer', 'Actual practitioner reviewer', false)}{field('cta', 'Next-step label')}
    </div>
    <FieldSelect label="Primary destination" value={value.cta_key} options={destinations}
      onChange={cta_key => setValue({...value, cta_key})}/>
    <fieldset><legend>Additional internal links</legend>{Object.entries(destinations).map(([key, title]) =>
      <FormControlLabel key={key} label={title} control={<Checkbox checked={value.links.includes(key)}
        onChange={event => setValue({...value, links: event.target.checked ? [...value.links, key] : value.links.filter(item => item !== key)})}/>}/>)}</fieldset>
    <SourcesSelect value={sources} onChange={setSources} sources={library.data ?? []}/>
    <SourcesSelect value={value.assets} onChange={assets => setValue({...value, assets})} sources={library.data ?? []} assets/>
    <TextField label="Revision note" value={instruction} onChange={event => setInstruction(event.target.value)} multiline minRows={2}/>
    <ErrorNote error={save.error || library.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={save.isPending}>Save and fact-check new revision</Button></div>
  </form>
}
