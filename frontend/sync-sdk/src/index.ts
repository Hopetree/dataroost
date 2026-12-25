import * as adapters from './adapters'
import {
  SDK_VERSION_STRING,
  createClient,
  CollectionHandle,
  DataroostClient,
} from './engine'
import { createExtensionSync } from './extension'
import { DataroostError, DataroostHttpError, DataroostNetworkError } from './errors'
import { createSyncedStorage } from './kv'
import { PROTOCOL_VERSION } from './transport'

export const VERSION = SDK_VERSION_STRING
export { PROTOCOL_VERSION }

export { createClient, DataroostClient, CollectionHandle }
export { createSyncedStorage }
export { createExtensionSync }
export { DataroostError, DataroostHttpError, DataroostNetworkError }
export { adapters }

export type {
  ChangesResponse,
  ClientMetaState,
  ClientState,
  CollectionMode,
  CollectionStats,
  Cursor,
  DataroostClientOptions,
  InitializeSummary,
  JsonValue,
  LocalRecord,
  MutationErrorInfo,
  MutationOp,
  MutationResult,
  MutationStatus,
  OutboxMutation,
  ServerCollection,
  ServerLimits,
  ServerMeta,
  ServerRecord,
  StorageAdapter,
  SyncEvent,
  SyncListener,
  SyncSummary,
} from './types'
export type { MemoryAdapterOptions } from './adapters/memory'
export type { LocalStorageAdapterOptions, StorageLike } from './adapters/localStorage'
export type { IndexedDBAdapterOptions } from './adapters/indexedDB'
export type { ChromeStorageAdapterOptions, ChromeStorageAreaLike } from './adapters/chromeStorage'
export type {
  ChromeExtensionLike,
  ExtensionSyncController,
  ExtensionSyncOptions,
} from './extension'
export type { SyncedStorage, SyncedStorageOptions } from './kv'
