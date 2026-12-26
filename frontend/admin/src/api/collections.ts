import { apiFetch } from './http'
import type { CollectionInfo, CollectionMode, CollectionStats } from './types'

export function listCollections(signal?: AbortSignal): Promise<{ collections: CollectionStats[] }> {
  return apiFetch<{ collections: CollectionStats[] }>('/api/admin/collections', { signal })
}

export function createCollection(input: {
  name: string
  mode: CollectionMode
  schema_version: number
}): Promise<{ collection: CollectionInfo }> {
  return apiFetch<{ collection: CollectionInfo }>('/api/admin/collections', {
    method: 'POST',
    body: input,
  })
}

export function updateSchemaVersion(
  name: string,
  schemaVersion: number,
): Promise<{ collection: CollectionInfo }> {
  return apiFetch<{ collection: CollectionInfo }>(
    `/api/admin/collections/${encodeURIComponent(name)}`,
    {
      method: 'PATCH',
      body: { schema_version: schemaVersion },
    },
  )
}

export function deleteCollection(
  name: string,
): Promise<{ ok: boolean; collection: string }> {
  return apiFetch<{ ok: boolean; collection: string }>(
    `/api/admin/collections/${encodeURIComponent(name)}`,
    { method: 'DELETE' },
  )
}
