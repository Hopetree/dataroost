export type JsonValue =
  | null
  | boolean
  | number
  | string
  | JsonValue[]
  | { [key: string]: JsonValue }

export type CollectionMode = 'kv' | 'doc'

export interface ServerLimits {
  max_payload_bytes?: number
  max_request_bytes?: number
  max_batch_items?: number
  pull_page_size?: number
  pull_page_size_max?: number
  json_max_depth?: number
}

export interface ServerMeta {
  protocol_version: number
  server_version: string
  head: number
  tombstone_watermark?: number
  limits?: ServerLimits
}

export interface ServerCollection {
  name: string
  mode: CollectionMode
  schema_version: number
  created_at: string
  updated_at: string
}

export interface ServerRecord {
  collection: string
  id: string
  payload: JsonValue
  rev: number
  seq: number
  deleted: boolean
  updated_at: string
  updated_by: string
}

export interface ChangesResponse {
  collection: string
  mode: CollectionMode
  since: number
  until: number
  next_since: number
  head: number
  has_more: boolean
  resync_required: boolean
  tombstone_watermark?: number
  records: ServerRecord[]
}

export type MutationOp = 'put' | 'delete'

export type MutationStatus =
  | 'applied'
  | 'superseded'
  | 'conflict'
  | 'deleted_conflict'
  | 'noop'
  | 'error'

export interface MutationErrorInfo {
  code: string
  message: string
  details?: Record<string, unknown>
  retryable?: boolean
}

export interface MutationResult {
  mutation_id: string
  status: MutationStatus
  replayed: boolean
  collection: string | null
  id: string | null
  rev?: number | null
  seq?: number | null
  record?: ServerRecord | null
  error?: MutationErrorInfo
}

/**
 * Local record metadata stored by the SDK. While `pending` is true the payload
 * and deleted flag reflect the latest local intent and have not been confirmed
 * by the server yet; `rev`/`seq` still track the last known server state.
 */
export interface LocalRecord {
  collection: string
  id: string
  payload: JsonValue
  deleted: boolean
  rev: number
  seq: number
  updated_at: string
  updated_by: string
  pending?: boolean
  failed?: boolean
  updated_locally_at?: string
}

export interface OutboxMutation {
  mutation_id: string
  collection: string
  id: string
  op: MutationOp
  base_rev: number
  payload?: JsonValue
  created_at: string
  local_edit_seq: number
  failed?: boolean
}

export interface Cursor {
  since: number
  initialized: boolean
}

export interface ClientMetaState {
  editSeq: number
}

export interface ClientState {
  version: number
  records: Record<string, LocalRecord>
  outbox: OutboxMutation[]
  cursors: Record<string, Cursor>
  meta: ClientMetaState
}

/**
 * Minimal storage contract. `read` loads the entire client state (or null for
 * a fresh client) and `write` atomically replaces it (single IndexedDB
 * transaction, single localStorage/chrome.storage key, ...).
 */
export interface StorageAdapter {
  readonly name: string
  read(): Promise<ClientState | null>
  write(state: ClientState): Promise<void>
}

export interface DataroostClientOptions {
  /** Base URL of the dataroost server; empty string means same origin. */
  baseUrl?: string
  /** One of the `dr_...` client tokens. */
  token: string
  /** Storage adapter instance (see adapters.*). */
  storage: StorageAdapter
  /** Collections this client is allowed to use, e.g. `{ 'todo.tasks': 'doc' }`. */
  collections: Record<string, CollectionMode>
  /** Optional fetch implementation (defaults to globalThis.fetch). */
  fetch?: typeof fetch
  /** Per-request timeout in milliseconds (default 15000). */
  requestTimeoutMs?: number
  /** Transport retries for network errors / 429 / 5xx (default 2). */
  maxRetries?: number
  /** Base delay for exponential backoff in milliseconds (default 300). */
  retryBaseDelayMs?: number
}

export type SyncEvent =
  | {
      type: 'synced'
      collection: string
      pulled: number
      pushed: number
      conflicts: number
      resynced: boolean
      at: string
    }
  | {
      type: 'conflict'
      collection: string
      id: string
      status: 'conflict' | 'deleted_conflict'
      serverRecord: ServerRecord | null
      localPayload?: JsonValue
      conflictId?: string
      at: string
    }
  | {
      type: 'error'
      collection?: string
      error: import('./errors').DataroostError
      at: string
    }
  | {
      type: 'local-change'
      collection: string
      id?: string
      at: string
    }

export type SyncListener = (event: SyncEvent) => void

export interface CollectionStats {
  collection: string
  mode: CollectionMode
  initialized: boolean
  cursorSince: number
  recordCount: number
  tombstoneCount: number
  pendingCount: number
  failedCount: number
  lastSyncedAt: string | null
}

export interface SyncSummary {
  collections: Record<
    string,
    {
      pulled: number
      pushed: number
      conflicts: number
      resynced: boolean
    }
  >
}

export interface InitializeSummary {
  collection: string
  strategy: 'merge' | 'server-wins'
  alreadyInitialized: boolean
  pulled: number
  pushed: number
  conflicts: number
  localOnlyUploaded: number
  conflictCopies: number
}
