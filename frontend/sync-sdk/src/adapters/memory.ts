import { cloneState } from '../state'
import type { ClientState, StorageAdapter } from '../types'

export interface MemoryAdapterOptions {
  name?: string
  /** Optional initial state (cloned on load). */
  initial?: ClientState | null
}

/** In-memory adapter for tests and demos. State is not persisted. */
export function memoryAdapter(options: MemoryAdapterOptions = {}): StorageAdapter {
  let stored: ClientState | null = options.initial ? cloneState(options.initial) : null
  return {
    name: options.name ? `memory:${options.name}` : 'memory',
    async read() {
      return stored ? cloneState(stored) : null
    },
    async write(state) {
      stored = cloneState(state)
    },
  }
}
