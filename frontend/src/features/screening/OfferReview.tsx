import { useMutation, useQueryClient } from '@tanstack/react-query'
import { workspaceKey } from '../../app/queryClient'
import { messageFor, request } from '../../shared/http'

export const offerNames: Record<string, string> = { fit: 'Free Fit Check', prebuilt: 'Prebuilt' }

type Props = {
  name: string
  decisionId?: string | null
  routeId?: string
  version?: number | null
  proposedOffer?: string
  onSaved: (notice: string) => void
  onCancel?: () => void
}

export function OfferReview({ name, decisionId, routeId, version, proposedOffer, onSaved, onCancel }: Props) {
  const client = useQueryClient()
  const review = useMutation({
    mutationFn: ({ choice, evidence }: { choice: string; evidence: string }) => {
      const path = decisionId ? 'decisions/' + decisionId + '/review/' : 'manual-review/' + routeId + '/decision/'
      return request<{ assigned_offer: string | null }, object>('/api/saas-intake/' + path, {
        method: 'POST',
        data: {
          decision: choice === 'disqualify' ? 'disqualify' : 'qualify',
          offer: choice === 'disqualify' ? undefined : choice,
          evidence: evidence || undefined,
          ...(decisionId && { version, key: crypto.randomUUID() }),
        },
      })
    },
    onSuccess: ({ assigned_offer }) => {
      onSaved(assigned_offer ? name + ' added to ' + offerNames[assigned_offer] + ' in CRM.' : name + ' disqualified.')
      void client.invalidateQueries({ queryKey: [...workspaceKey, 'crm'] })
      void client.invalidateQueries({ queryKey: ['company-intake'] })
    },
  })
  return <form onSubmit={event => {
    event.preventDefault()
    const button = (event.nativeEvent as SubmitEvent).submitter
    if (!(button instanceof HTMLButtonElement)) return
    const evidence = String(new FormData(event.currentTarget).get('evidence') || '').trim()
    review.mutate({ choice: button.value, evidence })
  }}>
    <strong>{name}</strong>
    <p>Choose the offer you verified. This sets the opening offer in CRM and preserves the original TheirStack result.</p>
    <div>Free Fit Check requires Salesforce Sales Cloud, 51–500 employees and at least 50 in Sales.</div>
    <div>Prebuilt requires Monday.com and 300–1,000 employees.</div>
    <label>Evidence and source
      <textarea name="evidence" required minLength={12} maxLength={1000} rows={3}
        placeholder="Include the technology and any missing headcount facts you verified."
        style={{display:'block', width:'min(100%, 60ch)', marginBlock:'8px'}}/>
    </label>
    {!decisionId && <p>Evidence is required only when changing the proposed offer.</p>}
    <div className="filters">
      {Object.entries(offerNames).map(([id, label]) =>
        <button key={id} type="submit" value={id} disabled={review.isPending}
          formNoValidate={!decisionId && proposedOffer === id}>Qualify for {label}</button>)}
      <button type="submit" value="disqualify" disabled={review.isPending} formNoValidate={!decisionId}>Disqualify</button>
      {onCancel && <button type="button" disabled={review.isPending} onClick={onCancel}>Cancel</button>}
    </div>
    {review.error && <p role="alert">{messageFor(review.error, 'Could not save the manual decision.')}</p>}
  </form>
}
