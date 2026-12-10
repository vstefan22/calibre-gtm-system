import { request } from '../../shared/http'

export type Country = 'NL' | 'BA'
export type Format = 'all' | 'in_person' | 'online'
export const countries = { NL: 'Netherlands', BA: 'Bosnia and Herzegovina' }
export const zones = { NL: 'Europe/Amsterdam', BA: 'Europe/Sarajevo' }
export type Travel = { id?: number; start: string; end: string; country: Country; city: string; zone: string; uncertain: boolean }
export type Preferences = {
  country: Country; city: string; zone: string; terms: string[]; markets: string[]; organizers: string[];
  city_filter: string; region_filter: string; format_filter: Format; refresh_hour: number; auto_refresh: boolean
}
export type Settings = Preferences & { travel: Travel[] }
export type Location = Omit<Travel, 'id'>
type Scope = { kind: 'online'; start: string; end: string } | (Location & { kind: 'physical' })
export type SearchRun = {
  id: string; status: 'queued' | 'running' | 'success' | 'partial' | 'failed' | 'superseded';
  provider: 'fixture' | 'openai';
  passes: { scope: Scope; status: 'queued' | 'success' | 'failed'; error: string }[];
}
export type NetworkingEvent = {
  id: string; title: string; organizer: string; date: string; agenda_date?: string; time: string; zone: string; instant: string | null;
  published_time?: string; published_zone?: string;
  display_zone: string; in_person_eligible: boolean; date_conflict?: string[]; format: 'in_person' | 'online' | 'hybrid'; remote_public: boolean; stale: boolean;
  country: Country | ''; city: string; region: string; venue: string; language: string; price: string;
  currency: string; description: string; registration_url: string; availability: string; notes: string[];
  sources: { url: string; organizer: boolean; opened: boolean; extract: string; checked_at: string; fixture: boolean }[];
}
export type Week = {
  week: string; upcoming_week: string; locations: Location[]; checked_at: string | null; stale: boolean; preferences_stale: boolean;
  filters: Pick<Preferences, 'city_filter' | 'region_filter' | 'format_filter'>;
  run: SearchRun | null; events: NetworkingEvent[];
}

const base = '/api/networking/'
export const settingsKey = ['networking', 'settings'] as const
export const weekKey = ['networking', 'week'] as const
export const loadSettings = (signal: AbortSignal) => request<Settings>(base + 'settings/', { signal })
export const saveSettings = (data: Preferences) => request<Settings, Preferences>(base + 'settings/', { method: 'POST', data })
export const loadWeek = (week: string, signal: AbortSignal) =>
  request<Week>(base + 'week/' + (week ? '?' + new URLSearchParams({ week }) : ''), { signal })
export const refreshWeek = (week: string) =>
  request<SearchRun, { week: string }>(base + 'refresh/', { method: 'POST', data: { week } })
export const saveTravel = ({ id, ...data }: Travel) =>
  request<Travel, Omit<Travel, 'id'>>(base + 'travel/' + (id ? id + '/' : ''), { method: 'POST', data })
export const removeTravel = (id: number) => request<void>(base + 'travel/' + id + '/', { method: 'DELETE' })
