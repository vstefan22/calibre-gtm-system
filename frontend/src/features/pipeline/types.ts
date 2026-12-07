import type { Page } from '../../shared/types'

export type CompanySummary = {
  id: string; name: string; domain: string; country: string; offer: string | null; readiness: string
}
export type PipelineData = { companies: CompanySummary[]; page: Page; term: string }
