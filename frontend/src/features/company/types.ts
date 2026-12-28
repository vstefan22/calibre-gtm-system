import type { Touch } from '../../shared/types'

export type CompanyData = {
  id: string; name: string; domain: string; country: string; offer: string | null; readiness: string
  routing: string
  rescue?: {id: string; name: string; status: string}[]
  roster: { id: string; name: string; rank: number; role: string; ended_at: string | null; verified_at: string }[]
  screens: {
    id: string; reason: string; version: string; current: boolean; observed_at: string
    drupal_property?: string | null; excerpt: string; url: string; source: string; source_key: string
    offers: { code: string; label: string; status: string; checks: { code: string; label: string; status: string }[] }[]
  }[]
  events: Touch[]
}
