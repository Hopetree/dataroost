import { apiFetch } from './http'
import type { ClientInfo } from './types'

export function listClients(signal?: AbortSignal): Promise<{ clients: ClientInfo[] }> {
  return apiFetch<{ clients: ClientInfo[] }>('/api/admin/clients', { signal })
}

export function createClient(input: {
  name: string
  kind: ClientInfo['kind']
  collections: string[] | null
  expires_at?: string | null
}): Promise<{ client: ClientInfo; token: string }> {
  return apiFetch<{ client: ClientInfo; token: string }>('/api/admin/clients', {
    method: 'POST',
    body: input,
  })
}

export function revokeClient(id: string): Promise<{ client: ClientInfo }> {
  return apiFetch<{ client: ClientInfo }>(`/api/admin/clients/${encodeURIComponent(id)}/revoke`, {
    method: 'POST',
  })
}

export function rotateClient(id: string): Promise<{ client: ClientInfo; token: string }> {
  return apiFetch<{ client: ClientInfo; token: string }>(
    `/api/admin/clients/${encodeURIComponent(id)}/rotate`,
    { method: 'POST' },
  )
}

export function updateClientExpiry(
  id: string,
  expiresAt: string | null,
): Promise<{ client: ClientInfo }> {
  return apiFetch<{ client: ClientInfo }>(
    `/api/admin/clients/${encodeURIComponent(id)}/expiry`,
    { method: 'PATCH', body: { expires_at: expiresAt } },
  )
}

export function deleteClient(id: string): Promise<{ ok: boolean; client_id: string }> {
  return apiFetch<{ ok: boolean; client_id: string }>(
    `/api/admin/clients/${encodeURIComponent(id)}`,
    { method: 'DELETE' },
  )
}
