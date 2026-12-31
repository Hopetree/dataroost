import { apiFetch } from './http'
import type {
  CollectionExportFormat,
  CollectionImportResult,
  CollectionInfo,
  CollectionMode,
  CollectionStats,
} from './types'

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

export function collectionExportUrl(
  name: string,
  format: CollectionExportFormat,
): string {
  return `/api/admin/collections/${encodeURIComponent(name)}/export?format=${format}`
}

export function importCollection(input: {
  name: string
  file: File
  format: CollectionExportFormat
  create: boolean
}): Promise<CollectionImportResult> {
  const contentType =
    input.file.type ||
    (input.format === 'ndjson' ? 'application/x-ndjson' : 'application/json')
  return apiFetch<CollectionImportResult>(
    `/api/admin/collections/${encodeURIComponent(input.name)}/import`,
    {
      method: 'POST',
      query: { format: input.format, create: input.create ? 'true' : 'false' },
      rawBody: input.file,
      contentType,
    },
  )
}
