import { DataroostError, DataroostHttpError, toDataroostError } from './errors'
import {
  assertValidRecordId,
  canonicalJson,
  cloneJson,
  cloneState,
  hasPendingMutation,
  jsonPayloadEqual,
  makeConflictCopyId,
  makeMutationId,
  normalizePayload,
  normalizeState,
  nowIso,
  outboxForCollection,
  recordKey,
  recordsForCollection,
} from './state'
import { Transport } from './transport'
import type {
  ChangesResponse,
  ClientState,
  CollectionMode,
  CollectionStats,
  Cursor,
  DataroostClientOptions,
  InitializeSummary,
  JsonValue,
  LocalRecord,
  MutationResult,
  OutboxMutation,
  ServerMeta,
  ServerRecord,
  StorageAdapter,
  SyncEvent,
  SyncListener,
  SyncSummary,
} from './types'

const MAX_SYNC_ROUNDS = 100

function normalizeCollectionMode(value: unknown): CollectionMode {
  if (value !== 'kv' && value !== 'doc') {
    throw new DataroostError('config_error', `集合模式必须是 kv 或 doc，收到: ${String(value)}`)
  }
  return value
}

function wrapCollectionHttpError(error: unknown): DataroostError {
  const err = toDataroostError(error)
  if (err instanceof DataroostHttpError) {
    if (err.status === 401) {
      return new DataroostError('auth_error', '访问令牌无效或已吊销（401）', { status: 401 })
    }
    if (err.status === 409 && err.code === 'collection_mode_mismatch') {
      return new DataroostError('collection_mode_mismatch', err.message, err.details)
    }
    if (err.status === 409) {
      return new DataroostError(err.code, err.message, err.details)
    }
    return err
  }
  return err
}

function makeServerRecordState(remote: ServerRecord): LocalRecord {
  return {
    collection: remote.collection,
    id: remote.id,
    payload: remote.deleted ? null : cloneJson(remote.payload),
    deleted: Boolean(remote.deleted),
    rev: remote.rev,
    seq: remote.seq,
    updated_at: remote.updated_at,
    updated_by: remote.updated_by,
  }
}

function setServerRecord(state: ClientState, remote: ServerRecord): void {
  state.records[recordKey(remote.collection, remote.id)] = makeServerRecordState(remote)
}

function removeOutboxForRecord(state: ClientState, collection: string, id: string): void {
  state.outbox = state.outbox.filter(
    (item) => !(item.collection === collection && item.id === id),
  )
}

function existingIdsForCollection(state: ClientState, collection: string): Set<string> {
  const ids = new Set<string>()
  for (const record of recordsForCollection(state, collection)) ids.add(record.id)
  for (const mutation of state.outbox) {
    if (mutation.collection === collection) ids.add(mutation.id)
  }
  return ids
}

interface MergeOutcome {
  conflicts: number
  conflictCopies: number
}

interface PushOutcome {
  appliedCount: number
  conflicts: number
  stop: boolean
  error?: DataroostError
}

interface ApplyPageResult {
  applied: number
}

export class CollectionHandle {
  constructor(
    private readonly client: DataroostClient,
    readonly name: string,
    readonly mode: CollectionMode,
  ) {}

  initialize(options?: { strategy?: 'merge' | 'server-wins' }): Promise<InitializeSummary> {
    return this.client.initializeCollection(this.name, options)
  }

  sync(): Promise<{
    pulled: number
    pushed: number
    conflicts: number
    resynced: boolean
  }> {
    return this.client.syncCollection(this.name)
  }

  put(id: string, payload: JsonValue): Promise<string> {
    return this.client.localPut(this.name, id, payload)
  }

  delete(id: string): Promise<string | null> {
    return this.client.localDelete(this.name, id)
  }

  get(id: string): Promise<JsonValue | undefined> {
    return this.client.getLivePayload(this.name, id)
  }

  getRecord(id: string): Promise<LocalRecord | undefined> {
    return this.client.getLocalRecord(this.name, id)
  }

  list(): Promise<
    Array<{
      id: string
      payload: JsonValue
      rev: number
      seq: number
      updated_at: string
      updated_by: string
    }>
  > {
    return this.client.listLive(this.name)
  }

  listRecords(): Promise<LocalRecord[]> {
    return this.client.listAllRecords(this.name)
  }

  stats(): Promise<CollectionStats> {
    return this.client.collectionStats(this.name)
  }

  retryFailed(): Promise<void> {
    return this.client.retryFailed(this.name)
  }

  subscribe(listener: SyncListener): () => void {
    return this.client.subscribe((event) => {
      if (event.type === 'error') {
        if (!event.collection || event.collection === this.name) listener(event)
        return
      }
      if (event.collection === this.name) listener(event)
    })
  }
}

export class DataroostClient {
  private readonly transport: Transport
  private readonly storage: StorageAdapter
  private readonly collectionModes: Record<string, CollectionMode>
  private stateCache: ClientState | null = null
  private loadPromise: Promise<ClientState> | null = null
  private stateTail: Promise<unknown> = Promise.resolve()
  private syncTail: Promise<unknown> = Promise.resolve()
  private readonly handles = new Map<string, CollectionHandle>()
  private readonly listeners = new Set<SyncListener>()
  private readonly inFlight = new Set<string>()
  private readonly lastSyncedAt = new Map<string, string>()

  constructor(
    transport: Transport,
    storage: StorageAdapter,
    collectionModes: Record<string, CollectionMode>,
  ) {
    this.transport = transport
    this.storage = storage
    this.collectionModes = collectionModes
  }

  // -- public API ----------------------------------------------------------

  collection(name: string): CollectionHandle {
    const mode = this.collectionModes[name]
    if (!mode) {
      throw new DataroostError(
        'unknown_collection',
        `集合 ${name} 未在 createClient({ collections }) 中配置`,
        { collection: name },
      )
    }
    let handle = this.handles.get(name)
    if (!handle) {
      handle = new CollectionHandle(this, name, mode)
      this.handles.set(name, handle)
    }
    return handle
  }

  configuredCollections(): string[] {
    return Object.keys(this.collectionModes)
  }

  async meta(): Promise<ServerMeta> {
    return this.transport.fetchMeta()
  }

  subscribe(listener: SyncListener): () => void {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }

  async sync(): Promise<SyncSummary> {
    return this.enqueueSync(async () => {
      const state = await this.enqueueState(() => this.ensureState())
      const targets = Object.keys(this.collectionModes).filter(
        (name) => state.cursors[name]?.initialized,
      )
      const summary: SyncSummary = { collections: {} }
      for (const name of targets) {
        try {
          summary.collections[name] = await this.syncCollectionLocked(name)
        } catch (error) {
          throw this.emitError(error, name)
        }
      }
      return summary
    })
  }

  async syncCollection(name: string): Promise<{
    pulled: number
    pushed: number
    conflicts: number
    resynced: boolean
  }> {
    this.requireConfigured(name)
    return this.enqueueSync(async () => {
      const cursor = await this.getCursorSnapshot(name)
      if (!cursor.initialized) {
        const error = new DataroostError(
          'not_initialized',
          `集合 ${name} 尚未初始化，请先调用 initialize({ strategy })`,
          { collection: name },
        )
        throw this.emitError(error, name)
      }
      try {
        return await this.syncCollectionLocked(name)
      } catch (error) {
        throw this.emitError(error, name)
      }
    })
  }

  async initializeCollection(
    name: string,
    options?: { strategy?: 'merge' | 'server-wins' },
  ): Promise<InitializeSummary> {
    this.requireConfigured(name)
    const mode = this.collectionModes[name]
    const requestedStrategy = options?.strategy
    if (requestedStrategy && requestedStrategy !== 'merge' && requestedStrategy !== 'server-wins') {
      throw new DataroostError('config_error', 'strategy 只能是 "merge" 或 "server-wins"')
    }
    return this.enqueueSync(async () => {
      const cursor = await this.getCursorSnapshot(name)
      if (cursor.initialized) {
        try {
          const summary = await this.syncCollectionLocked(name)
          return {
            collection: name,
            strategy: requestedStrategy ?? 'merge',
            alreadyInitialized: true,
            pulled: summary.pulled,
            pushed: summary.pushed,
            conflicts: summary.conflicts,
            localOnlyUploaded: 0,
            conflictCopies: 0,
          }
        } catch (error) {
          throw this.emitError(error, name)
        }
      }

      try {
        await this.transport.putCollection(name, mode)
      } catch (error) {
        throw this.emitError(wrapCollectionHttpError(error), name)
      }

      let snapshot: { records: ServerRecord[]; until: number }
      try {
        snapshot = await this.fetchFullSnapshot(name)
      } catch (error) {
        throw this.emitError(wrapCollectionHttpError(error), name)
      }

      const events: SyncEvent[] = []
      let mergeResult: {
        strategy: 'merge' | 'server-wins'
        localOnlyUploaded: number
        conflictCopies: number
        conflicts: number
      }
      try {
        mergeResult = await this.updateState((draft) => {
          const localRecordsBefore = recordsForCollection(draft, name)
          const localHasData = localRecordsBefore.some((record) => !record.deleted)
          const serverHasData = snapshot.records.some((record) => !record.deleted)
          let strategy = requestedStrategy
          if (!strategy) {
            if (localHasData && serverHasData) {
              throw new DataroostError(
                'strategy_required',
                '本地集合与服务器都已有数据，请显式选择初始化策略：strategy: "merge" 或 "server-wins"',
                {
                  collection: name,
                  localRecords: localRecordsBefore.filter((record) => !record.deleted).length,
                  serverRecords: snapshot.records.filter((record) => !record.deleted).length,
                },
              )
            }
            strategy = 'merge'
          }

          let localOnlyUploaded = 0
          let conflictCopies = 0
          let conflicts = 0

          if (strategy === 'server-wins') {
            // Discard local collection data and outbox for this collection.
            for (const record of localRecordsBefore) {
              delete draft.records[recordKey(name, record.id)]
            }
            draft.outbox = draft.outbox.filter((item) => item.collection !== name)
            for (const remote of snapshot.records) setServerRecord(draft, remote)
          } else {
            const snapshotIds = new Set(snapshot.records.map((record) => record.id))
            for (const remote of snapshot.records) {
              const pending = draft.outbox.filter(
                (item) => item.collection === name && item.id === remote.id,
              )
              if (pending.length > 0) {
                const outcome = this.mergePendingWithRemote(draft, remote, mode, pending, events)
                conflicts += outcome.conflicts
                conflictCopies += outcome.conflictCopies
                continue
              }
              setServerRecord(draft, remote)
            }
            for (const local of localRecordsBefore) {
              if (snapshotIds.has(local.id)) continue
              const key = recordKey(name, local.id)
              const hasPending = hasPendingMutation(draft, name, local.id)
              if (!local.deleted) {
                if (!hasPending) {
                  this.createPendingUpload(draft, name, local.id, cloneJson(local.payload))
                }
                localOnlyUploaded += 1
              } else if (!hasPending) {
                delete draft.records[key]
              }
            }
          }

          draft.cursors[name] = { since: snapshot.until, initialized: true }
          return { strategy, localOnlyUploaded, conflictCopies, conflicts }
        })
      } catch (error) {
        throw this.emitError(error, name)
      }

      for (const event of events) this.emit(event)

      let finalSummary = { pulled: 0, pushed: 0, conflicts: 0, resynced: false }
      try {
        finalSummary = await this.syncCollectionLocked(name)
      } catch (error) {
        throw this.emitError(error, name)
      }
      return {
        collection: name,
        strategy: mergeResult.strategy,
        alreadyInitialized: false,
        pulled: finalSummary.pulled,
        pushed: finalSummary.pushed,
        conflicts: finalSummary.conflicts + mergeResult.conflicts,
        localOnlyUploaded: mergeResult.localOnlyUploaded,
        conflictCopies: mergeResult.conflictCopies,
      }
    })
  }

  // -- state plumbing ------------------------------------------------------

  private requireConfigured(name: string): void {
    if (!this.collectionModes[name]) {
      throw new DataroostError(
        'unknown_collection',
        `集合 ${name} 未在 createClient({ collections }) 中配置`,
        { collection: name },
      )
    }
  }

  private enqueueState<T>(task: () => Promise<T>): Promise<T> {
    const run = this.stateTail.then(task, task)
    this.stateTail = run.then(
      () => undefined,
      () => undefined,
    )
    return run
  }

  private enqueueSync<T>(task: () => Promise<T>): Promise<T> {
    const run = this.syncTail.then(task, task)
    this.syncTail = run.then(
      () => undefined,
      () => undefined,
    )
    return run
  }

  private async ensureState(): Promise<ClientState> {
    if (this.stateCache) return this.stateCache
    if (!this.loadPromise) {
      this.loadPromise = (async () => {
        try {
          const loaded = await this.storage.read()
          const normalized = normalizeState(loaded)
          this.stateCache = normalized
          return normalized
        } catch (error) {
          this.loadPromise = null
          if (error instanceof DataroostError) throw error
          throw new DataroostError('storage_error', `读取本地同步状态失败: ${String(error)}`)
        }
      })()
    }
    return this.loadPromise
  }

  private async updateState<T>(mutator: (draft: ClientState) => T): Promise<T> {
    return this.enqueueState(async () => {
      const current = await this.ensureState()
      const draft = cloneState(current)
      const result = mutator(draft)
      try {
        await this.storage.write(draft)
      } catch (error) {
        if (error instanceof DataroostError) throw error
        throw new DataroostError('storage_error', `写入本地同步状态失败: ${String(error)}`)
      }
      this.stateCache = draft
      return result
    })
  }

  private async getCursorSnapshot(collection: string): Promise<Cursor> {
    return this.enqueueState(async () => {
      const state = await this.ensureState()
      const cursor = state.cursors[collection]
      return cursor ? { ...cursor } : { since: 0, initialized: false }
    })
  }

  private emit(event: SyncEvent): void {
    for (const listener of [...this.listeners]) {
      try {
        listener(event)
      } catch {
        // Listener failures must never break synchronization.
      }
    }
  }

  private emitError(error: unknown, collection?: string): DataroostError {
    const dataroostError = toDataroostError(error)
    this.emit({
      type: 'error',
      ...(collection ? { collection } : {}),
      error: dataroostError,
      at: nowIso(),
    })
    return dataroostError
  }

  // -- local edits ---------------------------------------------------------

  async localPut(collection: string, id: string, payload: JsonValue): Promise<string> {
    assertValidRecordId(id)
    const normalized = normalizePayload(payload)
    return this.updateState((draft) => {
      const key = recordKey(collection, id)
      const existing = draft.records[key]
      const baseRev = existing ? existing.rev : 0
      const now = nowIso()
      const mutation: OutboxMutation = {
        mutation_id: makeMutationId(),
        collection,
        id,
        op: 'put',
        base_rev: baseRev,
        payload: cloneJson(normalized),
        created_at: now,
        local_edit_seq: draft.meta.editSeq + 1,
      }
      draft.meta.editSeq += 1
      this.replacePendingOutbox(draft, collection, id, mutation)
      draft.records[key] = {
        collection,
        id,
        payload: cloneJson(normalized),
        deleted: false,
        rev: baseRev,
        seq: existing?.seq ?? 0,
        updated_at: existing?.updated_at ?? '',
        updated_by: existing?.updated_by ?? '',
        pending: true,
        updated_locally_at: now,
      }
      return mutation.mutation_id
    }).then((mutationId) => {
      this.emit({ type: 'local-change', collection, id, at: nowIso() })
      return mutationId
    })
  }

  async localDelete(collection: string, id: string): Promise<string | null> {
    assertValidRecordId(id)
    const result = await this.updateState((draft) => {
      const key = recordKey(collection, id)
      const existing = draft.records[key]
      if (!existing) return null
      if (existing.deleted) return null // already a tombstone locally
      const now = nowIso()
      const baseRev = existing.rev
      const mutation: OutboxMutation = {
        mutation_id: makeMutationId(),
        collection,
        id,
        op: 'delete',
        base_rev: baseRev,
        created_at: now,
        local_edit_seq: draft.meta.editSeq + 1,
      }
      draft.meta.editSeq += 1
      this.replacePendingOutbox(draft, collection, id, mutation)
      draft.records[key] = {
        ...existing,
        payload: null,
        deleted: true,
        pending: true,
        updated_locally_at: now,
      }
      return mutation.mutation_id
    })
    if (result) {
      this.emit({ type: 'local-change', collection, id, at: nowIso() })
    }
    return result
  }

  /**
   * Put a new mutation into the outbox for this record, replacing any
   * not-yet-in-flight pending mutation for the same record (coalescing).
   * In-flight mutations are never touched.
   */
  private replacePendingOutbox(
    draft: ClientState,
    collection: string,
    id: string,
    mutation: OutboxMutation,
  ): void {
    const next: OutboxMutation[] = []
    let placed = false
    for (const item of draft.outbox) {
      const sameRecord = item.collection === collection && item.id === id
      if (sameRecord && !this.inFlight.has(item.mutation_id)) {
        if (!placed) {
          next.push(mutation)
          placed = true
        }
        continue
      }
      next.push(item)
    }
    if (!placed) next.push(mutation)
    draft.outbox = next
  }

  async getLivePayload(collection: string, id: string): Promise<JsonValue | undefined> {
    return this.enqueueState(async () => {
      const state = await this.ensureState()
      const record = state.records[recordKey(collection, id)]
      if (!record || record.deleted) return undefined
      return cloneJson(record.payload)
    })
  }

  async getLocalRecord(collection: string, id: string): Promise<LocalRecord | undefined> {
    return this.enqueueState(async () => {
      const state = await this.ensureState()
      const record = state.records[recordKey(collection, id)]
      return record ? cloneJson(record) : undefined
    })
  }

  async listLive(collection: string): Promise<
    Array<{
      id: string
      payload: JsonValue
      rev: number
      seq: number
      updated_at: string
      updated_by: string
    }>
  > {
    return this.enqueueState(async () => {
      const state = await this.ensureState()
      return recordsForCollection(state, collection)
        .filter((record) => !record.deleted)
        .sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
        .map((record) => ({
          id: record.id,
          payload: cloneJson(record.payload),
          rev: record.rev,
          seq: record.seq,
          updated_at: record.updated_at,
          updated_by: record.updated_by,
        }))
    })
  }

  async listAllRecords(collection: string): Promise<LocalRecord[]> {
    return this.enqueueState(async () => {
      const state = await this.ensureState()
      return recordsForCollection(state, collection)
        .sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
        .map((record) => cloneJson(record))
    })
  }

  async collectionStats(collection: string): Promise<CollectionStats> {
    return this.enqueueState(async () => {
      const state = await this.ensureState()
      const records = recordsForCollection(state, collection)
      const outbox = outboxForCollection(state, collection)
      const cursor = state.cursors[collection]
      return {
        collection,
        mode: this.collectionModes[collection],
        initialized: Boolean(cursor?.initialized),
        cursorSince: cursor?.since ?? 0,
        recordCount: records.filter((record) => !record.deleted).length,
        tombstoneCount: records.filter((record) => record.deleted).length,
        pendingCount: outbox.filter((item) => !item.failed).length,
        failedCount: outbox.filter((item) => item.failed).length,
        lastSyncedAt: this.lastSyncedAt.get(collection) ?? null,
      }
    })
  }

  async retryFailed(collection: string): Promise<void> {
    await this.updateState((draft) => {
      for (const item of draft.outbox) {
        if (item.collection === collection && item.failed) delete item.failed
      }
      for (const record of recordsForCollection(draft, collection)) {
        if (record.failed) delete record.failed
      }
    })
  }

  // -- pull / resync -------------------------------------------------------

  private async fetchFullSnapshot(
    collection: string,
  ): Promise<{ records: ServerRecord[]; until: number }> {
    const { pullPageSize } = this.transport.limits()
    const records: ServerRecord[] = []
    let since = 0
    let until: number | undefined
    let snapshotUntil: number | null = null
    let pages = 0
    for (;;) {
      const page: ChangesResponse = await this.transport.getChanges(collection, {
        since,
        until,
        limit: pullPageSize,
      })
      if (page.resync_required) {
        throw new DataroostError('internal_error', '全量快照请求不应返回 resync_required')
      }
      if (snapshotUntil === null) {
        snapshotUntil = page.until
        until = page.until
      }
      records.push(...page.records)
      if (!page.has_more) break
      since = page.next_since
      pages += 1
      if (pages > 100000) {
        throw new DataroostError('internal_error', '全量快照分页次数异常')
      }
    }
    return { records, until: snapshotUntil ?? 0 }
  }

  private async pullCollectionLocked(
    collection: string,
  ): Promise<{ pulled: number; conflicts: number; resynced: boolean }> {
    const cursor = await this.getCursorSnapshot(collection)
    if (!cursor.initialized) {
      throw new DataroostError(
        'not_initialized',
        `集合 ${collection} 尚未初始化，请先调用 initialize({ strategy })`,
        { collection },
      )
    }
    const { pullPageSize } = this.transport.limits()
    let since = cursor.since
    let until: number | undefined
    let pulled = 0
    let pages = 0
    for (;;) {
      const page = await this.transport.getChanges(collection, {
        since,
        until,
        limit: pullPageSize,
      })
      if (page.resync_required) {
        const result = await this.resyncCollectionLocked(collection)
        return { pulled: result.pulled, conflicts: result.conflicts, resynced: true }
      }
      const applied = await this.applyChangesPage(collection, page)
      pulled += applied
      if (!page.has_more) break
      since = page.next_since
      until = page.until
      pages += 1
      if (pages > 100000) {
        throw new DataroostError('internal_error', '增量拉取分页次数异常')
      }
    }
    return { pulled, conflicts: 0, resynced: false }
  }

  private async applyChangesPage(
    collection: string,
    page: ChangesResponse,
  ): Promise<number> {
    return this.updateState<ApplyPageResult>((draft) => {
      let applied = 0
      for (const remote of page.records) {
        if (hasPendingMutation(draft, collection, remote.id)) continue
        setServerRecord(draft, remote)
        applied += 1
      }
      draft.cursors[collection] = { since: page.next_since, initialized: true }
      return { applied }
    }).then((result) => result.applied)
  }

  private async resyncCollectionLocked(
    collection: string,
  ): Promise<{ pulled: number; conflicts: number; resynced: boolean }> {
    const mode = this.collectionModes[collection]
    const { pullPageSize } = this.transport.limits()
    const seen = new Set<string>()
    const events: SyncEvent[] = []
    let pulled = 0
    let conflicts = 0
    let since = 0
    let until: number | undefined
    let snapshotUntil: number | null = null
    let pages = 0

    for (;;) {
      const page = await this.transport.getChanges(collection, {
        since,
        until,
        limit: pullPageSize,
      })
      if (page.resync_required) {
        throw new DataroostError('internal_error', '重同步全量快照不应返回 resync_required')
      }
      if (snapshotUntil === null) {
        snapshotUntil = page.until
        until = page.until
      }
      if (page.records.length > 0) {
        const applied = await this.updateState((draft) => {
          let appliedCount = 0
          for (const remote of page.records) {
            seen.add(remote.id)
            const key = recordKey(collection, remote.id)
            const local = draft.records[key]
            if (local) {
              const pending = draft.outbox.filter(
                (item) => item.collection === collection && item.id === remote.id,
              )
              if (pending.length > 0) {
                const outcome = this.mergePendingWithRemote(draft, remote, mode, pending, events)
                conflicts += outcome.conflicts
                continue
              }
            }
            setServerRecord(draft, remote)
            appliedCount += 1
          }
          return appliedCount
        })
        pulled += applied
      }
      if (!page.has_more) break
      since = page.next_since
      pages += 1
      if (pages > 100000) {
        throw new DataroostError('internal_error', '重同步分页次数异常')
      }
    }

    const finalUntil = snapshotUntil ?? 0
    await this.updateState((draft) => {
      for (const local of recordsForCollection(draft, collection)) {
        if (seen.has(local.id)) continue
        if (hasPendingMutation(draft, collection, local.id)) continue
        delete draft.records[recordKey(collection, local.id)]
      }
      draft.cursors[collection] = { since: finalUntil, initialized: true }
    })
    for (const event of events) this.emit(event)
    return { pulled, conflicts, resynced: true }
  }

  /**
   * Merge a local pending mutation with a remote record during initialize /
   * resync:
   * - kv: local intent wins (LWW), rebased onto the remote rev.
   * - doc: if based on the exact remote rev it will apply cleanly; identical
   *   payload adopts remote and clears pending; otherwise the local payload
   *   becomes a conflict copy and the remote record is adopted.
   */
  private mergePendingWithRemote(
    draft: ClientState,
    remote: ServerRecord,
    mode: CollectionMode,
    pending: OutboxMutation[],
    events: SyncEvent[],
  ): MergeOutcome {
    const collection = remote.collection
    const id = remote.id
    const key = recordKey(collection, id)
    const local = draft.records[key]
    const latest = pending[pending.length - 1]

    if (mode === 'kv') {
      for (const item of pending) item.base_rev = remote.rev
      if (local) {
        draft.records[key] = {
          ...local,
          rev: remote.rev,
          seq: remote.seq,
          updated_at: remote.updated_at,
          updated_by: remote.updated_by,
          pending: true,
        }
      }
      return { conflicts: 0, conflictCopies: 0 }
    }

    // doc mode
    if (latest.base_rev === remote.rev) {
      if (local) {
        draft.records[key] = {
          ...local,
          rev: remote.rev,
          seq: remote.seq,
          updated_at: remote.updated_at,
          updated_by: remote.updated_by,
          pending: true,
        }
      }
      return { conflicts: 0, conflictCopies: 0 }
    }

    if (
      latest.op === 'put' &&
      !remote.deleted &&
      jsonPayloadEqual(latest.payload, remote.payload)
    ) {
      removeOutboxForRecord(draft, collection, id)
      setServerRecord(draft, remote)
      return { conflicts: 0, conflictCopies: 0 }
    }

    let conflictCopies = 0
    if (latest.op === 'put') {
      const localPayload = normalizePayload(local?.payload ?? latest.payload ?? null)
      const existingIds = existingIdsForCollection(draft, collection)
      existingIds.add(remote.id)
      const copyId = makeConflictCopyId(id, existingIds)
      const now = nowIso()
      const copyMutation: OutboxMutation = {
        mutation_id: makeMutationId(),
        collection,
        id: copyId,
        op: 'put',
        base_rev: 0,
        payload: cloneJson(localPayload),
        created_at: now,
        local_edit_seq: draft.meta.editSeq + 1,
      }
      draft.meta.editSeq += 1
      draft.outbox.push(copyMutation)
      draft.records[recordKey(collection, copyId)] = {
        collection,
        id: copyId,
        payload: cloneJson(localPayload),
        deleted: false,
        rev: 0,
        seq: 0,
        updated_at: '',
        updated_by: '',
        pending: true,
        updated_locally_at: now,
      }
      conflictCopies = 1
      events.push({
        type: 'conflict',
        collection,
        id,
        status: remote.deleted ? 'deleted_conflict' : 'conflict',
        serverRecord: cloneJson(remote),
        localPayload: cloneJson(localPayload),
        conflictId: copyId,
        at: now,
      })
    } else {
      events.push({
        type: 'conflict',
        collection,
        id,
        status: remote.deleted ? 'deleted_conflict' : 'conflict',
        serverRecord: cloneJson(remote),
        at: nowIso(),
      })
    }
    removeOutboxForRecord(draft, collection, id)
    setServerRecord(draft, remote)
    return { conflicts: 1, conflictCopies }
  }

  private createPendingUpload(
    draft: ClientState,
    collection: string,
    id: string,
    payload: JsonValue,
  ): void {
    const now = nowIso()
    const normalized = normalizePayload(payload)
    const mutation: OutboxMutation = {
      mutation_id: makeMutationId(),
      collection,
      id,
      op: 'put',
      base_rev: 0,
      payload: cloneJson(normalized),
      created_at: now,
      local_edit_seq: draft.meta.editSeq + 1,
    }
    draft.meta.editSeq += 1
    draft.outbox.push(mutation)
    draft.records[recordKey(collection, id)] = {
      collection,
      id,
      payload: cloneJson(normalized),
      deleted: false,
      rev: 0,
      seq: 0,
      updated_at: '',
      updated_by: '',
      pending: true,
      updated_locally_at: now,
    }
  }

  // -- push -----------------------------------------------------------------

  private async pushCollectionLocked(
    collection: string,
  ): Promise<{ pushed: number; conflicts: number }> {
    const { maxBatchItems } = this.transport.limits()
    let pushed = 0
    let conflicts = 0
    let rounds = 0

    for (;;) {
      rounds += 1
      if (rounds > MAX_SYNC_ROUNDS) {
        throw new DataroostError('internal_error', '推送轮次超过上限，可能存在异常循环')
      }
      const batch = await this.enqueueState(async () => {
        const state = await this.ensureState()
        const eligible = state.outbox
          .filter(
            (item) =>
              item.collection === collection &&
              !item.failed &&
              !this.inFlight.has(item.mutation_id),
          )
          .slice(0, maxBatchItems)
        for (const item of eligible) this.inFlight.add(item.mutation_id)
        return eligible.map((item) => cloneJson(item))
      })
      if (batch.length === 0) break

      let results: MutationResult[]
      try {
        results = await this.transport.batch(
          batch.map((item) =>
            item.op === 'put'
              ? {
                  mutation_id: item.mutation_id,
                  collection: item.collection,
                  id: item.id,
                  op: 'put',
                  base_rev: item.base_rev,
                  payload: item.payload,
                }
              : {
                  mutation_id: item.mutation_id,
                  collection: item.collection,
                  id: item.id,
                  op: 'delete',
                  base_rev: item.base_rev,
                },
          ),
        )
      } catch (error) {
        this.clearInFlight(batch)
        throw error
      }

      if (results.length !== batch.length) {
        this.clearInFlight(batch)
        throw new DataroostError(
          'internal_error',
          `批量响应数量不匹配（发送 ${batch.length} 条，收到 ${results.length} 条）`,
        )
      }

      const events: SyncEvent[] = []
      let stopError: DataroostError | null = null
      const counts = await this.updateState((draft) => {
        let appliedCount = 0
        let conflictCount = 0
        for (const result of results) {
          const outcome = this.applyPushResult(draft, batch, result, events)
          appliedCount += outcome.appliedCount
          conflictCount += outcome.conflicts
          if (outcome.stop && !stopError) {
            stopError = outcome.error ?? new DataroostError('error', '服务端暂时无法处理该请求')
          }
        }
        return { appliedCount, conflictCount }
      })
      this.clearInFlight(batch)
      pushed += counts.appliedCount
      conflicts += counts.conflictCount
      for (const event of events) this.emit(event)
      if (stopError) throw stopError
    }
    return { pushed, conflicts }
  }

  private clearInFlight(batch: OutboxMutation[]): void {
    for (const item of batch) this.inFlight.delete(item.mutation_id)
  }

  private applyPushResult(
    draft: ClientState,
    batch: OutboxMutation[],
    result: MutationResult,
    events: SyncEvent[],
  ): PushOutcome {
    const original = batch.find((item) => item.mutation_id === result.mutation_id)
    if (!original) {
      return { appliedCount: 0, conflicts: 0, stop: false }
    }
    const status = result.status

    if (status === 'error') {
      const errorInfo = result.error ?? { code: 'error', message: '服务端返回未知错误' }
      const error = new DataroostError(errorInfo.code, errorInfo.message, errorInfo.details ?? {})
      if (errorInfo.retryable === true) {
        // Keep the outbox entry untouched; the caller stops this push round.
        return { appliedCount: 0, conflicts: 0, stop: true, error }
      }
      const entry = draft.outbox.find((item) => item.mutation_id === result.mutation_id)
      if (entry) entry.failed = true
      const record = draft.records[recordKey(original.collection, original.id)]
      if (record) record.failed = true
      events.push({
        type: 'error',
        collection: original.collection,
        error,
        at: nowIso(),
      })
      return { appliedCount: 0, conflicts: 0, stop: false }
    }

    const key = recordKey(original.collection, original.id)
    const remaining = draft.outbox.find(
      (item) =>
        item.collection === original.collection &&
        item.id === original.id &&
        item.mutation_id !== result.mutation_id,
    )

    if (status === 'applied' || status === 'superseded' || status === 'noop') {
      draft.outbox = draft.outbox.filter((item) => item.mutation_id !== result.mutation_id)
      const serverRecord = result.record ?? null
      if (serverRecord) {
        if (remaining) {
          remaining.base_rev = serverRecord.rev
          const previousLocal = draft.records[key]
          draft.records[key] = {
            ...makeServerRecordState(serverRecord),
            payload: remaining.op === 'put' ? cloneJson(remaining.payload ?? null) : null,
            deleted: remaining.op === 'delete',
            pending: true,
            updated_locally_at: previousLocal?.updated_locally_at ?? nowIso(),
          }
        } else {
          setServerRecord(draft, serverRecord)
        }
      } else if (remaining) {
        remaining.base_rev = 0
        const previousLocal = draft.records[key]
        draft.records[key] = {
          collection: original.collection,
          id: original.id,
          payload: remaining.op === 'put' ? cloneJson(remaining.payload ?? null) : null,
          deleted: remaining.op === 'delete',
          rev: 0,
          seq: 0,
          updated_at: '',
          updated_by: '',
          pending: true,
          updated_locally_at: previousLocal?.updated_locally_at ?? nowIso(),
        }
      } else {
        delete draft.records[key]
      }
      return { appliedCount: 1, conflicts: 0, stop: false }
    }

    if (status === 'conflict' || status === 'deleted_conflict') {
      draft.outbox = draft.outbox.filter((item) => item.mutation_id !== result.mutation_id)
      const serverRecord = result.record ?? null
      let conflictId: string | undefined
      let localPayload: JsonValue | undefined
      if (original.op === 'put') {
        localPayload = cloneJson(original.payload ?? null)
        const existingIds = existingIdsForCollection(draft, original.collection)
        if (serverRecord) existingIds.add(serverRecord.id)
        conflictId = makeConflictCopyId(original.id, existingIds)
        const now = nowIso()
        const copyMutation: OutboxMutation = {
          mutation_id: makeMutationId(),
          collection: original.collection,
          id: conflictId,
          op: 'put',
          base_rev: 0,
          payload: normalizePayload(localPayload),
          created_at: now,
          local_edit_seq: draft.meta.editSeq + 1,
        }
        draft.meta.editSeq += 1
        draft.outbox.push(copyMutation)
        draft.records[recordKey(original.collection, conflictId)] = {
          collection: original.collection,
          id: conflictId,
          payload: cloneJson(copyMutation.payload as JsonValue),
          deleted: false,
          rev: 0,
          seq: 0,
          updated_at: '',
          updated_by: '',
          pending: true,
          updated_locally_at: now,
        }
      }
      events.push({
        type: 'conflict',
        collection: original.collection,
        id: original.id,
        status,
        serverRecord: serverRecord ? cloneJson(serverRecord) : null,
        ...(localPayload !== undefined ? { localPayload } : {}),
        ...(conflictId ? { conflictId } : {}),
        at: nowIso(),
      })
      if (!remaining) {
        if (serverRecord) {
          setServerRecord(draft, serverRecord)
        } else {
          delete draft.records[key]
        }
      }
      // If a newer local pending mutation exists (created while this mutation
      // was in flight), keep it untouched; its old base_rev will be resolved
      // safely on the next push (conflict copy / LWW superseded).
      return { appliedCount: 0, conflicts: 1, stop: false }
    }

    throw new DataroostError(
      'protocol_error',
      `未知的 mutation 结果状态: ${String((result as { status?: unknown }).status)}`,
    )
  }

  // -- one full sync round for a collection --------------------------------

  private async syncCollectionLocked(collection: string): Promise<{
    pulled: number
    pushed: number
    conflicts: number
    resynced: boolean
  }> {
    const mode = this.collectionModes[collection]
    if (!mode) {
      throw new DataroostError('unknown_collection', `未配置的集合: ${collection}`)
    }
    try {
      await this.transport.putCollection(collection, mode)
    } catch (error) {
      throw wrapCollectionHttpError(error)
    }
    const firstPull = await this.pullCollectionLocked(collection)
    const push = await this.pushCollectionLocked(collection)
    const secondPull = await this.pullCollectionLocked(collection)
    const pulled = firstPull.pulled + secondPull.pulled
    const resynced = firstPull.resynced || secondPull.resynced
    const conflicts = firstPull.conflicts + push.conflicts + secondPull.conflicts
    const now = nowIso()
    this.lastSyncedAt.set(collection, now)
    this.emit({
      type: 'synced',
      collection,
      pulled,
      pushed: push.pushed,
      conflicts,
      resynced,
      at: now,
    })
    return { pulled, pushed: push.pushed, conflicts, resynced }
  }
}

export async function createClient(options: DataroostClientOptions): Promise<DataroostClient> {
  if (!options || typeof options !== 'object') {
    throw new DataroostError('config_error', 'createClient 需要配置对象')
  }
  const token = options.token
  if (typeof token !== 'string' || !token.startsWith('dr_')) {
    throw new DataroostError('config_error', 'token 必须是 dr_ 开头的客户端访问令牌')
  }
  const storage = options.storage
  if (
    !storage ||
    typeof storage.read !== 'function' ||
    typeof storage.write !== 'function'
  ) {
    throw new DataroostError('config_error', 'storage 必须是有效的存储适配器')
  }
  if (!options.collections || typeof options.collections !== 'object') {
    throw new DataroostError('config_error', 'collections 必须是 { 集合名: "kv" | "doc" } 对象')
  }
  const modes: Record<string, CollectionMode> = {}
  for (const [name, mode] of Object.entries(options.collections)) {
    modes[name] = normalizeCollectionMode(mode)
  }

  const fetchImpl =
    options.fetch ??
    (typeof fetch === 'function' ? fetch.bind(globalThis) : undefined)
  if (!fetchImpl) {
    throw new DataroostError('config_error', '当前环境缺少 fetch 实现，请通过 options.fetch 注入')
  }

  const transport = new Transport({
    baseUrl: options.baseUrl ?? '',
    token,
    fetchImpl,
    timeoutMs: options.requestTimeoutMs ?? 15000,
    maxRetries: options.maxRetries ?? 2,
    retryBaseDelayMs: options.retryBaseDelayMs ?? 300,
  })

  const client = new DataroostClient(transport, storage, modes)
  try {
    await transport.ensureMeta()
  } catch (error) {
    if (error instanceof DataroostHttpError && error.status === 401) {
      throw new DataroostError('auth_error', '访问令牌无效或已吊销（401）', { status: 401 })
    }
    throw error
  }
  return client
}

export const SDK_VERSION_STRING = __SDK_VERSION__
export { canonicalJson }
