import { queryOptions } from '@tanstack/react-query'
import { workspaceKey } from '../../app/queryClient'
import { request } from '../../shared/http'
import type { OperationsData } from './types'

export const operationsQuery = queryOptions({
  queryKey: [...workspaceKey, 'operations'],
  queryFn: ({ signal }) => request<OperationsData>('/api/operations/', { signal }),
})
