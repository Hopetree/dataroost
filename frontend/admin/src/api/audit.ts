import { apiFetch } from './http'
import type { AuditListResponse } from './types'

export interface AuditQuery {
  limit?: number
  before_seq?: number | null
  collection?: string
  op?: AuditListResponse['items'][number]['op'] | ''
  actor?: string
}

export function listAuditEntries(
  params: AuditQuery = {},
  signal?: AbortSignal,
): Promise<AuditListResponse> {
  return apiFetch<AuditListResponse>('/api/admin/audit', {
    query: {
      limit: params.limit,
      before_seq: params.before_seq ?? undefined,
      collection: params.collection || undefined,
      op: params.op || undefined,
      actor: params.actor || undefined,
    },
    signal,
  })
}
