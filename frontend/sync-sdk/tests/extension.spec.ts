import { afterEach, describe, expect, it, vi } from 'vitest'
import { createExtensionSync, type ChromeExtensionLike } from '../src/extension'
import type { DataroostClient } from '../src/engine'
import type { SyncListener } from '../src/types'

function fakeChrome() {
  const listeners = {
    installed: [] as Array<(details: unknown) => void>,
    startup: [] as Array<() => void>,
    changed: [] as Array<(changes: Record<string, unknown>, area: string) => void>,
    alarm: [] as Array<(alarm: { name: string }) => void>,
  }
  const create = vi.fn()
  const clear = vi.fn()
  const chrome: ChromeExtensionLike = {
    storage: {
      onChanged: {
        addListener: (listener) => listeners.changed.push(listener),
        removeListener: (listener) => {
          const index = listeners.changed.indexOf(listener)
          if (index >= 0) listeners.changed.splice(index, 1)
        },
      },
    },
    alarms: {
      create,
      clear,
      onAlarm: {
        addListener: (listener) => listeners.alarm.push(listener),
        removeListener: (listener) => {
          const index = listeners.alarm.indexOf(listener)
          if (index >= 0) listeners.alarm.splice(index, 1)
        },
      },
    },
    runtime: {
      onInstalled: {
        addListener: (listener) => listeners.installed.push(listener),
        removeListener: (listener) => {
          const index = listeners.installed.indexOf(listener)
          if (index >= 0) listeners.installed.splice(index, 1)
        },
      },
      onStartup: {
        addListener: (listener) => listeners.startup.push(listener),
        removeListener: (listener) => {
          const index = listeners.startup.indexOf(listener)
          if (index >= 0) listeners.startup.splice(index, 1)
        },
      },
    },
  }
  return { chrome, listeners, create, clear }
}

function fakeClient() {
  let pending: Array<(value: unknown) => void> = []
  let rejectNext: Error | null = null
  let manualNext = false
  const listeners = new Set<SyncListener>()
  const sync = vi.fn(() => {
    if (rejectNext) {
      const error = rejectNext
      rejectNext = null
      return Promise.reject(error)
    }
    if (manualNext) {
      manualNext = false
      return new Promise((resolve) => {
        pending.push(resolve)
      })
    }
    return Promise.resolve({ collections: {} })
  })
  const client = {
    sync,
    subscribe: (listener: SyncListener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
  } as unknown as DataroostClient
  return {
    client,
    sync,
    rejectNextWith: (error: Error) => {
      rejectNext = error
    },
    deferNext: () => {
      manualNext = true
    },
    resolvePending: (value: unknown = { collections: {} }) => {
      const resolvers = pending
      pending = []
      for (const resolve of resolvers) resolve(value)
    },
    listeners,
  }
}

const flush = async (): Promise<void> => {
  await Promise.resolve()
  await Promise.resolve()
  await Promise.resolve()
}

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('createExtensionSync', () => {
  it('creates a periodic alarm and triggers sync on start/install/startup/alarm', async () => {
    vi.useFakeTimers()
    const { chrome, listeners, create } = fakeChrome()
    const fake = fakeClient()
    const onError = vi.fn()

    fake.rejectNextWith(new Error('not yet'))
    const controller = createExtensionSync({
      client: fake.client,
      chrome,
      alarmName: 'my-sync',
      periodInMinutes: 2,
      onError,
    })
    controller.start()
    expect(create).toHaveBeenCalledWith('my-sync', { periodInMinutes: 2 })
    expect(fake.sync).toHaveBeenCalledTimes(1)
    await flush()
    expect(onError).toHaveBeenCalledTimes(1)

    listeners.installed[0]({ reason: 'install' })
    await flush()
    expect(fake.sync).toHaveBeenCalledTimes(2)
    listeners.startup[0]()
    await flush()
    expect(fake.sync).toHaveBeenCalledTimes(3)
    listeners.alarm[0]({ name: 'other-alarm' })
    await flush()
    expect(fake.sync).toHaveBeenCalledTimes(3)
    listeners.alarm[0]({ name: 'my-sync' })
    await flush()
    expect(fake.sync).toHaveBeenCalledTimes(4)
    controller.stop()
  })

  it('debounces storage.onChanged and ignores the SDK reserved namespace', async () => {
    vi.useFakeTimers()
    const { chrome, listeners } = fakeChrome()
    const fake = fakeClient()
    const controller = createExtensionSync({
      client: fake.client,
      chrome,
      debounceMs: 500,
    })
    controller.start()
    await flush()
    expect(fake.sync).toHaveBeenCalledTimes(1)

    // Changes inside the SDK reserved prefix are ignored.
    listeners.changed[0]({ 'dataroost:ext:state': { newValue: 'x' } }, 'local')
    await vi.advanceTimersByTimeAsync(1000)
    expect(fake.sync).toHaveBeenCalledTimes(1)

    // Business keys are debounced into a single sync call.
    listeners.changed[0]({ notes: { newValue: 'a' } }, 'local')
    listeners.changed[0]({ theme: { newValue: 'dark' } }, 'local')
    await vi.advanceTimersByTimeAsync(499)
    expect(fake.sync).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    await flush()
    expect(fake.sync).toHaveBeenCalledTimes(2)

    // Changes in other areas are ignored.
    listeners.changed[0]({ notes: { newValue: 'b' } }, 'sync')
    await vi.advanceTimersByTimeAsync(600)
    expect(fake.sync).toHaveBeenCalledTimes(2)
    controller.stop()
  })

  it('honours watchKeys, shares concurrent sync promises and cleans up on stop', async () => {
    const { chrome, listeners, clear } = fakeChrome()
    const fake = fakeClient()
    const controller = createExtensionSync({
      client: fake.client,
      chrome,
      debounceMs: 0,
      watchKeys: ['theme'],
    })
    controller.start()
    expect(fake.sync).toHaveBeenCalledTimes(1)
    await flush()

    listeners.changed[0]({ notes: { newValue: 'ignored' } }, 'local')
    await flush()
    expect(fake.sync).toHaveBeenCalledTimes(1)
    listeners.changed[0]({ theme: { newValue: 'dark' } }, 'local')
    await flush()
    expect(fake.sync).toHaveBeenCalledTimes(2)

    // Concurrent syncNow calls share the same in-flight promise.
    fake.deferNext()
    const first = controller.syncNow()
    const second = controller.syncNow()
    expect(first).toBe(second)
    expect(fake.sync).toHaveBeenCalledTimes(3)
    fake.resolvePending({ collections: {} })
    await expect(first).resolves.toEqual({ collections: {} })
    await flush()

    controller.stop()
    expect(clear).toHaveBeenCalledWith('dataroost-sync')
    expect(listeners.changed.length).toBe(0)
    expect(listeners.alarm.length).toBe(0)
    expect(listeners.installed.length).toBe(0)
    expect(listeners.startup.length).toBe(0)
    expect(fake.listeners.size).toBe(0)
  })

  it('throws clearly when chrome API is missing and forwards sync events', async () => {
    const fake = fakeClient()
    const originalChrome = (globalThis as { chrome?: unknown }).chrome
    try {
      Object.defineProperty(globalThis, 'chrome', { value: undefined, configurable: true })
      expect(() => createExtensionSync({ client: fake.client })).toThrow(/chrome API/)
    } finally {
      if (originalChrome !== undefined) {
        Object.defineProperty(globalThis, 'chrome', { value: originalChrome, configurable: true })
      }
    }

    const { chrome } = fakeChrome()
    const events: unknown[] = []
    const controller = createExtensionSync({
      client: fake.client,
      chrome,
      onEvent: (event) => events.push(event),
    })
    controller.start()
    await flush()
    for (const listener of fake.listeners) {
      listener({
        type: 'synced',
        collection: 'c',
        pulled: 0,
        pushed: 0,
        conflicts: 0,
        resynced: false,
        at: 'x',
      })
    }
    expect(events).toHaveLength(1)
    await controller.syncNow()
    controller.stop()
  })
})
