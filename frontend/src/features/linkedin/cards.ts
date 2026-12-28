export type Profile = {
  id: string; voice_id: string; version: number; display_name: string; handle: string
  avatar: string | null; auto_generate: boolean
}
export type Suggestion = {quote: string; quote_source: 'local' | 'writer' | 'full' | 'custom'}
export const labels = {pending: 'Generating', failed: 'Failed', needs_input: 'Needs quote', ready: 'Preview ready', attached: 'Attached'}
export type Card = Suggestion & {
  id: string; profile_id: string; name: string; handle: string; status: keyof typeof labels
  applied: boolean; stale: boolean; preview_url: string | null; download_url: string | null
}
export type Cards = {revision_id: string; suggestions: Suggestion[]; attached: Card | null; previews: Card[]; history: Card[]}

export const wordCount = (text: string) => text.trim().split(/\s+/).filter(Boolean).length
export function matches(card: Card | undefined, profile: Profile | undefined, quote: string) {
  return Boolean(card?.preview_url && !card.stale && card.status === 'ready' && profile && card.profile_id === profile.id &&
    card.name === profile.display_name && card.handle === profile.handle && card.quote === quote)
}
