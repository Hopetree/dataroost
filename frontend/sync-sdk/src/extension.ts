import type { DataroostClient } from './engine'
import { toDataroostError, type DataroostError } from './errors'
import type { ChromeStorageAreaLike, ChromeLike } from './adapters/chromeStorage'
import type { SyncEvent, SyncSummary } from './types'

export interface ChromeAlarmLike {
  name: string
}

export interface ChromeAlarmsLike {
  create(name: string, alarmInfo: { periodInMinutes?: number; delayInMinutes?: number }): void | Promise<void>
  clear(name: string): void | Promise<boolean>
  onAlarm?: {
    addListener(listener: (alarm: ChromeAlarmLike) => void): void
    removeListener?(listener: (alarm: ChromeAlarmLike) => void): void
  }
}

export interface ChromeEventLike<T extends unknown[]> {
  addListener(listener: (...args: T) => void): void
  removeListener?(listener: (...args: T) => void): void
}

export interface ChromeStorageChanges {
  [key: string]: { oldValue?: unknown; newValue?: unknown }
}

export interface ChromeExtensionLike extends ChromeLike {
  storage?: {
    local?: ChromeStorageAreaLike
    onChanged?: ChromeEventLike<[ChromeStorageChanges, string]>
  }
  alarms?: ChromeAlarmsLike
  runtime?: ChromeLike['runtime'] & {
    onInstalled?: ChromeEventLike<[unknown]>
    onStartup?: ChromeEventLike<[]>
  }
}

export interface ExtensionSyncOptions {
  client: DataroostClient
  /** Optional chrome API object; defaults to globalThis.chrome. */
  chrome?: ChromeExtensionLike
  /** Alarm name, defaults to `dataroost-sync`. */
  alarmName?: string
  /** Periodic sync interval in minutes (Chrome minimum is 0.5; default 5). */
  periodInMinutes?: number
  /** Debounce delay for storage change triggers in milliseconds (default 1500). */
  debounceMs?: number
  /** Storage keys to watch; default watches keys outside the `dataroost:` namespace. */
  watchKeys?: string[]
  /** Optional event callback for sync/conflict/error events. */
  onEvent?: (event: SyncEvent) => void
  /** Optional error callback for background sync failures. */
  onError?: (error: DataroostError) => void
  /**
   * Trigger an immediate sync inside `start()` (default true). Set to false
   * when a service worker registers its own synchronous wake handlers and
   * wants to control when the first sync happens.
   */
  initialSync?: boolean
}

export interface ExtensionSyncController {
  /** Register listeners, create the periodic alarm and trigger an initial sync. */
  start(): void
  /** Remove listeners, clear timers and the alarm. */
  stop(): void
  /** Run a sync immediately; concurrent calls share the same promise. */
  syncNow(): Promise<SyncSummary>
  /** Schedule a debounced sync (used by storage.onChanged triggers). */
  scheduleSync(): void
}

/**
 * Browser-extension trigger wrapper for MV3 service workers or MV2 background
 * pages. It wires startup/install, chrome.storage.onChanged (debounced),
 * chrome.alarms and manual calls into `client.sync()`. All state lives in the
 * SDK storage adapter, so it survives service-worker suspension.
 */
export function createExtensionSync(options: ExtensionSyncOptions): ExtensionSyncController {
  const resolvedChrome =
    options.chrome ??
    (typeof globalThis !== 'undefined'
      ? (globalThis as { chrome?: ChromeExtensionLike }).chrome
      : undefined)
  if (!resolvedChrome) {
    throw new Error('chrome API 不可用：请在浏览器扩展环境中调用 createExtensionSync')
  }
  const chromeApi: ChromeExtensionLike = resolvedChrome
  const alarmName = options.alarmName ?? 'dataroost-sync'
  const periodInMinutes = Math.max(0.5, options.periodInMinutes ?? 5)
  const debounceMs = Math.max(0, options.debounceMs ?? 1500)
  const watchKeys = options.watchKeys

  let started = false
  let debounceTimer: ReturnType<typeof setTimeout> | null = null
  let running: Promise<SyncSummary> | null = null
  let unsubscribe: (() => void) | null = null

  const onInstalled = (): void => {
    void syncNow().catch(() => undefined)
  }
  const onStartup = (): void => {
    void syncNow().catch(() => undefined)
  }
  const onAlarm = (alarm: ChromeAlarmLike): void => {
    if (alarm && alarm.name === alarmName) {
      void syncNow().catch(() => undefined)
    }
  }
  const onChanged = (changes: ChromeStorageChanges, areaName: string): void => {
    if (areaName !== 'local') return
    const keys = Object.keys(changes)
    const relevant = keys.some((key) => {
      if (watchKeys) return watchKeys.includes(key)
      return !key.startsWith('dataroost:')
    })
    if (relevant) scheduleSync()
  }

  function syncNow(): Promise<SyncSummary> {
    if (running) return running
    running = options.client
      .sync()
      .catch((error: unknown) => {
        const dataroostError = toDataroostError(error)
        options.onError?.(dataroostError)
        throw dataroostError
      })
      .finally(() => {
        running = null
      })
    return running
  }

  function scheduleSync(): void {
    if (debounceTimer !== null) clearTimeout(debounceTimer)
    if (debounceMs === 0) {
      void syncNow().catch(() => undefined)
      return
    }
    debounceTimer = setTimeout(() => {
      debounceTimer = null
      void syncNow().catch(() => undefined)
    }, debounceMs)
  }

  function start(): void {
    if (started) return
    started = true
    if (options.onEvent) unsubscribe = options.client.subscribe(options.onEvent)

    const runtime = chromeApi.runtime
    runtime?.onInstalled?.addListener(onInstalled)
    runtime?.onStartup?.addListener(onStartup)

    const onChangedEvent = chromeApi.storage?.onChanged
    onChangedEvent?.addListener(onChanged)

    const alarms = chromeApi.alarms
    alarms?.onAlarm?.addListener(onAlarm)
    if (alarms) {
      try {
        void alarms.create(alarmName, { periodInMinutes })
      } catch {
        // Alarms are best-effort; startup/change triggers still work.
      }
    }

    // Service-worker wake / background startup triggers an immediate sync.
    if (options.initialSync !== false) {
      void syncNow().catch(() => undefined)
    }
  }

  function stop(): void {
    if (!started) return
    started = false
    if (debounceTimer !== null) {
      clearTimeout(debounceTimer)
      debounceTimer = null
    }
    unsubscribe?.()
    unsubscribe = null

    const runtime = chromeApi.runtime
    runtime?.onInstalled?.removeListener?.(onInstalled)
    runtime?.onStartup?.removeListener?.(onStartup)
    chromeApi.storage?.onChanged?.removeListener?.(onChanged)
    chromeApi.alarms?.onAlarm?.removeListener?.(onAlarm)
    if (chromeApi.alarms) {
      try {
        void chromeApi.alarms.clear(alarmName)
      } catch {
        // ignore cleanup failures
      }
    }
  }

  return { start, stop, syncNow, scheduleSync }
}
