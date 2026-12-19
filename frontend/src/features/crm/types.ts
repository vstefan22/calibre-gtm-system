import type { Page } from '../../shared/types'

export type Value = string | number | boolean | null
export type Fields = Record<string, Value>
export const campaignStatuses = {
  in_preparation: 'In preparation',
  active: 'Active',
  paused: 'Paused',
  completed: 'Completed',
} as const
export type CampaignStatus = keyof typeof campaignStatuses
export type Campaign = { id: string; name: string; status: CampaignStatus }
export type CampaignCounts = Campaign & { criteria: string[]; active_companies: number; replies: number; open_opportunities: number }
export type Catalog = {
  campaigns: Campaign[]; experiments: { id: string; code: string; campaigns: string[] }[]
  countries: string[]; roles: string[]; prospect_statuses: string[]
  experiment_primary_metrics: string[]; opportunity_stages: string[]
  experiment_statuses: string[]; next_actions: string[]; linkedin_statuses: string[]
}
export type Prospect = Fields & {
  id: string; company: string | null; contact: string | null; company_name: string
  contact_name: string; campaign: string | null; status: string; next_action: string; next_action_date: string | null
  date_added: string | null; from_company_intake: boolean
  country_option: string; role_option: string
  linkedin: string; linkedin_status: string; test: string | null
  latest_note: string | null; latest_note_at: string | null
}
export type Event = Fields & {
  id: string; company_label: string; contact_name: string; kind: string; date: string | null; source: string
  prospect: string | null; deal: string | null
}
export type Deal = Fields & { id: string; company_label: string; stage: string }
export type Experiment = Omit<Fields, 'eligible_campaigns' | 'manual'> & {
  id: string; code: string; status: string; primary_metric: string
  eligible_campaigns: string[]; manual: Fields; historical_reference: boolean
}
export type VariantChannel = "Email" | "LinkedIn"
export type MessageVariant = {id: string; name: string; channel: VariantChannel; campaign: string | null; copy: string; assigned: number; touches: number; replies: number}
export type Detail = Prospect & {
  message_assignments: {channel: VariantChannel; variant_id: string}[]
  activity: Event[]; opportunities: Deal[]
  task_sync: Array<{id: string; state: string; remote_id: string | null; outcome: string}>
  personalization_sync: Array<{id: string; state: string; attempts: number}>
}
export type DealDetail = Deal & { history: Event[]; next_actions: {next_action: string; next_action_date: string | null}[] }
export type ExperimentDetail = Experiment & {
  eligible: number | null; supported: boolean; is_rate: boolean
  arms: Record<'A' | 'B', {assigned: number; exposed: number; mature: number | null; converted: number | null;
    rate: number | null; cohort: {company: string; variant: string; exposed: string | null; cutoff: string | null; reason: string}[]}>
}
export type List<T> = { rows: T[]; page: Page }
export type Section = {code: string; title: string; rows: Fields[]}
export type Report = {
  tabs: Record<string, Record<string, number>>; snapshot: string; dry_run: boolean; replay?: boolean; scheduled?: string
  issues: {gid: string; row: number; message: string}[]
}
export type Personalization = { status: string; reason?: string; preview_token?: string; field?: string; contact_id?: string; already_synced?: boolean }
