import { WritingStyles } from '../../shared/WritingStyles'
import { Box, Button, Chip, Dialog, DialogContent, DialogTitle, Stack } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { LoadError, Loading } from '../../shared/ui'
import { getBlog, inProgress, offers, categories, statuses } from './api'
import type { Queue, Settings } from './api'
import { BriefForm, TopicForm, ImportForm, SettingsForm } from './Forms'
import { ArticleScreen } from './Article'
import { FieldSelect, Status, RunLine } from './Controls'
import { ChatGPTConnection } from '../linkedin/ChatGPTConnection'
import './blog.css'

type Panel = 'brief' | 'topics' | 'linkedin' | 'settings' | 'voices' | 'materials'

function QueueScreen() {
  const [panel, setPanel] = useState<Panel | null>(null)
  const [offer, setOffer] = useState('')
  const [category, setCategory] = useState('')
  const [status, setStatus] = useState('')
  const navigate = useNavigate()
  const queue = useQuery({
    queryKey: ['blog', 'queue'], queryFn: () => getBlog<Queue>(),
    refetchInterval: query => query.state.data?.articles.some(item => inProgress(item.run)) ||
      query.state.data?.discovery.some(inProgress) ? 2500 : false,
  })
  if (queue.error) return <LoadError error={messageFor(queue.error, 'Could not load Blog.')} retry={() => void queue.refetch()}/>
  if (!queue.data) return <Loading message="Loading the editorial queue…"/>
  const {articles, settings, discovery} = queue.data
  const matching = articles.filter(item => (!offer || (offer === 'general' ? !item.brief.offer : item.brief.offer === offer)) &&
    (!category || item.brief.category === category) && (!status || (status === 'live' ? item.live :
      status === 'ready' ? item.ready : status === 'rechecks' ? item.rechecks.length : item.state === status)))
  const approved = articles.filter(item => item.review_export).length
  const close = () => setPanel(null)
  const openArticle = (id: string) => { close(); void navigate(`/blog/${id}/`) }
  const titles = {brief: 'Add a brief', topics: 'Discover topics', linkedin: 'Import a LinkedIn brief', settings: 'Blog settings', voices:'Voices', materials:'Materials'}

  return <div className="blog">
    <header className="blog-header">
      <div><h1>Blog</h1><p>Prepare, verify, and approve articles for the Calibre website.</p></div>
      <Stack direction="row" gap={1} flexWrap="wrap" useFlexGap>
        <Button onClick={() => setPanel('brief')}>Add brief</Button>
        <Button variant="outlined" onClick={() => setPanel('topics')}>Discover topics</Button>
        <Button variant="text" onClick={()=>setPanel('materials')}>Materials</Button>
        <Button variant="text" onClick={()=>setPanel('voices')}>Voices</Button>
        <Button variant="text" onClick={() => setPanel('settings')}>Settings</Button>
      </Stack>
    </header>
    <div className="blog-layout">
      <section className="blog-paper" aria-label="Editorial queue">
        <div className="blog-section-head"><h2>Editorial queue</h2><Button variant="text" onClick={() => setPanel('linkedin')}>Import from LinkedIn</Button></div>
        <div className="blog-filters">
          <FieldSelect label="Offer" value={offer} options={{...offers, general: 'Standalone guides'}} empty="All offers" onChange={setOffer}/>
          <FieldSelect label="Category" value={category} options={categories} empty="All categories" onChange={setCategory}/>
          <FieldSelect label="Status" value={status} options={statuses} empty="All statuses" onChange={setStatus}/>
        </div>
        {matching.length ? <ul className="blog-queue">{matching.map(item => <li key={item.id}>
          <div className="blog-queue-title"><Link to={`/blog/${item.id}/`}>{item.title}</Link>
            <p>{item.brief.offer ? offers[item.brief.offer] : categories[item.brief.category]}{item.fixture && ' · Fixture'}</p>
            {item.reason && <small>{item.reason}</small>}
          </div>
          <Status item={item}/>
        </li>)}</ul> : <p className="blog-empty">{articles.length ? 'No articles match these filters.' : 'Add a brief or discover a topic to start the queue.'}</p>}
      </section>
      <aside className="blog-rail">
        {settings.provider === 'openai_chatgpt' && <ChatGPTConnection surface="blog"/>}
        <HandoffSummary settings={settings} approved={approved} live={articles.filter(item => item.live).length}/>
        {discovery.length > 0 && <section className="blog-paper blog-padding">
          <h2>Topic runs</h2>{discovery.slice(0, 5).map(run => <RunLine key={run.id} run={run}/>)}
        </section>}
      </aside>
    </div>
    <Dialog open={panel !== null} onClose={close} fullWidth maxWidth="md">
      {panel && <><DialogTitle>{titles[panel]}</DialogTitle><DialogContent dividers>
        {panel === 'brief' && <BriefForm onSaved={openArticle}/>}
        {panel === 'topics' && <TopicForm onSaved={close}/>}
        {panel === 'linkedin' && <ImportForm onSaved={openArticle}/>}
        {(panel==='voices'||panel==='materials') && <WritingStyles channel="blog" materials={panel==='materials'}/>}
        {(panel==='voices'||panel==='materials'||panel==='settings') && <SettingsForm panel={panel} settings={settings} onSaved={close}/>}
      </DialogContent></>}
    </Dialog>
  </div>
}

function HandoffSummary({settings, approved, live}: {settings: Settings; approved: number; live: number}) {
  return <Box className="blog-handoff-summary">
    <Chip size="small" variant="outlined" color={settings.site_ready ? 'success' : 'default'} label={settings.site_ready ? 'Site ready' : 'Prelaunch'}/>
    <h2>Website handoff</h2>
    <p>{settings.site_ready ? `Allowed host: ${settings.site_host}` : 'Approve copy and download review packages during the redesign.'}</p>
    <dl><div><dt>Approved for review export</dt><dd>{approved}</dd></div>
      <div><dt>Proposed launch batch</dt><dd>{settings.launch_batch}</dd></div>
      <div><dt>Recorded live</dt><dd>{live}</dd></div>
      <div><dt>Discovery cadence</dt><dd>{settings.scheduling ? `Every ${settings.cadence_days} days` : 'Manual'}</dd></div>
      <div><dt>Editorial provider</dt><dd>{settings.provider === 'openai_chatgpt' ? 'ChatGPT subscription' : settings.provider === 'fixture' ? 'Fixtures' : 'OpenAI API'}</dd></div></dl>
  </Box>
}

export function Blog() {
  const {articleId} = useParams()
  return articleId ? <ArticleScreen key={articleId} id={articleId}/> : <QueueScreen/>
}
