import { create } from 'zustand'

type Notice = { severity: 'success' | 'warning' | 'error'; message: string }

type WorkUi = {
  pending: Partial<Record<string, true>>
  notice: Notice | null
  begin: (itemId: string) => boolean
  finish: (itemId: string, notice: Notice | null) => void
  dismiss: () => void
}

// Pending locks and feedback belong to the operator session even when a row unmounts.
export const useWorkUi = create<WorkUi>((set, get) => ({
  pending: {},
  notice: null,
  begin(itemId) {
    if (get().pending[itemId]) return false
    set(state => ({ pending: { ...state.pending, [itemId]: true }, notice: null }))
    return true
  },
  finish(itemId, notice) {
    set(state => {
      const pending = { ...state.pending }
      delete pending[itemId]
      const outstandingFailure = state.notice && state.notice.severity !== 'success'
      return { pending, notice: notice?.severity === 'success' && outstandingFailure ? state.notice : (notice ?? state.notice) }
    })
  },
  dismiss: () => set({ notice: null }),
}))
