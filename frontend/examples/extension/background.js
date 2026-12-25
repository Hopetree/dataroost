import {
  DataroostError,
  adapters,
  createExtensionSync,
  createSyncedStorage,
} from './vendor/dataroost-sync.esm.js'

const ALARM_NAME = 'dataroost-example-sync'
const CONFIG_KEY = 'dataroost:example:config'
const STATUS_KEY = 'dataroost:example:status'
const DEFAULT_CONFIG = {
  baseUrl: 'http://127.0.0.1:8654',
  token: '',
  collection: 'ext.example.settings',
}
const INITIAL_ENTRIES = {
  greeting: '你好，来自 dataroost 扩展示例',
}

let config = null
let store = null
let controller = null
let initPromise = null
let lastStatus = { state: 'unconfigured' }

function errorInfo(error) {
  if (error instanceof DataroostError) {
    return { code: error.code, message: error.message }
  }
  return {
    code: error && error.code ? String(error.code) : 'error',
    message: error && error.message ? error.message : String(error),
  }
}

async function writeStatus(status) {
  lastStatus = { ...status, updatedAt: new Date().toISOString() }
  try {
    await chrome.storage.local.set({ [STATUS_KEY]: lastStatus })
  } catch {
    // Status reporting is best-effort.
  }
}

async function readConfig() {
  const stored = await chrome.storage.local.get(CONFIG_KEY)
  const raw = stored[CONFIG_KEY]
  if (!raw || typeof raw !== 'object') return { ...DEFAULT_CONFIG }
  return {
    baseUrl: typeof raw.baseUrl === 'string' && raw.baseUrl ? raw.baseUrl : DEFAULT_CONFIG.baseUrl,
    token: typeof raw.token === 'string' ? raw.token : '',
    collection:
      typeof raw.collection === 'string' && /^[a-z0-9][a-z0-9._-]{0,63}$/.test(raw.collection)
        ? raw.collection
        : DEFAULT_CONFIG.collection,
  }
}

async function createStoreFromConfig(current) {
  const storage = adapters.chromeStorageAdapter({ name: 'example' })
  return createSyncedStorage({
    collection: current.collection,
    storage,
    initial: INITIAL_ENTRIES,
    baseUrl: current.baseUrl,
    token: current.token,
    maxRetries: 1,
    retryBaseDelayMs: 400,
  })
}

async function initializeController() {
  config = await readConfig()
  if (!config.token) {
    await writeStatus({ state: 'unconfigured' })
    throw new DataroostError('config_missing', '尚未配置 dataroost Token，请在选项页保存连接配置')
  }

  try {
    store = await createStoreFromConfig(config)
  } catch (error) {
    const info = errorInfo(error)
    await writeStatus({ state: 'error', ...info })
    throw error
  }

  controller = createExtensionSync({
    client: store.client,
    chrome,
    alarmName: ALARM_NAME,
    periodInMinutes: 5,
    debounceMs: 1500,
    onEvent: (event) => {
      if (event.type === 'synced') {
        void writeStatus({
          state: 'synced',
          collection: event.collection,
          pulled: event.pulled,
          pushed: event.pushed,
          conflicts: event.conflicts,
          resynced: event.resynced,
        })
      } else if (event.type === 'conflict') {
        void writeStatus({
          state: 'conflict',
          collection: event.collection,
          id: event.id,
          conflictStatus: event.status,
          conflictId: event.conflictId || null,
        })
      } else if (event.type === 'error') {
        void writeStatus({ state: 'error', ...errorInfo(event.error) })
      }
    },
    onError: (error) => {
      void writeStatus({ state: 'error', ...errorInfo(error) })
    },
  })
  controller.start()

  const stats = await store.stats()
  if (!stats.initialized) {
    await writeStatus({ state: 'needs_init', collection: stats.collection })
    return controller
  }
  try {
    await controller.syncNow()
  } catch {
    // onError already reported the failure; keep the controller alive.
  }
  return controller
}

function ensureStarted() {
  if (controller) return Promise.resolve(controller)
  if (!initPromise) {
    initPromise = initializeController().catch((error) => {
      initPromise = null
      controller = null
      store = null
      throw error
    })
  }
  return initPromise
}

async function restart() {
  if (controller) {
    controller.stop()
    controller = null
  }
  store = null
  initPromise = null
  return ensureStarted()
}

function getState() {
  return (async () => {
    const currentConfig = await readConfig()
    const state = {
      config: currentConfig,
      status: lastStatus,
      entries: {},
      stats: null,
      alarmName: ALARM_NAME,
    }
    if (store) {
      state.entries = await store.entries()
      state.stats = await store.stats()
    }
    return state
  })()
}

async function handleMessage(message) {
  if (!message || typeof message.type !== 'string') {
    throw new DataroostError('invalid_request', '未知消息')
  }
  switch (message.type) {
    case 'dataroost-example:get-state':
      return { state: await getState() }
    case 'dataroost-example:save-config': {
      const input = message.config || {}
      const next = {
        baseUrl:
          typeof input.baseUrl === 'string' && input.baseUrl.trim()
            ? input.baseUrl.trim()
            : DEFAULT_CONFIG.baseUrl,
        token: typeof input.token === 'string' ? input.token.trim() : '',
        collection:
          typeof input.collection === 'string' && input.collection.trim()
            ? input.collection.trim()
            : DEFAULT_CONFIG.collection,
      }
      await chrome.storage.local.set({ [CONFIG_KEY]: next })
      // storage.onChanged listener performs the restart; wait for it to settle.
      await new Promise((resolve) => setTimeout(resolve, 80))
      try {
        await ensureStarted()
      } catch {
        // status already contains the error
      }
      return { state: await getState() }
    }
    case 'dataroost-example:initialize': {
      const active = await ensureStarted()
      const strategy = message.strategy === 'server-wins' ? 'server-wins' : 'merge'
      const summary = await store.initialize({ strategy })
      const stats = await store.stats()
      await writeStatus({
        state: 'synced',
        collection: summary.collection,
        initialized: true,
        strategy: summary.strategy,
        conflicts: summary.conflicts,
        pushed: summary.pushed,
        pulled: summary.pulled,
      })
      await active.syncNow().catch(() => undefined)
      return { summary, state: await getState(), stats }
    }
    case 'dataroost-example:sync': {
      const active = await ensureStarted()
      const summary = await active.syncNow()
      return { summary, state: await getState() }
    }
    case 'dataroost-example:set-item': {
      const active = await ensureStarted()
      if (store && !(await store.stats()).initialized) {
        throw new DataroostError('not_initialized', '请先完成首次初始化（合并或以服务器为准）')
      }
      const key = typeof message.key === 'string' ? message.key.trim() : ''
      if (!key) throw new DataroostError('invalid_key', 'key 不能为空')
      const value = typeof message.value === 'string' ? message.value : String(message.value ?? '')
      await store.setItem(key, value)
      active.scheduleSync()
      return { state: await getState() }
    }
    case 'dataroost-example:remove-item': {
      const active = await ensureStarted()
      const key = typeof message.key === 'string' ? message.key : ''
      await store.removeItem(key)
      active.scheduleSync()
      return { state: await getState() }
    }
    default:
      throw new DataroostError('invalid_request', `未知消息类型: ${message.type}`)
  }
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  handleMessage(message)
    .then((result) => sendResponse({ ok: true, ...result }))
    .catch((error) => sendResponse({ ok: false, error: errorInfo(error) }))
  return true
})

// Listeners registered synchronously so MV3 can wake the service worker.
chrome.action?.onClicked?.addListener(() => {
  chrome.runtime.openOptionsPage?.()
})
chrome.runtime.onInstalled.addListener(() => {
  void ensureStarted().catch(() => undefined)
})
chrome.runtime.onStartup.addListener(() => {
  void ensureStarted().catch(() => undefined)
})
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm && alarm.name === ALARM_NAME) {
    void ensureStarted().catch(() => undefined)
  }
})
chrome.storage.onChanged.addListener((changes, areaName) => {
  if (areaName !== 'local') return
  if (changes[CONFIG_KEY]) {
    void restart().catch(() => undefined)
    return
  }
  // A business storage key changed while the worker was asleep: boot the
  // controller (which performs an initial sync when already initialized).
  void ensureStarted().catch(() => undefined)
})

// Best-effort boot at worker evaluation time as well.
void ensureStarted().catch(() => undefined)
