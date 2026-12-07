import { queryOptions } from '@tanstack/react-query'
import { workspaceKey } from '../../app/queryClient'
import { request } from '../../shared/http'
import type { CompanyData } from './types'

export const companyQuery = (id: string) => queryOptions({
  queryKey: [...workspaceKey, 'company', id],
  queryFn: ({ signal }) => request<CompanyData>('/api/companies/' + encodeURIComponent(id) + '/', { signal }),
})
