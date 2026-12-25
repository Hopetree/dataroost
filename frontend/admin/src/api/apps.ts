import { apiFetch } from './http'
import type { HostedAppListResponse } from './types'

export function listHostedApps(signal?: AbortSignal): Promise<HostedAppListResponse> {
  return apiFetch<HostedAppListResponse>('/api/admin/apps', { signal })
}
