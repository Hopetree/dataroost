import { apiFetch } from './http'
import type {
  HostedAppInfo,
  HostedAppListResponse,
  HostedAppMetadata,
} from './types'

export function listHostedApps(signal?: AbortSignal): Promise<HostedAppListResponse> {
  return apiFetch<HostedAppListResponse>('/api/admin/apps', { signal })
}

export function saveHostedAppMetadata(
  name: string,
  metadata: HostedAppMetadata,
): Promise<{ app: HostedAppInfo }> {
  return apiFetch<{ app: HostedAppInfo }>(
    `/api/admin/apps/${encodeURIComponent(name)}/metadata`,
    { method: 'PUT', body: metadata },
  )
}

export function createHostedApp(input: {
  name: string
  file: File
}): Promise<{ app: HostedAppInfo }> {
  return apiFetch<{ app: HostedAppInfo }>('/api/admin/apps', {
    method: 'POST',
    query: { name: input.name, filename: input.file.name },
    rawBody: input.file,
    contentType: input.file.type || 'application/octet-stream',
  })
}

export function updateHostedApp(input: {
  name: string
  file: File
  overwriteMetadata: boolean
}): Promise<{ app: HostedAppInfo }> {
  return apiFetch<{ app: HostedAppInfo }>(
    `/api/admin/apps/${encodeURIComponent(input.name)}`,
    {
      method: 'PUT',
      query: {
        filename: input.file.name,
        overwrite_metadata: input.overwriteMetadata ? 'true' : 'false',
      },
      rawBody: input.file,
      contentType: input.file.type || 'application/octet-stream',
    },
  )
}
