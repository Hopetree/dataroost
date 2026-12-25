import { apiFetch } from './http'
import type {
  JsonValue,
  RecordItem,
  RecordListResponse,
  VersionDetail,
  VersionMeta,
  WriteResult,
} from './types'

export type DeletedFilter = 'exclude' | 'include' | 'only'

export interface RecordListParams {
  offset: number
  limit: number
  q?: string
  deleted: DeletedFilter
}

function basePath(name: string, id: string): string {
  return `/api/admin/collections/${encodeURIComponent(name)}/records/${encodeURIComponent(id)}`
}

export function listRecords(
  name: string,
  params: RecordListParams,
  signal?: AbortSignal,
): Promise<RecordListResponse> {
  return apiFetch<RecordListResponse>(
    `/api/admin/collections/${encodeURIComponent(name)}/records`,
    {
      query: {
        offset: params.offset,
        limit: params.limit,
        q: params.q || undefined,
        deleted: params.deleted,
      },
      signal,
    },
  )
}

export function getRecord(name: string, id: string, signal?: AbortSignal): Promise<{ record: RecordItem }> {
  return apiFetch<{ record: RecordItem }>(basePath(name, id), { signal })
}

export function putRecord(
  name: string,
  id: string,
  input: { base_rev: number; payload: JsonValue; mutation_id: string },
): Promise<WriteResult> {
  return apiFetch<WriteResult>(basePath(name, id), {
    method: 'PUT',
    body: input,
  })
}

export function deleteRecord(
  name: string,
  id: string,
  input: { base_rev: number; mutation_id: string },
): Promise<WriteResult> {
  return apiFetch<WriteResult>(`${basePath(name, id)}/delete`, {
    method: 'POST',
    body: input,
  })
}

export function listVersions(
  name: string,
  id: string,
  params: { before_rev?: number; limit?: number },
  signal?: AbortSignal,
): Promise<{ items: VersionMeta[]; has_more: boolean }> {
  return apiFetch<{ items: VersionMeta[]; has_more: boolean }>(`${basePath(name, id)}/versions`, {
    query: { before_rev: params.before_rev, limit: params.limit },
    signal,
  })
}

export function getVersion(
  name: string,
  id: string,
  rev: number,
  signal?: AbortSignal,
): Promise<{ version: VersionDetail }> {
  return apiFetch<{ version: VersionDetail }>(`${basePath(name, id)}/versions/${rev}`, {
    signal,
  })
}

export function restoreVersion(
  name: string,
  id: string,
  input: { version_rev: number; base_rev: number; mutation_id: string },
): Promise<WriteResult> {
  return apiFetch<WriteResult>(`${basePath(name, id)}/restore`, {
    method: 'POST',
    body: input,
  })
}
