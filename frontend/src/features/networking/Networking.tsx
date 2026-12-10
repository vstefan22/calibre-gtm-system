import { Alert, Button, LinearProgress, ToggleButton, ToggleButtonGroup } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { messageFor } from '../../shared/http'
import { dateText, LoadError, Loading } from '../../shared/ui'
import { loadSettings, loadWeek, refreshWeek, settingsKey, weekKey } from './api'
import type { Format, SearchRun } from './api'
import { EventCard } from './EventCard'
import { calendarDate, dateRange, locationName, matchesFormat, moveDate } from './format'
import { PreferencesDialog } from './PreferencesDialog'
import './networking.css'

const active = (run?: SearchRun | null) => run?.status === 'queued' || run?.status === 'running'
const formats = { all: 'All', in_person: 'In person', online: 'Online' }

export function Networking() {
  const [params, setParams] = useSearchParams()
  const week = params.get('week') ?? ''
  const [filter, setFilter] = useState<Format>('all')
  const [editing, setEditing] = useState(false)
  const client = useQueryClient()
  const results = useQuery({
    queryKey: [...weekKey, week], queryFn: ({ signal }) => loadWeek(week, signal),
    refetchInterval: query => active(query.state.data?.run) ? 1500 : 15000,
  })
  const prefs = useQuery({ queryKey: settingsKey, queryFn: ({ signal }) => loadSettings(signal), enabled: editing })
  const refresh = useMutation({
    mutationFn: refreshWeek, onSuccess: () => client.invalidateQueries({ queryKey: weekKey }),
  })
  const data = results.data
  function selectWeek(monday: string) {
    refresh.reset()
    setParams(monday ? { week: monday } : {})
  }
  const events = data?.events.filter(event => matchesFormat(event, filter)) ?? []
  const days = [...new Set(events.map(event => event.agenda_date || event.date))]
  const run = data?.run
  const working = active(run)
  const failures = run?.passes.filter(pass => pass.status === 'failed') ?? []

  return <section className="network-page">
    <div className="network-heading">
      <div><h1>Networking</h1><p className="muted">Attendance target: two events per week.</p></div>
      {data && <Button variant="contained" disabled={working || refresh.isPending} onClick={() => refresh.mutate(data.week)}>
        {working ? 'Searching…' : !data.preferences_stale && (run?.status === 'partial' || run?.status === 'failed') ? 'Retry search' : 'Refresh'}
      </Button>}
    </div>
    {results.isPending && <Loading message="Loading networking events…" />}
    {results.isError && <LoadError error={messageFor(results.error, 'Could not load this week.')} retry={() => void results.refetch()} />}
    {results.isError && !data && week && <Button onClick={() => selectWeek('')}>Go to upcoming week</Button>}
    {data && <>
      <div className="network-week">
        <nav className="network-week-nav" aria-label="Networking week">
          <Button size="small" variant="outlined" aria-label="Previous week" onClick={() => selectWeek(moveDate(data.week, -7))}>‹</Button>
          <h2>{dateRange(data.week, moveDate(data.week, 6), true)}</h2>
          <Button size="small" variant="outlined" aria-label="Next week" onClick={() => selectWeek(moveDate(data.week, 7))}>›</Button>
          {data.week !== data.upcoming_week && <Button size="small" onClick={() => selectWeek('')}>Upcoming week</Button>}
        </nav>
        <div className="muted">{data.checked_at ? 'Last checked ' + dateText(data.checked_at, {
          day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
        }, data.locations[0].zone) : 'No completed search yet'}</div>
      </div>
      <section className="network-location" aria-labelledby="networking-location-title">
        <div>
          <h3 id="networking-location-title">Physical search location</h3>
          <ul>{data.locations.map(location => <li key={location.start}>
            <strong>{locationName(location)}</strong>
            <span className="muted">{dateRange(location.start, location.end)}</span>
          </li>)}</ul>
          {(data.filters.city_filter || data.filters.region_filter || data.filters.format_filter !== 'all') &&
            <p className="muted">Search filters: {[data.filters.city_filter, data.filters.region_filter,
              data.filters.format_filter !== 'all' && formats[data.filters.format_filter]].filter(Boolean).join(', ')}</p>}
        </div>
        <Button size="small" variant="outlined" onClick={() => setEditing(true)}>Edit preferences</Button>
      </section>
      {refresh.isError && <Alert severity="error">{messageFor(refresh.error, 'Could not start the search.')}</Alert>}
      {working && <div role="status" className="network-run">
        <p>{run?.status === 'queued' ? 'Search queued.' : 'Searching for events.'} {run?.passes.filter(pass => pass.status !== 'queued').length} of {run?.passes.length} searches finished.</p>
        <LinearProgress aria-label="Search in progress" />
      </div>}
      {data.stale && <Alert severity="info">{data.preferences_stale
        ? 'Preferences changed. Refresh to search using the current settings.'
        : 'Earlier results are still available while this week’s search is incomplete.'}</Alert>}
      {run?.status === 'superseded' && !data.preferences_stale && <Alert severity="info">Preferences changed during the search. Refresh to search with the current settings.</Alert>}
      {failures.length > 0 && <Alert severity="warning">
        {run?.status === 'partial' ? 'Some searches did not finish.' : 'The search did not finish.'}
        <ul className="network-notes">{failures.map((pass, index) => <li key={index}>
          {pass.scope.kind === 'online' ? 'Online search' : locationName(pass.scope)} ({dateRange(pass.scope.start, pass.scope.end)}).
          {' ' + pass.error}
        </li>)}</ul>
      </Alert>}
      <div className="network-toolbar">
        <ToggleButtonGroup exclusive size="small" value={filter} aria-label="Event format" onChange={(_, value: Format | null) => {
          if (value) setFilter(value)
        }}>
          {Object.entries(formats).map(([value, name]) => <ToggleButton key={value} value={value}>{name}</ToggleButton>)}
        </ToggleButtonGroup>
        <span className="muted" aria-live="polite">{events.length} {events.length === 1 ? 'event' : 'events'}</span>
      </div>
      {days.map(day => <section key={day} className="network-day" aria-label={day}>
        <h2><time dateTime={day}>{calendarDate(day, { weekday: 'long', day: 'numeric', month: 'short' })}</time></h2>
        <div>{events.filter(event => (event.agenda_date || event.date) === day).map(event => <EventCard key={event.id} event={event} />)}</div>
      </section>)}
      {!events.length && !working && <p className="network-empty muted">
        {!run ? 'Refresh to look for events this week.' : data.events.length ? 'No events match this format.'
          : run.status === 'success' && !data.stale ? 'No eligible events were found for this week.' : 'No results are available for this week.'}
      </p>}
      {editing && prefs.data && <PreferencesDialog settings={prefs.data} week={data.week} close={() => setEditing(false)} />}
      {editing && prefs.isPending && <Loading message="Loading networking preferences…" />}
      {editing && prefs.isError && <LoadError error={messageFor(prefs.error, 'Could not load preferences.')} retry={() => void prefs.refetch()} />}
    </>}
  </section>
}
