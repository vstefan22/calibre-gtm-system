export type OperationsData = {
  coverage: { feed: string; observed_at: string }[]
  uncertain: ExternalAction[]
  paused: ExternalAction[]
  offer_totals: { label: string; count: number }[]
}
export type ExternalAction = { id: string; company: string; operation: string; state_label: string }
