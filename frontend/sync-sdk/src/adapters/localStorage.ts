import { DataroostError } from '../errors'
import { cloneState } from '../state'
import type { ClientState, StorageAdapter } from '../types'

export interface StorageLike {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
  removeItem?(key: string): void
}

export interface LocalStorageAdapterOptions {
  /** Client name; part of the reserved storage key. */
  name?: string
  /** Optional Storage-compatible object (defaults to globalThis.localStorage). */
  storage?: StorageLike
  /** Key prefix, defaults to `dataroost:`. */
  prefix?: string
}

/**
 * Keeps the full client state in a single localStorage key. One `setItem`
 * call replaces value + outbox + cursor atomically. Suitable for small data.
 */
export function localStorageAdapter(options: LocalStorageAdapterOptions = {}): StorageAdapter {
  const name = options.name ?? 'default'
  const prefix = options.prefix ?? 'dataroost:'
  const key = `${prefix}${name}:state`

  function resolveStorage(): StorageLike {
    const storage =
      options.storage ??
      (typeof globalThis !== 'undefined'
        ? (globalThis as { localStorage?: StorageLike }).localStorage
        : undefined)
    if (!storage) {
      throw new DataroostError('storage_error', 'localStorage 在当前环境不可用')
    }
    return storage
  }

  return {
    name: `localStorage:${name}`,
    async read() {
      const storage = resolveStorage()
      let raw: string | null
      try {
        raw = storage.getItem(key)
      } catch (error) {
        throw new DataroostError('storage_error', `读取 localStorage 失败: ${String(error)}`)
      }
      if (!raw) return null
      try {
        return cloneState(JSON.parse(raw) as ClientState)
      } catch (error) {
        throw new DataroostError('storage_error', `本地同步状态损坏，无法解析 JSON: ${String(error)}`)
      }
    },
    async write(state) {
      const storage = resolveStorage()
      const serialized = JSON.stringify(state)
      try {
        storage.setItem(key, serialized)
      } catch (error) {
        throw new DataroostError(
          'storage_error',
          `写入 localStorage 失败（可能超出容量限制）: ${String(error)}`,
        )
      }
    },
  }
}
