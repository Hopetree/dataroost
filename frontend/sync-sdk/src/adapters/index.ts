export { memoryAdapter, memoryAdapter as memory, type MemoryAdapterOptions } from './memory'
export {
  localStorageAdapter,
  localStorageAdapter as localStorage,
  type LocalStorageAdapterOptions,
  type StorageLike,
} from './localStorage'
export {
  indexedDBAdapter,
  indexedDBAdapter as indexedDB,
  type IndexedDBAdapterOptions,
} from './indexedDB'
export {
  chromeStorageAdapter,
  chromeStorageAdapter as chromeStorage,
  type ChromeStorageAdapterOptions,
  type ChromeStorageAreaLike,
  type ChromeLike,
} from './chromeStorage'
