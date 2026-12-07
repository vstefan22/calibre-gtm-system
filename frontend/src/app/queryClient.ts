import { QueryClient } from '@tanstack/react-query'

export const sessionKey = ['session'] as const
export const workspaceKey = ['workspace'] as const
export const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
})
