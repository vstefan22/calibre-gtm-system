import { queryOptions } from '@tanstack/react-query'
import { workspaceKey } from '../../app/queryClient'
import { request } from '../../shared/http'
import type { PipelineData } from './types'

export const pipelineQuery = (search: string) => queryOptions({
  queryKey: [...workspaceKey, 'pipeline', search],
  queryFn: ({ signal }) => request<PipelineData>('/api/pipeline/' + search, { signal }),
})
