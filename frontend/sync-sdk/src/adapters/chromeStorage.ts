import { DataroostError } from '../errors'
import { cloneState } from '../state'
import type { ClientState, StorageAdapter } from '../types'

export interface ChromeStorageAreaLike {
  get(
    keys: string | string[] | null,
    callback?: (items: Record<string, unknown>) => void,
  ): void | Promise<Record<string, unknown>>
  set(
    items: Record<string, unknown>,
    callback?: () => void,
  ): void | Promise<void>
}

export interface ChromeLike {
  storage?: {
    local?: ChromeStorageAreaLike
  }
  runtime?: {
    lastError?: { message?: string } | undefined
  }
}

export interface ChromeStorageAdapterOptions {
  /** Client name; the state is stored under `dataroost:<name>:state`. */
  name?: string
  /** chrome.storage.local-compatible area (defaults to globalThis.chrome.storage.local). */
  area?: ChromeStorageAreaLike
  /** Optional chrome object used for runtime.lastError when callback APIs are used. */
  chrome?: ChromeLike
  /** Key prefix, defaults to `dataroost:`. */
  prefix?: string
}

function areaGet(
  area: ChromeStorageAreaLike,
  keys: string[],
  chromeApi: ChromeLike | undefined,
): Promise<Record<string, unknown>> {
  return new Promise((resolve, reject) => {
    let settled = false
    const finish = (fn: () => void) => {
      if (settled) return
      settled = true
      fn()
    }
    const callback = (items: Record<string, unknown>) => {
      const lastError = chromeApi?.runtime?.lastError
      if (lastError) {
        finish(() => reject(new Error(lastError.message ?? 'chrome.storage get failed')))
      } else {
        finish(() => resolve(items ?? {}))
      }
    }
    try {
      const maybe = area.get(keys, callback)
      if (maybe && typeof (maybe as Promise<Record<string, unknown>>).then === 'function') {
        ;(maybe as Promise<Record<string, unknown>>).then(
          (items) => finish(() => resolve(items ?? {})),
          (error) => finish(() => reject(error)),
        )
      }
    } catch (error) {
      finish(() => reject(error))
    }
  })
}

function areaSet(
  area: ChromeStorageAreaLike,
  items: Record<string, unknown>,
  chromeApi: ChromeLike | undefined,
): Promise<void> {
  return new Promise((resolve, reject) => {
    let settled = false
    const finish = (fn: () => void) => {
      if (settled) return
      settled = true
      fn()
    }
    const callback = () => {
      const lastError = chromeApi?.runtime?.lastError
      if (lastError) {
        finish(() => reject(new Error(lastError.message ?? 'chrome.storage set failed')))
      } else {
        finish(() => resolve())
      }
    }
    try {
      const maybe = area.set(items, callback)
      if (maybe && typeof (maybe as Promise<void>).then === 'function') {
        ;(maybe as Promise<void>).then(
          () => finish(() => resolve()),
          (error) => finish(() => reject(error)),
        )
      }
    } catch (error) {
      finish(() => reject(error))
    }
  })
}

/**
 * Browser-extension adapter built on `chrome.storage.local`.
 *
 * The complete SDK state (records, outbox, cursors, meta) is stored as one
 * JSON string under a single reserved top-level key; each write is a single
 * `chrome.storage.local.set` call, keeping the state replace atomic and
 * isolated from the extension's own keys.
 */
export function chromeStorageAdapter(options: ChromeStorageAdapterOptions = {}): StorageAdapter {
  const name = options.name ?? 'default'
  const prefix = options.prefix ?? 'dataroost:'
  const key = `${prefix}${name}:state`

  function resolveArea(): { area: ChromeStorageAreaLike; chromeApi: ChromeLike | undefined } {
    const chromeApi =
      options.chrome ??
      (typeof globalThis !== 'undefined'
        ? (globalThis as { chrome?: ChromeLike }).chrome
        : undefined)
    const area = options.area ?? chromeApi?.storage?.local
    if (!area) {
      throw new DataroostError(
        'storage_error',
        'chrome.storage.local 不可用（请确认扩展已声明 storage 权限）',
      )
    }
    return { area, chromeApi }
  }

  return {
    name: `chromeStorage:${name}`,
    async read() {
      const { area, chromeApi } = resolveArea()
      let items: Record<string, unknown>
      try {
        items = await areaGet(area, [key], chromeApi)
      } catch (error) {
        throw new DataroostError('storage_error', `读取 chrome.storage.local 失败: ${String(error)}`)
      }
      const raw = items[key]
      if (raw === undefined || raw === null) return null
      try {
        const parsed = typeof raw === 'string' ? JSON.parse(raw) : raw
        return cloneState(parsed as ClientState)
      } catch (error) {
        throw new DataroostError('storage_error', `本地同步状态损坏，无法解析 JSON: ${String(error)}`)
      }
    },
    async write(state) {
      const { area, chromeApi } = resolveArea()
      try {
        await areaSet(area, { [key]: JSON.stringify(state) }, chromeApi)
      } catch (error) {
        throw new DataroostError('storage_error', `写入 chrome.storage.local 失败: ${String(error)}`)
      }
    },
  }
}
