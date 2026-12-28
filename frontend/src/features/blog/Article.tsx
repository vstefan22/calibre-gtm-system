import { StylePicker, StyleDetail } from '../../shared/WritingStyles'
import { Alert, Button, Checkbox, Chip, Dialog, DialogContent, DialogTitle, FormControlLabel, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { LoadError, Loading, shortDate } from '../../shared/ui'
import { articlePath, categories, destinations, getBlog, inProgress, label, offers, useBlogWrite } from './api'
import type { Article, Check, Copy, Publication, Source } from './api'
import { ErrorNote, FieldSelect, RunLine, Status } from './Controls'
import { BriefForm, CopyForm, ShareForm, SourceForm } from './Forms'

function inline(value: string) {
  return value.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((text, index) => {
    if (text.startsWith('**') && text.endsWith('**')) return <strong key={index}>{text.slice(2, -2)}</strong>
    if (text.startsWith('`') && text.endsWith('`')) return <code key={index}>{text.slice(1, -1)}</code>
    return text
  })
}

// React renders all supplied text as text nodes. The editorial preview uses a small Markdown subset.
function Markdown({body}: {body: string}) {
  return body.trim().split(/\n\s*\n/).map((block, index) => {
    if (block.startsWith('```') && block.endsWith('```')) return <pre key={index}>{block.split('\n').slice(1, -1).join('\n')}</pre>
    const lines = block.split('\n')
    if (lines.every(line => /^[-*]\s/.test(line))) return <ul key={index}>{lines.map((line, i) => <li key={i}>{inline(line.slice(2))}</li>)}</ul>
    if (lines.every(line => /^\d+\.\s/.test(line))) return <ol key={index}>{lines.map((line, i) =>
      <li key={i}>{inline(line.replace(/^\d+\.\s/, ''))}</li>)}</ol>
    if (/^#{1,2}\s/.test(block)) return <h2 key={index}>{inline(block.replace(/^#{1,2}\s/, ''))}</h2>
    if (/^#{3,6}\s/.test(block)) return <h3 key={index}>{inline(block.replace(/^#{3,6}\s/, ''))}</h3>
    if (block.startsWith('> ')) return <blockquote key={index}>{inline(block.replace(/^> /gm, ''))}</blockquote>
    return <p key={index}>{inline(block)}</p>
  })
}

function Issues({issues}: {issues: string[]}) {
  return issues.length > 0 && <ul className="blog-list">{issues.map(issue => <li key={issue}>{issue}</li>)}</ul>
}

function Evidence({source}: {source: Source}) {
  return <div>
    <strong>{source.url ? <a href={source.url} target="_blank" rel="noreferrer">{source.title}</a> : source.title}</strong>
    <p>{label(source.access)} · {source.provenance}{source.superseded && ' · Superseded'}</p>
    {source.locator && <p>{source.locator}</p>}
    {source.checked_on && <p>Checked {source.checked_on}{source.expires_on && `, recheck by ${source.expires_on}`}</p>}
    {source.permission && <p>{source.permission}</p>}
    {source.excerpt && <blockquote>{source.excerpt}</blockquote>}
    {source.download && <p><a href={source.download}>{source.filename}</a>{source.alt && ` · ${source.alt}`}</p>}
  </div>
}

function CheckReview({check}: {check: Check}) {
  return <div>
    <p><Chip size="small" color={check.cleared ? 'success' : 'warning'} label={check.cleared ? 'Editorially cleared' : 'Editorial hold'}/>
      {' '}{check.checked_on ?? shortDate(check.created_at)}</p>
    <Issues issues={check.reasons}/>
    {check.claims.map(item => <section key={item.id} className="blog-claim">
      <strong>{label(item.finding)}</strong>{' · '}{label(item.locator)}{' · '}{label(item.kind)}
      <blockquote>{item.wording}</blockquote>
      <p>{item.rationale}</p>
      {item.context && <p>{item.context}</p>}
      {item.evidence_excerpt && <blockquote>{item.evidence_excerpt}</blockquote>}
      {item.recheck_on && <p>Recheck by {item.recheck_on}</p>}
      {item.calculation && <p>{label(item.calculation.operation)} of {item.calculation.inputs.join(', ')} gives {item.calculation.total}.
        {' '}{item.calculation.assumptions}</p>}
      {item.source && <Evidence source={item.source}/>}
    </section>)}
  </div>
}

function RevisionDiff({before, after}: {before: Copy; after: Copy}) {
  const change = Object.keys(after).filter(key => JSON.stringify(before[key as keyof Copy]) !== JSON.stringify(after[key as keyof Copy]))
  if (!change.length) return <p>Copy and metadata match the preceding revision. Review the source selections for evidence changes.</p>
  return <>{change.map(key => <details key={key} className="blog-claim" open={key === 'body'}>
    <summary>{label(key)}</summary>
    <div className="blog-form-grid">
      <div><strong>Previous</strong><pre className="blog-diff">{String(before[key as keyof Copy])}</pre></div>
      <div><strong>Current</strong><pre className="blog-diff">{String(after[key as keyof Copy])}</pre></div>
    </div>
  </details>)}</>
}

function ReviewPanels({article}: {article: Article}) {
  const revision = article.revision
  if (!revision) return null
  return <div className="blog-panel">
    <details className="blog-paper blog-padding">
      <summary>Outline and metadata</summary>
      <ul className="blog-list">{(revision.copy.body.match(/^#{1,6} .+$/gm) ?? []).map((heading, i) =>
        <li key={i}>{heading.replace(/^#+ /, '')}</li>)}</ul>
      <dl className="blog-definitions">
        <div><dt>Page description</dt><dd>{revision.copy.description}</dd></div>
        <div><dt>Suggested slug</dt><dd>{revision.copy.slug}</dd></div>
        <div><dt>Voice</dt><dd>Version {revision.voice_version}</dd></div>
        <div><dt>Revision ID</dt><dd>{revision.id}</dd></div>
        {revision.approval && <div><dt>Human approval</dt><dd>{shortDate(revision.approval.created_at)}</dd></div>}
      </dl>
    </details>
    <StyleDetail style={revision.style} instructions={revision.instructions}/>
    <details className="blog-paper blog-padding blog-panel" open={revision.checks.length > 0 && article.state === 'needs_input'}>
      <summary>Claim evidence and reviews ({revision.checks.length})</summary>
      {revision.checks.length ? revision.checks.map((check, index) => index === 0 ?
        <CheckReview key={check.id} check={check}/> :
        <details key={check.id}><summary>Earlier review on {shortDate(check.created_at)}</summary><CheckReview check={check}/></details>) :
        <p>Fact-check findings will appear here after the worker finishes.</p>}
    </details>
    <details className="blog-paper blog-padding blog-panel">
      <summary>Sources and assets ({revision.sources.length})</summary>
      {revision.sources.length ? revision.sources.map(source => <section className="blog-claim" key={source.id}><Evidence source={source}/></section>) :
        <p>No source material is attached to this revision.</p>}
    </details>
    {revision.previous_copy && <details className="blog-paper blog-padding blog-panel">
      <summary>Changes from preceding revision</summary>
      <RevisionDiff before={revision.previous_copy} after={revision.copy}/>
    </details>}
  </div>
}

function BriefBody({article}: {article: Article}) {
  const brief = article.brief
  return <div className="blog-paper blog-padding">
    <h2>Topic brief</h2>
    <dl className="blog-definitions">
      <div><dt>Reader</dt><dd>{brief.reader}</dd></div>
      <div><dt>Decision</dt><dd>{brief.question}</dd></div>
      <div><dt>Takeaway</dt><dd>{brief.takeaway}</dd></div>
      <div><dt>Practical artifact</dt><dd>{brief.artifact}</dd></div>
      <div><dt>Channel suitability</dt><dd>{label(brief.suitability)}</dd></div>
      {brief.offer_stage && <div><dt>Offer stage</dt><dd>{label(brief.offer_stage)}</dd></div>}
    </dl>
    {brief.research_leads.length > 0 && <><h3>Research leads</h3><Issues issues={brief.research_leads}/></>}
    {brief.founder_inputs.length > 0 && <><h3>Founder input needed</h3><Issues issues={brief.founder_inputs}/></>}
    {brief.overlap_id && <Alert severity="info" action={<Link to={`/blog/${brief.overlap_id}/`}>Open existing article</Link>}>
      This question may be an update to an existing article.</Alert>}
    {brief.linkedin_id && <p>Imported from a professional LinkedIn brief.</p>}
  </div>
}

type EditPanel = 'copy' | 'brief' | 'feedback' | 'source' | 'publication' | 'measurement' | 'share' | 'update-live'

export function ArticleScreen({id}: {id: string}) {
  const [selected, setSelected] = useState('')
  const [style,setStyle] = useState('')
  const [panel, setPanel] = useState<EditPanel | null>(null)
  const [download, setDownload] = useState<{id: string; download: string; mode: string; revision: string | null}>()
  const path = articlePath(id)
  const query = useQuery({queryKey: ['blog', id, selected],
    queryFn: () => getBlog<Article>(path + (selected ? `?revision=${selected}` : '')),
    refetchInterval: item => item.state.data?.runs.some(inProgress) ? 2500 : false})
  const draft = useBlogWrite(path + 'draft/')
  const approve = useBlogWrite(path + 'approval/')
  const exportPackage = useBlogWrite<{id: string; download: string}>(path + 'export/')
  if (query.error) return <LoadError error={messageFor(query.error, 'Could not load this article.')} retry={() => void query.refetch()}/>
  if (!query.data) return <Loading message="Loading article review…"/>
  const article = query.data
  const revision = article.revision
  const current = revision?.id === article.current_id
  const version = {revision: article.current_id}
  const close = () => setPanel(null)
  const saved = () => {setSelected(''); close()}
  const last = article.publications[0]
  const packageForCurrent = download?.revision === article.current_id ? download : undefined
  const headings = {copy: 'Edit article', brief: 'Edit brief', feedback: 'Editorial feedback', source: 'Add evidence or asset',
    publication: 'Confirm manual publication', measurement: 'Record measurement snapshot', share: 'Share brief with LinkedIn', 'update-live': 'Update recorded publication'}

  function makeExport(mode: string) {
    exportPackage.mutate({...version, mode}, {onSuccess: result => setDownload({...result, mode, revision: version.revision})})
  }

  return <div className="blog">
    <Link to="/blog/">Back to Blog queue</Link>
    <header className="blog-header blog-detail-header">
      <div><h1>{revision?.copy.title ?? article.title}</h1>
        <p>{article.brief.offer ? offers[article.brief.offer] : categories[article.brief.category]}{revision && ` · Version ${revision.number}`}</p></div>
      <Status item={article}/>
    </header>
    {revision?.fixture && <Alert className="blog-mode" severity="info">Fixture-generated article for the synthetic preview.</Alert>}
    {revision && !current && <Alert className="blog-mode" severity="info">Superseded revision. Switch to the current revision to make changes.</Alert>}
    {article.live && <Alert className="blog-mode" severity="success">Recorded live v{article.live.number}. <a href={article.live.url} target="_blank" rel="noreferrer">{article.live.url}</a></Alert>}
    {article.rechecks.length > 0 && <Alert className="blog-mode" severity="warning"><Issues issues={article.rechecks}/></Alert>}
    <div className="blog-layout">
      <div>
        {revision ? <article className="blog-paper blog-reader">
          <div className="blog-prose">
            {revision.copy.byline && <strong>{revision.copy.byline}</strong>}
            {revision.copy.reviewer && <p>Reviewed by {revision.copy.reviewer}</p>}
            <Markdown body={revision.copy.body}/>
            <div className="blog-next-step"><strong>Next step</strong><p>{revision.copy.cta}</p></div>
          </div>
        </article> : <BriefBody article={article}/>}
        <ReviewPanels article={article}/>
        {article.feedback.length > 0 && <details className="blog-paper blog-padding blog-panel">
          <summary>Editorial feedback ({article.feedback.length})</summary>
          {article.feedback.map(item => <section key={item.id} className="blog-claim"><strong>{label(item.kind)}</strong>
            <p>{item.text}</p><small>{shortDate(item.created_at)}</small></section>)}
        </details>}
        {last && <PublicationHistory article={article} onMeasure={() => setPanel('measurement')} onUpdate={() => setPanel('update-live')}/>}
      </div>
      <aside className="blog-rail">
        <section className="blog-paper blog-padding">
          <h2>Editorial actions</h2>
          {article.reason && <Alert severity="warning">{article.reason}</Alert>}
          {article.revisions.length > 1 && <div className="blog-panel"><FieldSelect label="Viewing revision" value={selected}
            options={Object.fromEntries(article.revisions.filter(item => item.id !== article.current_id).map(item => [item.id, `Version ${item.number}`]))}
            empty="Current revision" onChange={setSelected}/></div>}
          <div className="blog-form-actions">
            {!revision && <>
              <StylePicker channel="blog" value={style} onChange={setStyle}/>
              <Button onClick={() => draft.mutate({...version,style})} disabled={draft.isPending || inProgress(article.run) ||
                article.brief.suitability !== 'professional' || !!article.brief.overlap_id || article.brief.founder_inputs.length > 0}>Request draft</Button>
              <Button variant="outlined" disabled={inProgress(article.run)} onClick={() => setPanel('brief')}>Edit brief</Button>
            </>}
            {current && revision && <>
              <Button disabled={article.state !== 'review' || approve.isPending} onClick={() => approve.mutate(version)}>Approve revision</Button>
              <Button variant="outlined" onClick={() => setPanel('copy')}>Edit revision</Button>
            </>}
            <Button variant="text" onClick={() => setPanel('source')}>Add evidence</Button>
            {!article.fixture && article.brief.suitability === 'professional' && !article.brief.founder_inputs.length &&
              <Button variant="text" onClick={() => setPanel('share')}>Share brief with LinkedIn</Button>}
            {(!revision || current) && <Button variant="text" onClick={() => setPanel('feedback')}>Feedback or hold</Button>}
          </div>
          <ErrorNote error={draft.error || approve.error}/>
        </section>
        {current && revision && <section className="blog-paper blog-padding">
          <h2>Publication package</h2>
          <p>Revision {revision.number} · {destinations[revision.copy.cta_key as keyof typeof destinations]}</p>
          <Issues issues={article.production_issues}/>
          <div className="blog-form-actions">
            <Button variant="outlined" disabled={!article.review_export || exportPackage.isPending} onClick={() => makeExport('review')}>Prepare review Markdown</Button>
            <Button disabled={!article.ready || exportPackage.isPending} onClick={() => makeExport('production')}>Prepare production Markdown</Button>
            {packageForCurrent && <Button href={packageForCurrent.download} variant="outlined">Download {packageForCurrent.mode} Markdown</Button>}
            {article.ready && packageForCurrent?.mode === 'production' &&
              <Button variant="outlined" onClick={() => setPanel('publication')}>Confirm live URL</Button>}
          </div>
          <ErrorNote error={exportPackage.error}/>
        </section>}
        {article.runs.length > 0 && <section className="blog-paper blog-padding">
          <h2>Stage history</h2>{article.runs.map(run => <RunLine key={run.id} run={run}/>)}
        </section>}
      </aside>
    </div>
    <Dialog open={panel !== null} onClose={close} maxWidth="md" fullWidth>
      {panel && <><DialogTitle>{headings[panel]}</DialogTitle><DialogContent dividers>
        {panel === 'brief' && <BriefForm id={id} brief={article.brief} onSaved={saved}/>}
        {panel === 'copy' && revision && <CopyForm path={path + 'edit/'} copy={revision.copy} revision={revision.id}
          sourceIds={revision.sources.filter(source => source.kind !== 'asset').map(source => source.id)} onSaved={saved}/>}
        {panel === 'feedback' && <FeedbackForm path={path} revision={article.current_id} onSaved={saved}/>}
        {panel === 'source' && <SourceForm onSaved={saved}/>}
        {panel === 'share' && <ShareForm path={path + 'linkedin/'} onSaved={saved}/>}
        {panel === 'publication' && packageForCurrent && <PublicationForm path={path} article={article}
          exportId={packageForCurrent.id} onSaved={saved}/>}
        {panel === 'update-live' && last && <PublicationForm path={path} article={article} exportId={last.export_id}
          recorded={last} onSaved={saved}/>}
        {panel === 'measurement' && last && <MeasurementForm publication={last} onSaved={saved}/>}
      </DialogContent></>}
    </Dialog>
  </div>
}

function FeedbackForm({path, revision, onSaved}: {path: string; revision: string | null; onSaved: () => void}) {
  const [kind, setKind] = useState('comment')
  const [text, setText] = useState('')
  const save = useBlogWrite(path + 'feedback/', onSaved)
  return <form className="blog-form" onSubmit={event => {
    event.preventDefault()
    save.mutate({kind, text, revision})
  }}>
    <FieldSelect label="Action" value={kind} onChange={setKind} options={{comment: 'Leave comment', hold: 'Put on hold',
      ...(revision ? {revision: 'Request a targeted revision', recheck: 'Recheck current claims'} : {}),
      topic: 'Confirm guidance for this topic', voice: 'Confirm Blog-wide voice guidance'}}/>
    <TextField label="Instruction or finding" value={text} onChange={event => setText(event.target.value)} required multiline minRows={4}/>
    <ErrorNote error={save.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={save.isPending}>Record feedback</Button></div>
  </form>
}

function PublicationForm({path, article, exportId, recorded, onSaved}: {
  path: string; article: Article; exportId: string; recorded?: Publication; onSaved: () => void
}) {
  const [url, setUrl] = useState(recorded?.url ?? '')
  const [at, setAt] = useState('')
  const [accessible, setAccessible] = useState(false)
  const [links, setLinks] = useState(false)
  const [checks, setChecks] = useState({
    crawlability: String(recorded?.checklist.crawlability ?? 'pending'),
    canonical: String(recorded?.checklist.canonical ?? 'pending'),
    sitemap: String(recorded?.checklist.sitemap ?? 'pending'),
  })
  const save = useBlogWrite(path + 'publication/', onSaved)
  return <form className="blog-form" onSubmit={event => {
    event.preventDefault()
    save.mutate({revision: recorded?.revision ?? article.current_id, export: exportId, previous: article.live?.id ?? null,
      url, published_at: at ? new Date(at).toISOString() : recorded?.published_at, accessible, links_work: links, ...checks})
  }}>
    <TextField label="Actual HTTPS article URL" type="url" required value={url} onChange={event => setUrl(event.target.value)}/>
    <TextField label="Actual publication time (local)" type="datetime-local" value={at} required={!recorded} helperText={recorded ? "Leave blank to keep the original publication time." : undefined}
      slotProps={{inputLabel: {shrink: true}}} onChange={event => setAt(event.target.value)}/>
    <FormControlLabel label="The live URL is accessible and contains this exact revision" control={<Checkbox checked={accessible}
      onChange={event => setAccessible(event.target.checked)}/>}/>
    <FormControlLabel label="The article links and primary next step work" control={<Checkbox checked={links}
      onChange={event => setLinks(event.target.checked)}/>}/>
    {(Object.keys(checks) as (keyof typeof checks)[]).map(key => <FieldSelect key={key}
      label={{crawlability: 'Crawlability', canonical: 'Canonical URL', sitemap: 'Sitemap inclusion'}[key]}
      value={checks[key]} options={{pending: 'Pending', checked: 'Checked', not_applicable: 'Not applicable'}}
      onChange={value => setChecks({...checks, [key]: value})}/>)}
    <ErrorNote error={save.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={!accessible || !links || save.isPending}>Record publication</Button></div>
  </form>
}

function PublicationHistory({article, onMeasure, onUpdate}: {article: Article; onMeasure: () => void; onUpdate: () => void}) {
  return <section className="blog-paper blog-padding blog-panel">
    <div className="blog-section-head"><h2>Publication history</h2><div className="blog-form-actions"><Button variant="outlined" onClick={onMeasure}>Add measurement</Button>
      <Button variant="text" onClick={onUpdate}>Update live record</Button></div></div>
    {article.publications.map(item => <div key={item.id} className="blog-claim">
      <p><strong>Version {item.number}</strong>{' · '}{shortDate(item.published_at)}{' · '}
        <a href={item.url} target="_blank" rel="noreferrer">{item.url}</a></p>
      <p>{item.cta}{item.destination && <> · <a href={item.destination} target="_blank" rel="noreferrer">CTA destination</a></>}</p>
      <p>{Object.entries(item.checklist).filter(([, value]) => typeof value === 'string').map(([key, value]) => `${label(key)} ${label(String(value)).toLowerCase()}`).join(' · ')}</p>
      <p><a href={`/api/blog/exports/${item.export_id}/file/`}>Download recorded revision package</a></p>
      {item.measurements.map(snapshot => <div key={snapshot.id}>
        <strong>{snapshot.observed_on} · {label(snapshot.attribution)} attribution</strong>
        <p>{Object.entries(snapshot.metrics).map(([key, value]) => `${label(key)} ${value}`).join(' · ')}</p>
        {snapshot.evidence && <p>{snapshot.evidence}</p>}{snapshot.notes && <p>{snapshot.notes}</p>}
      </div>)}
    </div>)}
  </section>
}

function MeasurementForm({publication, onSaved}: {publication: Publication; onSaved: () => void}) {
  const [attribution, setAttribution] = useState('unknown')
  const save = useBlogWrite(`publications/${publication.id}/measurements/`, onSaved)
  const metrics = ['impressions', 'clicks', 'offer_clicks', 'contact_clicks', 'qualified_inquiries']
  return <form className="blog-form" onSubmit={event => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const counts = Object.fromEntries(metrics.filter(key => form.get(key) !== '').map(key => [key, Number(form.get(key))]))
    save.mutate({...counts, attribution, observed_on: form.get('observed_on'), evidence: form.get('evidence'), notes: form.get('notes')})
  }}>
    <TextField name="observed_on" type="date" label="Observed on" required slotProps={{inputLabel: {shrink: true}}}/>
    <div className="blog-form-grid">{metrics.map(key => <TextField key={key} name={key} type="number" label={label(key)}
      slotProps={{htmlInput: {min: 0}}}/>)}</div>
    <FieldSelect label="Inquiry attribution" value={attribution} onChange={setAttribution}
      options={{unknown: 'Unknown', direct: 'Direct evidence', buyer_reported: 'Buyer-reported influence'}}/>
    <TextField name="evidence" label="Attribution evidence" required={attribution !== 'unknown'} multiline minRows={2}/>
    <TextField name="notes" label="Measurement notes" multiline minRows={2}/>
    <ErrorNote error={save.error}/>
    <div className="blog-form-actions"><Button type="submit" disabled={save.isPending}>Save measurement</Button></div>
  </form>
}
