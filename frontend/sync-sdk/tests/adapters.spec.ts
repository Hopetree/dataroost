import { IDBFactory } from 'fake-indexeddb'
import { describe, expect, it, vi } from 'vitest'
import {
  chromeStorageAdapter,
  indexedDBAdapter,
  localStorageAdapter,
  memoryAdapter,
  type ChromeStorageAreaLike,
  type StorageLike,
} from '../src/adapters'
import { emptyState } from '../src/state'
import type { ClientState } from '../src/types'

function sampleState(): ClientState {
  const state = emptyState()
  state.records['todo.tasks\u0000task-1'] = {
    collection: 'todo.tasks',
    id: 'task-1',
    payload: { title: '写方案', done: false },
    deleted: false,
    rev: 3,
    seq: 12,
    updated_at: '2026-12-25T08:00:00.000Z',
    updated_by: 'cl_test',
    pending: true,
    updated_locally_at: '2026-12-25T08:01:00.000Z',
  }
  state.records['todo.tasks\u0000task-2'] = {
    collection: 'todo.tasks',
    id: 'task-2',
    payload: null,
    deleted: true,
    rev: 2,
    seq: 11,
    updated_at: '2026-12-25T07:00:00.000Z',
    updated_by: 'admin',
  }
  state.outbox = [
    {
      mutation_id: 'm_first',
      collection: 'todo.tasks',
      id: 'task-1',
      op: 'put',
      base_rev: 3,
      payload: { title: '写方案', done: false },
      created_at: '2026-12-25T08:01:00.000Z',
      local_edit_seq: 1,
    },
    {
      mutation_id: 'm_second',
      collection: 'todo.tasks',
      id: 'task-2',
      op: 'delete',
      base_rev: 2,
      created_at: '2026-12-25T08:02:00.000Z',
      local_edit_seq: 2,
    },
  ]
  state.cursors['todo.tasks'] = { since: 12, initialized: true }
  state.meta.editSeq = 2
  return state
}

function fakeLocalStorage(): StorageLike & { data: Map<string, string>; setItem: ReturnType<typeof vi.fn> } {
  const data = new Map<string, string>()
  const setItem = vi.fn((key: string, value: string) => {
    data.set(key, value)
  })
  return {
    data,
    setItem,
    getItem: (key: string) => data.get(key) ?? null,
    removeItem: (key: string) => {
      data.delete(key)
    },
  }
}

describe('memoryAdapter', () => {
  it('returns null when empty and round-trips isolated clones', async () => {
    const adapter = memoryAdapter({ name: 'test' })
    expect(await adapter.read()).toBeNull()
    const state = sampleState()
    await adapter.write(state)
    state.records['todo.tasks\u0000task-1'].rev = 999
    const loaded = await adapter.read()
    expect(loaded?.records['todo.tasks\u0000task-1'].rev).toBe(3)
    if (loaded) loaded.meta.editSeq = 100
    expect((await adapter.read())?.meta.editSeq).toBe(2)
  })
})

describe('localStorageAdapter', () => {
  it('writes the whole state with a single setItem under a prefixed key', async () => {
    const storage = fakeLocalStorage()
    const adapter = localStorageAdapter({ name: 'todo', storage })
    expect(await adapter.read()).toBeNull()
    const state = sampleState()
    await adapter.write(state)
    expect(storage.setItem).toHaveBeenCalledTimes(1)
    expect(storage.setItem.mock.calls[0][0]).toBe('dataroost:todo:state')
    const loaded = await adapter.read()
    expect(loaded).toEqual(state)
  })

  it('supports a custom prefix and reports corrupt state as storage_error', async () => {
    const storage = fakeLocalStorage()
    const adapter = localStorageAdapter({ name: 'x', storage, prefix: 'myapp:' })
    await adapter.write(emptyState())
    expect([...storage.data.keys()]).toEqual(['myapp:x:state'])
    storage.data.set('myapp:x:state', '{broken json')
    await expect(adapter.read()).rejects.toMatchObject({ code: 'storage_error' })
  })

  it('reports missing storage and quota failures as storage_error', async () => {
    const missing = localStorageAdapter({ name: 'x', storage: undefined })
    const original = (globalThis as { localStorage?: unknown }).localStorage
    try {
      Object.defineProperty(globalThis, 'localStorage', { value: undefined, configurable: true })
      await expect(missing.read()).rejects.toMatchObject({ code: 'storage_error' })
    } finally {
      if (original !== undefined) {
        Object.defineProperty(globalThis, 'localStorage', { value: original, configurable: true })
      }
    }
    const failing: StorageLike = {
      getItem: () => null,
      setItem: () => {
        throw new Error('QuotaExceededError')
      },
    }
    const adapter = localStorageAdapter({ name: 'quota', storage: failing })
    await expect(adapter.write(emptyState())).rejects.toMatchObject({ code: 'storage_error' })
  })
})

describe('indexedDBAdapter', () => {
  it('round-trips records, outbox (edit order), cursors and meta in one transaction', async () => {
    const factory = new IDBFactory()
    const adapter = indexedDBAdapter({ name: 'todo', indexedDB: factory })
    expect(await adapter.read()).toBeNull()

    const state = sampleState()
    await adapter.write(state)
    const loaded = await adapter.read()
    expect(loaded).toEqual(state)
    expect(loaded?.outbox.map((item) => item.mutation_id)).toEqual(['m_first', 'm_second'])
    expect(loaded?.cursors['todo.tasks']).toEqual({ since: 12, initialized: true })
    expect(loaded?.meta.editSeq).toBe(2)

    // A second write fully replaces the previous state (clear + put in one tx).
    const next = emptyState()
    next.meta.editSeq = 5
    await adapter.write(next)
    const replaced = await adapter.read()
    expect(Object.keys(replaced?.records ?? {})).toEqual([])
    expect(replaced?.outbox).toEqual([])
    expect(replaced?.meta.editSeq).toBe(5)
  })

  it('shares state between adapters with the same database name and factory', async () => {
    const factory = new IDBFactory()
    const first = indexedDBAdapter({ name: 'shared', indexedDB: factory })
    await first.write(sampleState())
    const second = indexedDBAdapter({ name: 'shared', indexedDB: factory })
    expect((await second.read())?.meta.editSeq).toBe(2)
  })

  it('returns storage_error when IndexedDB is unavailable', async () => {
    const adapter = indexedDBAdapter({ name: 'none', indexedDB: undefined })
    const original = (globalThis as { indexedDB?: unknown }).indexedDB
    try {
      Object.defineProperty(globalThis, 'indexedDB', { value: undefined, configurable: true })
      await expect(adapter.read()).rejects.toMatchObject({ code: 'storage_error' })
    } finally {
      if (original !== undefined) {
        Object.defineProperty(globalThis, 'indexedDB', { value: original, configurable: true })
      }
    }
  })
})

function callbackArea(store: Map<string, unknown>, failWith?: string): ChromeStorageAreaLike {
  return {
    get(keys, callback) {
      const list = Array.isArray(keys) ? keys : keys ? [keys] : [...store.keys()]
      const result: Record<string, unknown> = {}
      for (const key of list) if (store.has(key)) result[key] = store.get(key)
      callback?.(result)
    },
    set(items, callback) {
      if (failWith) throw new Error(failWith)
      for (const [key, value] of Object.entries(items)) store.set(key, value)
      callback?.()
    },
  }
}

describe('chromeStorageAdapter', () => {
  it('stores the state in one reserved key with a single set call (callback API)', async () => {
    const store = new Map<string, unknown>()
    const area = callbackArea(store)
    const setSpy = vi.spyOn(area, 'set')
    const adapter = chromeStorageAdapter({ name: 'ext', area })
    expect(await adapter.read()).toBeNull()

    const state = sampleState()
    await adapter.write(state)
    expect(setSpy).toHaveBeenCalledTimes(1)
    expect(Object.keys(Object.fromEntries(store))).toEqual(['dataroost:ext:state'])
    const raw = store.get('dataroost:ext:state')
    expect(typeof raw).toBe('string')
    expect(await adapter.read()).toEqual(state)
  })

  it('supports promise-based chrome.storage areas', async () => {
    const store = new Map<string, unknown>()
    const area: ChromeStorageAreaLike = {
      async get(keys) {
        const list = Array.isArray(keys) ? keys : keys ? [keys] : [...store.keys()]
        const result: Record<string, unknown> = {}
        for (const key of list) if (store.has(key)) result[key] = store.get(key)
        return result
      },
      async set(items) {
        for (const [key, value] of Object.entries(items)) store.set(key, value)
      },
    }
    const adapter = chromeStorageAdapter({ name: 'promise', area })
    await adapter.write(sampleState())
    expect((await adapter.read())?.meta.editSeq).toBe(2)
  })

  it('ignores unrelated business keys and reports errors as storage_error', async () => {
    const store = new Map<string, unknown>()
    store.set('theme', 'dark')
    const adapter = chromeStorageAdapter({ name: 'ext', area: callbackArea(store) })
    expect(await adapter.read()).toBeNull()
    await adapter.write(emptyState())
    expect(store.get('theme')).toBe('dark')
    expect(store.has('dataroost:ext:state')).toBe(true)

    const failing = chromeStorageAdapter({
      name: 'ext',
      area: { get: (_k, cb) => cb?.({}), set: () => { throw new Error('QUOTA_BYTES exceeded') } },
    })
    await expect(failing.write(emptyState())).rejects.toMatchObject({ code: 'storage_error' })

    const badState = chromeStorageAdapter({
      name: 'ext',
      area: { get: (_k, cb) => cb?.({ 'dataroost:ext:state': 'not json' }), set: () => undefined },
    })
    await expect(badState.read()).rejects.toMatchObject({ code: 'storage_error' })

    const missing: ChromeStorageAreaLike = {
      get: () => undefined,
      set: () => undefined,
    }
    void missing
    const noChromeAdapter = chromeStorageAdapter({ name: 'x', area: undefined })
    const original = (globalThis as { chrome?: unknown }).chrome
    try {
      Object.defineProperty(globalThis, 'chrome', { value: undefined, configurable: true })
      await expect(noChromeAdapter.read()).rejects.toMatchObject({ code: 'storage_error' })
    } finally {
      if (original !== undefined) {
        Object.defineProperty(globalThis, 'chrome', { value: original, configurable: true })
      }
    }
  })
})
