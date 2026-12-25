import { IDBFactory } from 'fake-indexeddb'
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import {
  DataroostError,
  adapters,
  createClient,
  createSyncedStorage,
  type CollectionMode,
  type DataroostClient,
  type JsonValue,
  type LocalRecord,
  type StorageAdapter,
  type SyncEvent,
} from '../src'
import {
  sharedMemoryStorage,
  startTestServer,
  uniqueCollection,
  type TestServer,
} from './helpers'

let server: TestServer
let token: string

beforeAll(async () => {
  server = await startTestServer()
  token = server.token('sdk-integration')
})

afterAll(async () => {
  if (server) await server.stop()
})

async function makeClient(
  collection: string,
  mode: CollectionMode = 'doc',
  overrides: {
    storage?: StorageAdapter
    fetch?: typeof fetch
    token?: string
    collections?: Record<string, CollectionMode>
    maxRetries?: number
    retryBaseDelayMs?: number
  } = {},
): Promise<{ client: DataroostClient; storage: StorageAdapter }> {
  const storage = overrides.storage ?? sharedMemoryStorage()
  const client = await createClient({
    baseUrl: server.baseUrl,
    token: overrides.token ?? token,
    storage,
    collections: overrides.collections ?? { [collection]: mode },
    ...(overrides.fetch ? { fetch: overrides.fetch } : {}),
    maxRetries: overrides.maxRetries ?? 0,
    retryBaseDelayMs: overrides.retryBaseDelayMs ?? 1,
  })
  return { client, storage }
}

function simpleStorage(): { getItem(k: string): string | null; setItem(k: string, v: string): void; map: Map<string, string> } {
  const map = new Map<string, string>()
  return {
    map,
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value)
    },
  }
}

describe('client handshake and configuration', () => {
  it('validates options, sends SDK header and rejects bad tokens', async () => {
    const collection = uniqueCollection('handshake')
    const headersSeen: Record<string, string>[] = []
    const wrappedFetch: typeof fetch = async (input, init) => {
      headersSeen.push({ ...((init?.headers ?? {}) as Record<string, string>) })
      return fetch(input, init)
    }
    const { client } = await makeClient(collection, 'doc', { fetch: wrappedFetch })
    expect(headersSeen.length).toBeGreaterThanOrEqual(1)
    expect(headersSeen[0].Authorization).toBe(`Bearer ${token}`)
    expect(headersSeen[0]['X-Dataroost-SDK']).toBe('0.1.0')
    const meta = await client.meta()
    expect(meta.protocol_version).toBe(1)
    expect(typeof meta.server_version).toBe('string')
    expect(client.configuredCollections()).toEqual([collection])
    expect(() => client.collection('not.configured')).toThrowError(DataroostError)
    try {
      client.collection('not.configured')
    } catch (error) {
      expect((error as DataroostError).code).toBe('unknown_collection')
    }

    await expect(
      createClient({
        baseUrl: server.baseUrl,
        token: 'dr_definitely-wrong-token',
        storage: sharedMemoryStorage(),
        collections: { [collection]: 'doc' },
        maxRetries: 0,
      }),
    ).rejects.toMatchObject({ code: 'auth_error' })

    await expect(
      createClient({
        baseUrl: server.baseUrl,
        token: '',
        storage: sharedMemoryStorage(),
        collections: { [collection]: 'doc' },
      }),
    ).rejects.toMatchObject({ code: 'config_error' })

    await expect(
      createClient({
        baseUrl: server.baseUrl,
        token,
        storage: sharedMemoryStorage(),
        collections: { [collection]: 'blob' as CollectionMode },
      }),
    ).rejects.toMatchObject({ code: 'config_error' })
  })

  it('rejects incompatible protocol versions and retries transient server errors', async () => {
    const collection = uniqueCollection('protocol')
    const incompatibleFetch: typeof fetch = async (input) => {
      if (String(input).endsWith('/api/v1/meta')) {
        return new Response(
          JSON.stringify({ protocol_version: 99, server_version: '9.9.9', head: 0, limits: {} }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      return new Response('{}', { status: 200 })
    }
    await expect(
      createClient({
        baseUrl: server.baseUrl,
        token,
        storage: sharedMemoryStorage(),
        collections: { [collection]: 'doc' },
        fetch: incompatibleFetch,
        maxRetries: 0,
      }),
    ).rejects.toMatchObject({ code: 'protocol_mismatch' })

    let metaCalls = 0
    const flakyFetch: typeof fetch = async (input, init) => {
      if (String(input).endsWith('/api/v1/meta')) {
        metaCalls += 1
        if (metaCalls === 1) {
          return new Response(
            JSON.stringify({ error: { code: 'internal_error', message: 'boom', details: {} } }),
            { status: 503, headers: { 'Content-Type': 'application/json' } },
          )
        }
      }
      return fetch(input, init)
    }
    const { client } = await makeClient(collection, 'doc', {
      fetch: flakyFetch,
      maxRetries: 1,
      retryBaseDelayMs: 1,
    })
    expect(metaCalls).toBe(2)
    expect((await client.meta()).protocol_version).toBe(1)
  })
})

describe('KV facade (createSyncedStorage)', () => {
  it('syncs arbitrary keys through encoding, initial seeding and bidirectional updates', async () => {
    const collection = uniqueCollection('kv-facade')
    const rawA = simpleStorage()
    const rawB = simpleStorage()
    const longUnicodeKey = `超长键-${'中文'.repeat(80)}` // > 200 UTF-8 bytes
    const initial = {
      theme: 'light',
      'path/with/slash': 'slash-value',
      'k_literal': 'starts-with-encoded-prefix',
      'with space & 符号': '值-😀',
      [longUnicodeKey]: 'long-key-value',
    }
    const storeA = await createSyncedStorage({
      collection,
      storage: adapters.localStorageAdapter({ name: 'a', storage: rawA }),
      initial,
      baseUrl: server.baseUrl,
      token,
      maxRetries: 0,
      retryBaseDelayMs: 1,
    })
    const eventsA: SyncEvent[] = []
    storeA.subscribe((event) => eventsA.push(event))
    await expect(storeA.sync()).rejects.toMatchObject({ code: 'not_initialized' })

    const initA = await storeA.initialize()
    expect(initA.alreadyInitialized).toBe(false)
    expect(initA.strategy).toBe('merge')
    expect(await storeA.entries()).toEqual(initial)
    expect(await storeA.keys()).toEqual(Object.keys(initial).sort())
    expect((await storeA.stats()).pendingCount).toBe(0)
    expect((await storeA.initialize()).alreadyInitialized).toBe(true)
    expect(eventsA.some((event) => event.type === 'synced')).toBe(true)

    const storeB = await createSyncedStorage({
      collection,
      storage: adapters.localStorageAdapter({ name: 'b', storage: rawB }),
      baseUrl: server.baseUrl,
      token,
      maxRetries: 0,
      retryBaseDelayMs: 1,
    })
    const initB = await storeB.initialize()
    expect(initB.strategy).toBe('merge')
    expect(await storeB.entries()).toEqual(initial)
    expect(await storeB.getItem('with space & 符号')).toBe('值-😀')
    expect(await storeB.getItem(longUnicodeKey)).toBe('long-key-value')
    expect(await storeB.getItem('k_literal')).toBe('starts-with-encoded-prefix')
    expect(await storeB.getItem('path/with/slash')).toBe('slash-value')
    expect(await storeB.getItem('missing')).toBeNull()

    // Bidirectional updates.
    await storeB.setItem('theme', 'dark')
    await storeB.setItem('new/key', 'new-value')
    await storeB.sync()
    await storeA.sync()
    expect(await storeA.getItem('theme')).toBe('dark')
    expect(await storeA.getItem('new/key')).toBe('new-value')

    await storeA.removeItem('path/with/slash')
    await storeA.sync()
    await storeB.sync()
    expect(await storeB.getItem('path/with/slash')).toBeNull()
    expect(await storeB.keys()).not.toContain('path/with/slash')

    await storeA.clear()
    await storeA.sync()
    await storeB.sync()
    expect(await storeA.keys()).toEqual([])
    expect(await storeB.keys()).toEqual([])
    expect(await storeB.getItem('theme')).toBeNull()
  })

  it('coalesces offline edits while a mutation is in flight and keeps LWW kv semantics', async () => {
    const collection = uniqueCollection('kv-lww')
    const storeA = await createSyncedStorage({
      collection,
      storage: sharedMemoryStorage('a'),
      baseUrl: server.baseUrl,
      token,
      maxRetries: 0,
      retryBaseDelayMs: 1,
    })
    const storeB = await createSyncedStorage({
      collection,
      storage: sharedMemoryStorage('b'),
      baseUrl: server.baseUrl,
      token,
      maxRetries: 0,
      retryBaseDelayMs: 1,
    })
    await storeA.initialize()
    await storeB.initialize()
    await storeA.setItem('k', 'base')
    await storeA.sync()
    await storeB.sync()
    expect(await storeB.getItem('k')).toBe('base')

    const conflictsB: SyncEvent[] = []
    storeB.subscribe((event) => {
      if (event.type === 'conflict') conflictsB.push(event)
    })

    await storeA.setItem('k', 'from-a')
    await storeB.setItem('k', 'from-b')
    await storeA.sync()
    await storeB.sync()
    expect(await storeB.getItem('k')).toBe('from-b')
    expect(conflictsB).toEqual([])
    await storeA.sync()
    expect(await storeA.getItem('k')).toBe('from-b')
    expect((await storeA.stats()).pendingCount).toBe(0)
    expect((await storeB.stats()).pendingCount).toBe(0)

    // Multiple local edits before sync coalesce into one pending mutation.
    await storeA.setItem('k', 'edit-1')
    await storeA.setItem('k', 'edit-2')
    await storeA.setItem('k', 'edit-3')
    const stats = await storeA.stats()
    expect(stats.pendingCount).toBe(1)
    const result = await storeA.sync()
    expect(result.pushed).toBe(1)
    await storeB.sync()
    expect(await storeB.getItem('k')).toBe('edit-3')
  })
})

describe('document conflicts and recovery', () => {
  it('creates a conflict copy for concurrent doc edits and converges both clients', async () => {
    const collection = uniqueCollection('doc-conflict')
    const { client: clientA } = await makeClient(collection, 'doc')
    const { client: clientB } = await makeClient(collection, 'doc')
    const a = clientA.collection(collection)
    const b = clientB.collection(collection)

    await a.initialize()
    await a.put('doc-1', { text: 'base' })
    await a.sync()
    await b.initialize()
    expect(await b.get('doc-1')).toEqual({ text: 'base' })

    const eventsA: SyncEvent[] = []
    const eventsB: SyncEvent[] = []
    a.subscribe((event) => eventsA.push(event))
    b.subscribe((event) => eventsB.push(event))

    await a.put('doc-1', { text: 'from-a' })
    await b.put('doc-1', { text: 'from-b' })
    const summaryA = await a.sync()
    expect(summaryA.pushed).toBe(1)
    const summaryB = await b.sync()
    expect(summaryB.conflicts).toBe(1)

    const conflictEvent = eventsB.find((event) => event.type === 'conflict')
    expect(conflictEvent).toBeDefined()
    if (conflictEvent && conflictEvent.type === 'conflict') {
      expect(conflictEvent.status).toBe('conflict')
      expect(conflictEvent.id).toBe('doc-1')
      expect(conflictEvent.localPayload).toEqual({ text: 'from-b' })
      expect(conflictEvent.serverRecord?.payload).toEqual({ text: 'from-a' })
      expect(conflictEvent.conflictId).toBeTruthy()
      expect(conflictEvent.conflictId).not.toBe('doc-1')
    }
    expect(eventsA.some((event) => event.type === 'conflict')).toBe(false)

    await a.sync()
    const liveA = await a.list()
    const liveB = await b.list()
    expect(liveA).toEqual(liveB)
    expect(liveA.map((item) => item.payload)).toContainEqual({ text: 'from-a' })
    expect(liveA.map((item) => item.payload)).toContainEqual({ text: 'from-b' })
    const conflictCopy = liveB.find((item) => item.id !== 'doc-1')
    expect(conflictCopy?.id).toContain('~conflict~')
    expect(conflictCopy?.payload).toEqual({ text: 'from-b' })
    expect((await b.stats()).pendingCount).toBe(0)
    expect((await b.getRecord('doc-1'))?.pending).toBeUndefined()
    expect((await b.getRecord('doc-1'))?.rev).toBe(2)
  })

  it('returns deleted_conflict for stale writes to a tombstone without resurrecting it', async () => {
    const collection = uniqueCollection('doc-deleted')
    const { client: clientA } = await makeClient(collection, 'doc')
    const { client: clientB } = await makeClient(collection, 'doc')
    const a = clientA.collection(collection)
    const b = clientB.collection(collection)
    await a.initialize()
    await b.initialize()
    await a.put('doc-2', { x: 1 })
    await a.sync()
    await b.sync()
    expect(await b.get('doc-2')).toEqual({ x: 1 })

    const eventsB: SyncEvent[] = []
    b.subscribe((event) => eventsB.push(event))
    await a.delete('doc-2')
    await a.sync()
    expect(await a.get('doc-2')).toBeUndefined()
    expect((await a.getRecord('doc-2'))?.deleted).toBe(true)

    await b.put('doc-2', { x: 2 })
    const summaryB = await b.sync()
    expect(summaryB.conflicts).toBe(1)
    const conflict = eventsB.find((event) => event.type === 'conflict')
    expect(conflict && conflict.type === 'conflict' ? conflict.status : null).toBe('deleted_conflict')
    if (conflict && conflict.type === 'conflict') {
      expect(conflict.serverRecord?.deleted).toBe(true)
      expect(conflict.serverRecord?.rev).toBe(2)
      expect(conflict.conflictId).toBeTruthy()
    }
    expect(await b.get('doc-2')).toBeUndefined()
    expect((await b.getRecord('doc-2'))?.deleted).toBe(true)
    const liveB = await b.list()
    expect(liveB.some((item) => item.id === 'doc-2')).toBe(false)
    const copy = liveB.find((item) => item.id.includes('~conflict~'))
    expect(copy?.payload).toEqual({ x: 2 })

    await a.sync()
    expect((await a.list()).map((item) => item.payload)).toEqual([{ x: 2 }])

    // An explicit restore based on the tombstone rev is allowed.
    await a.put('doc-2', { restored: true })
    const restoreSummary = await a.sync()
    expect(restoreSummary.conflicts).toBe(0)
    expect(await a.get('doc-2')).toEqual({ restored: true })
    await b.sync()
    expect(await b.get('doc-2')).toEqual({ restored: true })
  })
})

describe('initialize strategies', () => {
  it('requires an explicit strategy when both sides have data (doc) and supports server-wins', async () => {
    const collection = uniqueCollection('init-doc')
    const { client: serverClient } = await makeClient(collection, 'doc')
    const s = serverClient.collection(collection)
    await s.initialize()
    await s.put('shared', 'server-value')
    await s.put('only-server', { from: 'server' })
    await s.sync()

    const { client: localClient } = await makeClient(collection, 'doc')
    const l = localClient.collection(collection)
    await l.put('shared', 'local-value')
    await l.put('only-local', { from: 'local' })
    const events: SyncEvent[] = []
    l.subscribe((event) => events.push(event))

    await expect(l.initialize()).rejects.toMatchObject({ code: 'strategy_required' })
    expect(events.some((event) => event.type === 'error' && event.error.code === 'strategy_required')).toBe(true)
    expect((await l.stats()).initialized).toBe(false)
    expect(await l.get('shared')).toBe('local-value')

    const summary = await l.initialize({ strategy: 'server-wins' })
    expect(summary.strategy).toBe('server-wins')
    expect(summary.alreadyInitialized).toBe(false)
    expect((await l.stats()).initialized).toBe(true)
    const live = await l.list()
    expect(live.find((item) => item.id === 'shared')?.payload).toBe('server-value')
    expect(live.find((item) => item.id === 'only-server')?.payload).toEqual({ from: 'server' })
    expect(live.find((item) => item.id === 'only-local')).toBeUndefined()
    expect(live.some((item) => item.id.includes('~conflict~'))).toBe(false)
    expect((await l.stats()).pendingCount).toBe(0)
  })

  it('merges doc data by uploading local-only records and preserving conflicts as copies', async () => {
    const collection = uniqueCollection('init-merge-doc')
    const { client: serverClient } = await makeClient(collection, 'doc')
    const s = serverClient.collection(collection)
    await s.initialize()
    await s.put('shared', 'server-value')
    await s.sync()

    const { client: localClient } = await makeClient(collection, 'doc')
    const l = localClient.collection(collection)
    await l.put('shared', 'local-value')
    await l.put('only-local', { from: 'local' })
    const events: SyncEvent[] = []
    l.subscribe((event) => events.push(event))

    const summary = await l.initialize({ strategy: 'merge' })
    expect(summary.strategy).toBe('merge')
    expect(summary.conflictCopies).toBe(1)
    expect(summary.localOnlyUploaded).toBe(1)
    expect(summary.conflicts).toBeGreaterThanOrEqual(1)
    const live = await l.list()
    expect(live.find((item) => item.id === 'shared')?.payload).toBe('server-value')
    expect(live.find((item) => item.id === 'only-local')?.payload).toEqual({ from: 'local' })
    const copy = live.find((item) => item.id.includes('~conflict~'))
    expect(copy?.payload).toBe('local-value')
    expect(events.some((event) => event.type === 'conflict')).toBe(true)
    expect((await l.stats()).pendingCount).toBe(0)

    await s.sync()
    const serverLive = await s.list()
    expect(serverLive.map((item) => item.payload)).toContainEqual({ from: 'local' })
    expect(serverLive.map((item) => item.payload)).toContain('local-value')
  })

  it('merges kv data with local value as LWW using the server rev as base_rev', async () => {
    const collection = uniqueCollection('init-merge-kv')
    const { client: serverClient } = await makeClient(collection, 'kv')
    const s = serverClient.collection(collection)
    await s.initialize()
    await s.put('shared', 'server-value')
    await s.sync()

    const { client: localClient } = await makeClient(collection, 'kv')
    const l = localClient.collection(collection)
    await l.put('shared', 'local-value')
    const summary = await l.initialize({ strategy: 'merge' })
    expect(summary.conflictCopies).toBe(0)
    expect(summary.pushed).toBe(1)
    const live = await l.list()
    expect(live).toHaveLength(1)
    expect(live[0].payload).toBe('local-value')
    expect(live[0].rev).toBe(2)
    await s.sync()
    expect(await s.get('shared')).toBe('local-value')
  })

  it('clears pending doc mutation when payload equals the server value', async () => {
    const collection = uniqueCollection('init-identical')
    const { client: serverClient } = await makeClient(collection, 'doc')
    const s = serverClient.collection(collection)
    await s.initialize()
    await s.put('same', { identical: true })
    await s.sync()
    const headBefore = (await serverClient.meta()).head

    const { client: localClient } = await makeClient(collection, 'doc')
    const l = localClient.collection(collection)
    await l.put('same', { identical: true })
    const summary = await l.initialize({ strategy: 'merge' })
    expect(summary.conflictCopies).toBe(0)
    expect(summary.pushed).toBe(0)
    expect((await l.stats()).pendingCount).toBe(0)
    const record = await l.getRecord('same')
    expect(record?.rev).toBe(1)
    expect(record?.pending).toBeUndefined()
    expect((await serverClient.meta()).head).toBe(headBefore)
  })
})

describe('idempotency, crashes and offline behaviour', () => {
  it('reuses mutation_id after a lost response without duplicating revisions', async () => {
    const collection = uniqueCollection('idempotent')
    let droppedOnce = false
    let batchCalls = 0
    const wrappedFetch: typeof fetch = async (input, init) => {
      if (String(input).includes('/api/v1/batch')) {
        batchCalls += 1
        const response = await fetch(input, init)
        if (!droppedOnce) {
          droppedOnce = true
          throw new TypeError('simulated lost response')
        }
        return response
      }
      return fetch(input, init)
    }
    const { client, storage } = await makeClient(collection, 'doc', {
      fetch: wrappedFetch,
      maxRetries: 1,
      retryBaseDelayMs: 1,
    })
    const handle = client.collection(collection)
    await handle.initialize()
    const headBefore = (await client.meta()).head
    await handle.put('r1', { n: 1 })
    const summary = await handle.sync()
    expect(batchCalls).toBe(2)
    expect(summary.pushed).toBe(1)
    const record = (await handle.getRecord('r1')) as LocalRecord
    expect(record.rev).toBe(1)
    expect(record.seq).toBe(headBefore + 1)
    expect(record.pending).toBeUndefined()
    expect((await client.meta()).head).toBe(headBefore + 1)

    // No duplicate writes on subsequent syncs.
    await handle.sync()
    expect(batchCalls).toBe(2)

    // A fresh client with the same storage sees the same state (crash restart).
    const { client: restarted } = await makeClient(collection, 'doc', { storage })
    const restartedHandle = restarted.collection(collection)
    expect(await restartedHandle.get('r1')).toEqual({ n: 1 })
    await restartedHandle.sync()
    expect((await restartedHandle.getRecord('r1'))?.rev).toBe(1)
  })

  it('persists outbox in localStorage across a crash and resumes on the next client', async () => {
    const collection = uniqueCollection('crash-drop')
    const raw = simpleStorage()
    const adapter = adapters.localStorageAdapter({ name: 'crash', storage: raw })
    const { client: first } = await makeClient(collection, 'doc', { storage: adapter })
    const firstHandle = first.collection(collection)
    await firstHandle.initialize()
    await firstHandle.put('pending-1', { v: 1 })
    // Simulate the client crashing before any sync uploads the pending edit.
    expect((await firstHandle.stats()).pendingCount).toBe(1)

    const { client: second } = await makeClient(collection, 'doc', {
      storage: adapters.localStorageAdapter({ name: 'crash', storage: raw }),
    })
    const secondHandle = second.collection(collection)
    expect(await secondHandle.get('pending-1')).toEqual({ v: 1 })
    expect((await secondHandle.stats()).pendingCount).toBe(1)
    const summary = await secondHandle.sync()
    expect(summary.pushed).toBe(1)
    expect((await secondHandle.stats()).pendingCount).toBe(0)
    expect((await secondHandle.getRecord('pending-1'))?.rev).toBe(1)
  })

  it('keeps local edits queued through network failures and syncs after recovery', async () => {
    const collection = uniqueCollection('offline')
    let offline = false
    const wrappedFetch: typeof fetch = async (input, init) => {
      if (offline && !String(input).endsWith('/api/v1/meta')) {
        throw new TypeError('network down')
      }
      return fetch(input, init)
    }
    const { client } = await makeClient(collection, 'doc', { fetch: wrappedFetch })
    const handle = client.collection(collection)
    await handle.initialize()
    const events: SyncEvent[] = []
    handle.subscribe((event) => events.push(event))

    offline = true
    await handle.put('offline-1', { draft: true })
    await expect(handle.sync()).rejects.toMatchObject({ code: 'network_error' })
    expect(await handle.get('offline-1')).toEqual({ draft: true })
    const stats = await handle.stats()
    expect(stats.pendingCount).toBe(1)
    expect(stats.recordCount).toBe(1)
    expect(events.some((event) => event.type === 'error' && event.error.code === 'network_error')).toBe(true)

    offline = false
    const summary = await handle.sync()
    expect(summary.pushed).toBe(1)
    expect((await handle.stats()).pendingCount).toBe(0)
    expect((await handle.getRecord('offline-1'))?.rev).toBe(1)
    expect(events.some((event) => event.type === 'synced' && event.pushed === 1)).toBe(true)
  })

  it('marks non-retryable validation errors as failed and does not resend until edited', async () => {
    const collection = uniqueCollection('failed-item')
    let batchCalls = 0
    const wrappedFetch: typeof fetch = async (input, init) => {
      if (String(input).includes('/api/v1/batch')) batchCalls += 1
      return fetch(input, init)
    }
    const { client } = await makeClient(collection, 'doc', { fetch: wrappedFetch })
    const handle = client.collection(collection)
    await handle.initialize()
    const events: SyncEvent[] = []
    handle.subscribe((event) => events.push(event))

    await handle.put('too-big', 'x'.repeat(300_000))
    const summary = await handle.sync()
    expect(summary.pushed).toBe(0)
    expect(events.some((event) => event.type === 'error' && event.error.code === 'payload_too_large')).toBe(true)
    let stats = await handle.stats()
    expect(stats.failedCount).toBe(1)
    expect(stats.pendingCount).toBe(0)
    expect((await handle.getRecord('too-big'))?.failed).toBe(true)
    expect(batchCalls).toBe(1)

    // Failed entries are not retried automatically.
    await handle.sync()
    expect(batchCalls).toBe(1)
    expect((await handle.stats()).failedCount).toBe(1)

    // Editing the record replaces the failed pending mutation.
    await handle.put('too-big', { small: true })
    stats = await handle.stats()
    expect(stats.failedCount).toBe(0)
    expect(stats.pendingCount).toBe(1)
    const fixed = await handle.sync()
    expect(fixed.pushed).toBe(1)
    expect(await handle.get('too-big')).toEqual({ small: true })
    expect((await handle.stats()).failedCount).toBe(0)
  })

  it('validates record ids and JSON payloads locally', async () => {
    const collection = uniqueCollection('local-validation')
    const { client } = await makeClient(collection, 'doc')
    const handle = client.collection(collection)
    await handle.initialize()

    for (const badId of ['', 'a/b', 'line\nbreak', 'x'.repeat(201), '中'.repeat(70)]) {
      await expect(handle.put(badId, 1)).rejects.toMatchObject({ code: 'invalid_id' })
    }
    const cyclic: Record<string, unknown> = {}
    cyclic.self = cyclic
    for (const badPayload of [
      Number.NaN,
      Number.POSITIVE_INFINITY,
      undefined,
      () => 1,
      new Date(),
      cyclic,
      { nested: [1, undefined] },
    ]) {
      await expect(handle.put('x', badPayload as JsonValue)).rejects.toMatchObject({
        code: 'invalid_payload',
      })
    }
    expect((await handle.list()).length).toBe(0)
    await handle.put('valid-1', { nested: [1, 'two', null, { 中文: 'ok' }] })
    expect(await handle.get('valid-1')).toEqual({ nested: [1, 'two', null, { 中文: 'ok' }] })
  })

  it('enforces collection whitelists through the server', async () => {
    const allowed = uniqueCollection('allowed')
    const forbidden = uniqueCollection('forbidden')
    const restrictedToken = server.token('restricted', [allowed])
    const { client } = await makeClient(allowed, 'doc', {
      token: restrictedToken,
      collections: { [allowed]: 'doc', [forbidden]: 'doc' },
    })
    await client.collection(allowed).initialize()
    const events: SyncEvent[] = []
    client.subscribe((event) => events.push(event))
    await expect(client.collection(forbidden).initialize()).rejects.toMatchObject({
      code: 'forbidden',
    })
    expect(events.some((event) => event.type === 'error' && event.error.code === 'forbidden')).toBe(true)
  })
})

describe('resync_required flows', () => {
  it('rebuilds a clean client after tombstones were cleaned up by the server', async () => {
    const collection = uniqueCollection('resync-clean')
    const { client: clientA } = await makeClient(collection, 'doc')
    const { client: clientB } = await makeClient(collection, 'doc')
    const a = clientA.collection(collection)
    const b = clientB.collection(collection)
    await a.initialize()
    await a.put('r1', { state: 'alive' })
    await a.sync()
    await b.initialize()
    expect(await b.get('r1')).toEqual({ state: 'alive' })
    const cursorB = (await b.stats()).cursorSince
    expect(cursorB).toBe((await clientA.meta()).head)

    await a.delete('r1')
    await a.sync()
    const headAfterDelete = (await clientA.meta()).head
    expect(headAfterDelete).toBeGreaterThan(cursorB)
    // Simulate retention cleanup of the tombstone + watermark advance.
    server.sql(
      `DELETE FROM record_versions WHERE collection = '${collection}' AND record_id = 'r1'; ` +
        `DELETE FROM records WHERE collection = '${collection}' AND id = 'r1'; ` +
        `UPDATE meta SET value = '${headAfterDelete}' WHERE key = 'tombstone_watermark';`,
    )

    const eventsB: SyncEvent[] = []
    b.subscribe((event) => eventsB.push(event))
    const summary = await b.sync()
    expect(summary.resynced).toBe(true)
    expect(await b.get('r1')).toBeUndefined()
    expect(await b.getRecord('r1')).toBeUndefined()
    expect((await b.list()).length).toBe(0)
    expect((await b.stats()).cursorSince).toBe(headAfterDelete)
    expect((await b.stats()).initialized).toBe(true)
    const synced = eventsB.find((event) => event.type === 'synced')
    expect(synced && synced.type === 'synced' ? synced.resynced : false).toBe(true)

    // Client A's cursor equals the watermark and stays valid.
    expect((await a.stats()).cursorSince).toBe(headAfterDelete)
    const summaryA = await a.sync()
    expect(summaryA.resynced).toBe(false)
  })

  it('preserves dirty local edits during resync as conflict copies when the record vanished', async () => {
    const collection = uniqueCollection('resync-dirty')
    const { client: clientA } = await makeClient(collection, 'doc')
    const { client: clientB } = await makeClient(collection, 'doc')
    const a = clientA.collection(collection)
    const b = clientB.collection(collection)
    await a.initialize()
    await a.put('r1', { v: 1 })
    await a.sync()
    await b.initialize()
    const cursorB = (await b.stats()).cursorSince
    expect(cursorB).toBe((await clientA.meta()).head)

    // B edits offline based on rev 1.
    await b.put('r1', { v: 2, by: 'b' })
    // Server forgets r1 (simulating tombstone cleanup) and advances watermark.
    server.sql(
      `DELETE FROM record_versions WHERE collection = '${collection}' AND record_id = 'r1'; ` +
        `DELETE FROM records WHERE collection = '${collection}' AND id = 'r1'; ` +
        `UPDATE meta SET value = '${cursorB + 1}' WHERE key = 'tombstone_watermark';`,
    )

    const events: SyncEvent[] = []
    b.subscribe((event) => events.push(event))
    const summary = await b.sync()
    expect(summary.resynced).toBe(true)
    expect(summary.conflicts).toBeGreaterThanOrEqual(1)
    const conflict = events.find((event) => event.type === 'conflict')
    expect(conflict).toBeDefined()
    if (conflict && conflict.type === 'conflict') {
      expect(conflict.id).toBe('r1')
      expect(conflict.serverRecord).toBeNull()
      expect(conflict.conflictId).toBeTruthy()
    }
    // Original record is gone locally; the local payload survived as a conflict copy.
    expect(await b.getRecord('r1')).toBeUndefined()
    const live = await b.list()
    expect(live).toHaveLength(1)
    expect(live[0].id).toContain('~conflict~')
    expect(live[0].payload).toEqual({ v: 2, by: 'b' })
    expect((await b.stats()).pendingCount).toBe(0)

    // The conflict copy reached the server and is visible to a fresh client.
    const { client: clientC } = await makeClient(collection, 'doc')
    const c = clientC.collection(collection)
    await c.initialize()
    expect((await c.list()).map((item) => item.payload)).toEqual([{ v: 2, by: 'b' }])
  })
})

describe('IndexedDB adapter with a real server', () => {
  it('persists records, outbox and cursor across client instances', async () => {
    const collection = uniqueCollection('idb-real')
    const factory = new IDBFactory()
    const makeAdapter = () => adapters.indexedDBAdapter({ name: 'idb-client', indexedDB: factory })
    const { client: first } = await makeClient(collection, 'doc', { storage: makeAdapter() })
    const firstHandle = first.collection(collection)
    await firstHandle.initialize()
    await firstHandle.put('idb-1', { ok: true })
    await firstHandle.sync()
    await firstHandle.put('idb-2', { pending: true })

    const { client: second } = await makeClient(collection, 'doc', { storage: makeAdapter() })
    const secondHandle = second.collection(collection)
    expect(await secondHandle.get('idb-1')).toEqual({ ok: true })
    expect(await secondHandle.get('idb-2')).toEqual({ pending: true })
    expect((await secondHandle.stats()).pendingCount).toBe(1)
    const summary = await secondHandle.sync()
    expect(summary.pushed).toBe(1)
    expect((await secondHandle.getRecord('idb-2'))?.rev).toBe(1)
    expect((await secondHandle.stats()).pendingCount).toBe(0)
  })
})

describe('sync() across multiple collections', () => {
  it('pulls and pushes all initialized configured collections', async () => {
    const docCollection = uniqueCollection('multi-doc')
    const kvCollection = uniqueCollection('multi-kv')
    const { client } = await makeClient(docCollection, 'doc', {
      collections: { [docCollection]: 'doc', [kvCollection]: 'kv' },
    })
    const docHandle = client.collection(docCollection)
    const kvHandle = client.collection(kvCollection)
    await docHandle.initialize()
    await kvHandle.initialize()
    // A collection that is not initialized is skipped by client.sync().
    const uninitialized = uniqueCollection('multi-skip')
    const { client: client2 } = await makeClient(uninitialized, 'doc', {
      collections: {
        [uninitialized]: 'doc',
        [docCollection]: 'doc',
        [kvCollection]: 'kv',
      },
    })
    await client2.collection(docCollection).initialize()
    await client2.collection(kvCollection).initialize()
    await docHandle.put('d1', { n: 1 })
    await kvHandle.put('k1', 'v1')
    await client.sync()
    const summary = await client2.sync()
    expect(Object.keys(summary.collections).sort()).toEqual([docCollection, kvCollection].sort())
    expect(await client2.collection(docCollection).get('d1')).toEqual({ n: 1 })
    expect(await client2.collection(kvCollection).get('k1')).toBe('v1')
  })
})
