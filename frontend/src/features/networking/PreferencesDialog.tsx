import { Alert, Button, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Stack, TextField } from '@mui/material'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { messageFor } from '../../shared/http'
import { countries, removeTravel, saveSettings, saveTravel, settingsKey, weekKey, zones } from './api'
import type { Country, Format, Settings, Travel } from './api'
import { dateRange, locationName } from './format'

const countryOptions = Object.entries(countries).map(([key, name]) => <MenuItem key={key} value={key}>{name}</MenuItem>)
const lines = (text: string) => text.split('\n').map(line => line.trim()).filter(Boolean)

export function PreferencesDialog({ settings, week, close }: { settings: Settings; week: string; close: () => void }) {
  const client = useQueryClient()
  const { travel, ...preferences } = settings
  const [values, setValues] = useState(preferences)
  const [terms, setTerms] = useState(values.terms.join('\n'))
  const [markets, setMarkets] = useState(values.markets.join('\n'))
  const [organizers, setOrganizers] = useState(values.organizers.join('\n'))
  const [period, setPeriod] = useState<Travel | null>(null)
  function invalidate() {
    void client.invalidateQueries({ queryKey: settingsKey })
    void client.invalidateQueries({ queryKey: weekKey })
  }
  const save = useMutation({ mutationFn: saveSettings, onSuccess: () => { invalidate(); close() } })
  const add = useMutation({ mutationFn: saveTravel, onSuccess: () => { invalidate(); setPeriod(null) } })
  const remove = useMutation({ mutationFn: removeTravel, onSuccess: () => { invalidate(); setPeriod(null) } })
  const busy = save.isPending || add.isPending || remove.isPending
  const error = save.error || add.error || remove.error
  return <Dialog open onClose={busy ? undefined : close} fullWidth maxWidth="sm" aria-labelledby="networking-settings-title">
    <DialogTitle id="networking-settings-title">Networking preferences</DialogTitle>
    <DialogContent dividers>
      <Stack spacing={2} component="form" id="networking-preferences" onSubmit={event => {
        event.preventDefault()
        save.mutate({ ...values, terms: lines(terms), markets: lines(markets), organizers: lines(organizers) })
      }}>
        <TextField select label="Default country" value={values.country} onChange={event => {
          const country = event.target.value as Country
          setValues({ ...values, country, zone: zones[country] })
        }}>{countryOptions}</TextField>
        <TextField label="Base city (optional)" value={values.city} placeholder={values.country === 'NL' ? 'Maastricht' : 'Banja Luka'}
          onChange={event => setValues({ ...values, city: event.target.value })} helperText="Guides search across the country." />
        <TextField required label="Time zone" value={values.zone} onChange={event => setValues({ ...values, zone: event.target.value })} />
        <TextField label="Limit in-person search to a city" value={values.city_filter} onChange={event => setValues({ ...values, city_filter: event.target.value })} />
        <TextField label="Limit in-person search to a region" value={values.region_filter} onChange={event => setValues({ ...values, region_filter: event.target.value })} />
        <TextField select label="Discovery format preference" value={values.format_filter}
          onChange={event => setValues({ ...values, format_filter: event.target.value as Format })}>
          <MenuItem value="all">All formats</MenuItem><MenuItem value="in_person">In person</MenuItem><MenuItem value="online">Online</MenuItem>
        </TextField>
        <TextField multiline label="Search terms" value={terms} onChange={event => setTerms(event.target.value)} helperText="One per line. Business networking and founder meetups are included by default." />
        <TextField multiline label="Online markets" value={markets} onChange={event => setMarkets(event.target.value)} helperText="One market per line. These guide online searches. In-person searches use your location and travel dates." />
        <TextField multiline label="Preferred organizer URLs" value={organizers} onChange={event => setOrganizers(event.target.value)} helperText="One public URL per line." />
        <FormControlLabel label="Automatically search on Sunday" control={<Checkbox checked={values.auto_refresh}
          onChange={event => setValues({ ...values, auto_refresh: event.target.checked })} />} />
        {values.auto_refresh && <TextField select label="Sunday refresh time" value={values.refresh_hour}
          onChange={event => setValues({ ...values, refresh_hour: Number(event.target.value) })}>
          {Array.from({ length: 24 }, (_, hour) => <MenuItem key={hour} value={hour}>{String(hour).padStart(2, '0')}:00 local time</MenuItem>)}
        </TextField>}
      </Stack>
      <section className="network-travel" aria-labelledby="network-travel-heading">
        <h3 id="network-travel-heading">Travel periods</h3>
        {travel.length === 0 && <p className="muted">No travel periods set.</p>}
        {travel.map(row => <div className="network-travel-row" key={row.id}>
          <div>{dateRange(row.start, row.end, true)}<div className="muted">{locationName(row)}</div></div>
          <Button size="small" onClick={() => { add.reset(); remove.reset(); setPeriod(row) }}>Edit</Button>
        </div>)}
        {!period && <Button onClick={() => {
          add.reset()
          remove.reset()
          setPeriod({ start: week, end: week, country: values.country, city: '', zone: values.zone, uncertain: false })
        }}>Add travel period</Button>}
        {period && <Stack spacing={2} component="form" onSubmit={event => { event.preventDefault(); add.mutate(period) }}>
          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2}>
            <TextField type="date" label="Start date" required value={period.start} slotProps={{ inputLabel: { shrink: true } }}
              onChange={event => setPeriod({ ...period, start: event.target.value })} />
            <TextField type="date" label="End date" required value={period.end} slotProps={{ inputLabel: { shrink: true } }}
              onChange={event => setPeriod({ ...period, end: event.target.value })} />
          </Stack>
          <TextField select label="Travel country" value={period.country} onChange={event => {
            const country = event.target.value as Country
            setPeriod({ ...period, country, zone: zones[country] })
          }}>{countryOptions}</TextField>
          <TextField label="Travel city (optional)" value={period.city} onChange={event => setPeriod({ ...period, city: event.target.value })} />
          <TextField required label="Travel time zone" value={period.zone} onChange={event => setPeriod({ ...period, zone: event.target.value })} />
          <FormControlLabel label="Location uncertain. Search online only for these dates." control={<Checkbox checked={period.uncertain}
            onChange={event => setPeriod({ ...period, uncertain: event.target.checked })} />} />
          <Stack direction="row" gap={1} flexWrap="wrap">
            <Button type="submit" variant="outlined" disabled={busy}>Save travel period</Button>
            <Button disabled={busy} onClick={() => setPeriod(null)}>Cancel edit</Button>
            {period.id && <Button color="error" disabled={busy} onClick={() => remove.mutate(period.id!)}>Remove period</Button>}
          </Stack>
        </Stack>}
      </section>
      {error && <Alert severity="error" sx={{ mt: 2 }}>{messageFor(error, 'Could not save your changes.')}</Alert>}
    </DialogContent>
    <DialogActions>
      <Button onClick={close} disabled={busy}>Close</Button>
      <Button type="submit" form="networking-preferences" variant="contained" disabled={busy}>Save preferences</Button>
    </DialogActions>
  </Dialog>
}
