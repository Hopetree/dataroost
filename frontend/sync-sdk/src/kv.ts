import { createClient, type CollectionHandle, type DataroostClient } from './engine'
import { DataroostError } from './errors'
import { encodeKvKey, isEncodedKvId } from './state'
import type {
  CollectionStats,
  InitializeSummary,
  JsonValue,
  StorageAdapter,
  SyncListener,
} from './types'

const WRAP_KEY = '$dr_key'
const WRAP_VALUE = 'value'
const COLLECTION_NAME_RE = /^[a-z0-9][a-z0-9._-]{0,63}$/

export interface SyncedStorageOptions {
  /** KV mode collection name, e.g. `ext.page-scroll.settings`. */
  collection: string
  /** Storage adapter for SDK state. */
  storage: StorageAdapter
  /** Initial key/value pairs applied only when the local collection is empty. */
  initial?: Record<string, string>
  baseUrl?: string
  token: string
  fetch?: typeof fetch
  requestTimeoutMs?: number
  maxRetries?: number
  retryBaseDelayMs?: number
}

export interface SyncedStorage {
  readonly client: DataroostClient
  readonly handle: CollectionHandle
  readonly collection: string
  getItem(key: string): Promise<string | null>
  setItem(key: string, value: string): Promise<void>
  removeItem(key: string): Promise<void>
  keys(): Promise<string[]>
  entries(): Promise<Record<string, string>>
  clear(): Promise<void>
  sync(): Promise<{
    pulled: number
    pushed: number
    conflicts: number
    resynced: boolean
  }>
  initialize(options?: { strategy?: 'merge' | 'server-wins' }): Promise<InitializeSummary>
  subscribe(listener: SyncListener): () => void
  stats(): Promise<CollectionStats>
}

function isWrapObject(value: JsonValue): value is { [WRAP_KEY]: string; [WRAP_VALUE]: JsonValue } {
  return (
    typeof value === 'object' &&
    value !== null &&
    !Array.isArray(value) &&
    typeof (value as Record<string, JsonValue>)[WRAP_KEY] === 'string' &&
    WRAP_VALUE in (value as Record<string, JsonValue>)
  )
}

function encodeValue(key: string, value: string): { id: string; payload: JsonValue } {
  const encoded = encodeKvKey(key)
  if (encoded.wrapped) {
    return { id: encoded.id, payload: { [WRAP_KEY]: key, [WRAP_VALUE]: value } }
  }
  return { id: encoded.id, payload: value }
}

function decodeRecord(id: string, payload: JsonValue): { key: string; value: string } | null {
  if (isEncodedKvId(id) && isWrapObject(payload)) {
    const raw = payload[WRAP_VALUE]
    if (typeof raw === 'string') return { key: payload[WRAP_KEY], value: raw }
    return { key: payload[WRAP_KEY], value: JSON.stringify(raw) }
  }
  if (typeof payload !== 'string') {
    if (payload === null || payload === undefined) return { key: id, value: 'null' }
    return { key: id, value: JSON.stringify(payload) }
  }
  return { key: id, value: payload }
}

/**
 * localStorage-style facade over a `kv` collection.
 *
 * Every key modification immediately persists the local value, the pending
 * mutation and its base_rev in one adapter write before returning. Keys that
 * are not valid record IDs (or start with `k_`) are transparently encoded.
 */
export async function createSyncedStorage(options: SyncedStorageOptions): Promise<SyncedStorage> {
  if (!options || typeof options.collection !== 'string' || !options.collection) {
    throw new DataroostError('config_error', 'createSyncedStorage 需要 collection 名称')
  }
  if (!COLLECTION_NAME_RE.test(options.collection)) {
    throw new DataroostError('config_error', `无效的集合名: ${options.collection}`)
  }
  const client = await createClient({
    baseUrl: options.baseUrl,
    token: options.token,
    storage: options.storage,
    collections: { [options.collection]: 'kv' },
    fetch: options.fetch,
    requestTimeoutMs: options.requestTimeoutMs,
    maxRetries: options.maxRetries,
    retryBaseDelayMs: options.retryBaseDelayMs,
  })
  const handle = client.collection(options.collection)
  const collection = options.collection

  async function readLiveEntries(): Promise<Array<{ id: string; key: string; value: string }>> {
    const records = await handle.list()
    const entries: Array<{ id: string; key: string; value: string }> = []
    for (const record of records) {
      const decoded = decodeRecord(record.id, record.payload)
      if (decoded) entries.push({ id: record.id, key: decoded.key, value: decoded.value })
    }
    return entries
  }

  async function getItem(key: string): Promise<string | null> {
    const encoded = encodeKvKey(key)
    const payload = await handle.get(encoded.id)
    if (payload === undefined) return null
    const decoded = decodeRecord(encoded.id, payload)
    return decoded ? decoded.value : null
  }

  async function setItem(key: string, value: string): Promise<void> {
    if (typeof key !== 'string' || key.length === 0) {
      throw new DataroostError('invalid_key', 'key 必须是非空字符串')
    }
    const stringValue = String(value)
    const encoded = encodeValue(key, stringValue)
    await handle.put(encoded.id, encoded.payload)
  }

  async function removeItem(key: string): Promise<void> {
    if (typeof key !== 'string' || key.length === 0) return
    const encoded = encodeKvKey(key)
    await handle.delete(encoded.id)
  }

  async function keys(): Promise<string[]> {
    const entries = await readLiveEntries()
    return entries.map((entry) => entry.key).sort()
  }

  async function entries(): Promise<Record<string, string>> {
    const result: Record<string, string> = {}
    for (const entry of await readLiveEntries()) result[entry.key] = entry.value
    return result
  }

  async function clear(): Promise<void> {
    const live = await readLiveEntries()
    for (const entry of live) {
      await handle.delete(entry.id)
    }
  }

  // Apply `initial` only when local storage is completely empty.
  if (options.initial) {
    const stats = await handle.stats()
    const empty = stats.recordCount === 0 && stats.tombstoneCount === 0 && !stats.initialized
    if (empty) {
      for (const [key, value] of Object.entries(options.initial)) {
        await setItem(key, value)
      }
    }
  }

  return {
    client,
    handle,
    collection,
    getItem,
    setItem,
    removeItem,
    keys,
    entries,
    clear,
    sync: () => handle.sync(),
    initialize: (initOptions) => handle.initialize(initOptions),
    subscribe: (listener) => handle.subscribe(listener),
    stats: () => handle.stats(),
  }
}
