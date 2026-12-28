import { useMutation, useQueryClient } from '@tanstack/react-query'
import { request } from '../../shared/http'

export const offers = { fit: 'Free Fit Check', prebuilt: 'Prebuilt SaaS Shortlist', drupal: 'Drupal 7 migration',
  adobe: 'Adobe Commerce migration', rescue: 'Software Rescue' }
export const categories = { decision: 'Decision guide', engineering: 'Engineering guide', industry: 'Industry guide' }
export const statuses = { brief: 'Brief', drafting: 'Drafting', checking: 'Fact-checking', needs_input: 'Needs input',
  review: 'Ready for review', approved: 'Approved', ready: 'Ready to export', live: 'Recorded live', rechecks: 'Recheck due' }
export const stages: Record<string, string> = { mine: 'Topic discovery', write: 'Writing', check: 'Fact-checking' }
export const destinations = {...offers, contact: 'Contact Calibre', resources: 'Related guides'}
export const suitability = { professional: 'Professional', personal: 'Personal', unknown: 'Needs review' }

export type Brief = {
  id: string; version: number; title: string; reader: string; question: string; takeaway: string
  category: keyof typeof categories; offer: keyof typeof offers | ''; offer_stage: string; artifact: string
  research_leads: string[]; founder_inputs: string[]; source_ids: string[]; suitability: keyof typeof suitability
  overlap_id: string | null; linkedin_id: string | null
}
export type Run = {
  id: string; stage: string; status: string; provider: string; model: string; error: string
  attempts: number; result_article: string | null
}
export type Source = {
  id: string; kind: string; title: string; url: string; excerpt: string; locator: string; provenance: string
  suitability: string; access: string; permission: string; checked_on: string | null; expires_on: string | null
  filename: string; alt: string; fixture: boolean; superseded: boolean; download: string
}
export type Live = {id: string; url: string; number: number}
export type ArticleSummary = {
  id: string; title: string; state: keyof typeof statuses; brief: Brief; reason: string; fixture: boolean
  current_id: string | null; live: Live | null; ready: boolean; review_export: boolean; rechecks: string[]; run: Run | null
}
export type Copy = {
  title: string; summary: string; description: string; slug: string; body: string; byline: string; reviewer: string
  cta: string; cta_key: string; links: string[]; assets: string[]; claim_candidates: string[]
}
export type Claim = {
  id: string; wording: string; locator: string; kind: string; finding: string; rationale: string; context: string; evidence_excerpt: string
  source: Source | null; calculation: {operation: string; inputs: string[]; total: string; assumptions: string} | null
  recheck_on: string | null
}
export type Check = {id: string; cleared: boolean; reasons: string[]; created_at: string; checked_on: string | null; claims: Claim[]}
export type Revision = {
  style?: import('../../shared/WritingStyles').Snapshot | null; instructions?: string|string[]
  id: string; number: number; copy: Copy; created_at: string; fixture: boolean; voice_version: number; sources: Source[]
  previous_copy: Copy | null; checks: Check[]; approval: {id: string; created_at: string; actor_id: string} | null
}
export type Measurement = {
  id: string; observed_on: string; metrics: Record<string, number>; attribution: string; evidence: string; notes: string
}
export type Publication = Live & {
  revision: string; export_id: string; published_at: string; checklist: Record<string, string | boolean>
  offer: keyof typeof offers | ''; cta: string; destination: string; measurements: Measurement[]
}
export type Article = ArticleSummary & {
  revision: Revision | null; revisions: Pick<Revision, 'id' | 'number' | 'created_at' | 'fixture'>[]
  publications: Publication[]; feedback: {id: string; kind: string; text: string; created_at: string}[]
  review_issues: string[]; production_issues: string[]; destinations: Record<string, Destination>; runs: Run[]
}
export type Destination = {url: string; checked: boolean; checked_on?: string; rechecked?: boolean}
export type Settings = {
  version: number; site_ready: boolean; site_host: string; scheduling: boolean; cadence_days: number
  launch_batch: number; destinations: Record<string, Destination>; source_ids: string[]
  voice_version: number; samples: string[]; guidance: string; provider: string
}
export type Queue = {settings: Settings; articles: ArticleSummary[]; discovery: Run[]}
export type LinkedInBrief = {id: string; angle: string; reader: string; takeaway: string}

export const inProgress = (run: Run | null) => run?.status === 'queued' || run?.status === 'running'
export const label = (value: string) => value.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase())
export const lines = (value: string) => value.split('\n').map(line => line.trim()).filter(Boolean)
export const blogApi = '/api/blog/'
export const getBlog = <Result,>(path = '') => request<Result>(blogApi + path)
export const articlePath = (id: string) => `articles/${id}/`

export function useBlogWrite<Result = unknown>(path: string, success?: (data: Result) => void) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (data: object) => request<Result, object>(blogApi + path, {method: 'POST', data}),
    onSuccess: data => {
      void client.invalidateQueries({queryKey: ['blog']})
      success?.(data)
    },
  })
}
