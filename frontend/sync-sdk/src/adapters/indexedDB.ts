import { DataroostError } from '../errors'
import { cloneState, normalizeState } from '../state'
import type { ClientState, Cursor, LocalRecord, OutboxMutation, StorageAdapter } from '../types'

const STORE_NAMES = ['records', 'outbox', 'cursors', 'meta'] as const
type StoreName = (typeof STORE_NAMES)[number]

export interface IndexedDBAdapterOptions {
  /** Client name; the IndexedDB database is `dataroost:<name>`. */
  name?: string
  /** Optional IDBFactory implementation (defaults to globalThis.indexedDB). */
  indexedDB?: IDBFactory
}

interface MetaRow {
  version: number
  editSeq: number
}

interface CursorRow extends Cursor {
  collection: string
}

function requestToPromise<T>(request: IDBRequest<T>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error ?? new Error('IndexedDB request failed'))
  })
}

function transactionDone(tx: IDBTransaction): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    tx.oncomplete = () => resolve()
    tx.onerror = () => reject(tx.error ?? new Error('IndexedDB transaction failed'))
    tx.onabort = () => reject(tx.error ?? new Error('IndexedDB transaction aborted'))
  })
}

function wrapStorageError(error: unknown, action: string): DataroostError {
  if (error instanceof DataroostError) return error
  const message = error instanceof Error ? error.message : String(error)
  return new DataroostError('storage_error', `IndexedDB ${action}失败: ${message}`)
}

/**
 * IndexedDB adapter: one database per client with `records`, `outbox`,
 * `cursors` and `meta` object stores. Reads and writes each use a single
 * transaction, so a state replacement is atomic.
 */
export function indexedDBAdapter(options: IndexedDBAdapterOptions = {}): StorageAdapter {
  const name = options.name ?? 'default'
  const dbName = `dataroost:${name}`
  let dbPromise: Promise<IDBDatabase> | null = null

  function openDb(): Promise<IDBDatabase> {
    if (dbPromise) return dbPromise
    const factory =
      options.indexedDB ??
      (typeof globalThis !== 'undefined'
        ? (globalThis as { indexedDB?: IDBFactory }).indexedDB
        : undefined)
    if (!factory) {
      return Promise.reject(new DataroostError('storage_error', '当前环境不支持 IndexedDB'))
    }
    dbPromise = new Promise<IDBDatabase>((resolve, reject) => {
      let request: IDBOpenDBRequest
      try {
        request = factory.open(dbName, 1)
      } catch (error) {
        reject(wrapStorageError(error, '打开数据库'))
        return
      }
      request.onupgradeneeded = () => {
        const db = request.result
        for (const store of STORE_NAMES) {
          if (!db.objectStoreNames.contains(store)) {
            db.createObjectStore(store)
          }
        }
      }
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => reject(wrapStorageError(request.error, '打开数据库'))
      request.onblocked = () =>
        reject(new DataroostError('storage_error', 'IndexedDB 打开被阻塞，请关闭其他标签页后重试'))
    }).catch((error) => {
      dbPromise = null
      throw wrapStorageError(error, '打开数据库')
    })
    return dbPromise
  }

  async function readState(): Promise<ClientState | null> {
    const db = await openDb()
    try {
      const tx = db.transaction([...STORE_NAMES], 'readonly')
      const done = transactionDone(tx)
      const metaReq = tx.objectStore('meta').get('meta') as IDBRequest<MetaRow | undefined>
      const recordsReq = tx
        .objectStore('records')
        .getAll() as IDBRequest<Array<LocalRecord | undefined>>
      const outboxReq = tx
        .objectStore('outbox')
        .getAll() as IDBRequest<Array<OutboxMutation | undefined>>
      const cursorsReq = tx
        .objectStore('cursors')
        .getAll() as IDBRequest<Array<CursorRow | undefined>>
      const [metaRow, recordRows, outboxRows, cursorRows] = await Promise.all([
        requestToPromise(metaReq),
        requestToPromise(recordsReq),
        requestToPromise(outboxReq),
        requestToPromise(cursorsReq),
      ])
      await done
      if (!metaRow) return null
      const raw: ClientState = {
        version: metaRow.version ?? 1,
        records: {},
        outbox: [],
        cursors: {},
        meta: { editSeq: metaRow.editSeq ?? 0 },
      }
      for (const record of recordRows) {
        if (!record) continue
        raw.records[`${record.collection}\u0000${record.id}`] = record
      }
      raw.outbox = outboxRows
        .filter((item): item is OutboxMutation => Boolean(item))
        .sort((a, b) => a.local_edit_seq - b.local_edit_seq)
      for (const cursor of cursorRows) {
        if (!cursor) continue
        raw.cursors[cursor.collection] = {
          since: cursor.since,
          initialized: cursor.initialized,
        }
      }
      return normalizeState(cloneState(raw))
    } catch (error) {
      throw wrapStorageError(error, '读取数据')
    }
  }

  async function writeState(state: ClientState): Promise<void> {
    const db = await openDb()
    try {
      const tx = db.transaction([...STORE_NAMES], 'readwrite')
      const done = transactionDone(tx)
      for (const store of STORE_NAMES as readonly StoreName[]) {
        tx.objectStore(store).clear()
      }
      const recordStore = tx.objectStore('records')
      for (const [key, record] of Object.entries(state.records)) {
        recordStore.put(record, key)
      }
      const outboxStore = tx.objectStore('outbox')
      for (const mutation of state.outbox) {
        outboxStore.put(mutation, mutation.mutation_id)
      }
      const cursorStore = tx.objectStore('cursors')
      for (const [collection, cursor] of Object.entries(state.cursors)) {
        cursorStore.put(
          { collection, since: cursor.since, initialized: cursor.initialized },
          collection,
        )
      }
      tx.objectStore('meta').put(
        { version: state.version, editSeq: state.meta.editSeq } satisfies MetaRow,
        'meta',
      )
      await done
    } catch (error) {
      throw wrapStorageError(error, '写入数据')
    }
  }

  return {
    name: `indexedDB:${name}`,
    read: readState,
    write: writeState,
  }
}
