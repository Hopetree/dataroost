import { createClient, createSyncedStorage } from './vendor/dataroost-sync.esm.js'

const ALARM_NAME = 'dataroost-single-sync'
const CONFIG_KEY = 'dataroost:single:config'
const STATUS_KEY = 'dataroost:single:status'
const STATE_KEY = 'dataroost:single:state'
const DOC_STATE_KEY = 'dataroost:single:doc-state'
const DOC_STATUS_RECORD_ID = 'extension-status'
const MIN_INTERVAL_MINUTES = 0.5
const MAX_INTERVAL_MINUTES = 60
const COLLECTION_RE = /^[a-z0-9][a-z0-9._-]{0,63}$/
const TOKEN_RE = /^dr_[A-Za-z0-9_-]+$/
const DEFAULT_CONFIG = {
  baseUrl: 'http://127.0.0.1:8654',
  token: '',
  collection: 'ext.timer.demo',
  docCollection: 'ext.timer.doc',
  intervalMinutes: 0.5,
}

let storePromise = null
let docClientPromise = null
let syncChain = Promise.resolve()
let lastStatus = null
let configCache = null

function log(...args) {
  console.log('[DataRoost]', ...args)
}

function pad(value) {
  return String(value).padStart(2, '0')
}

function formatLocal(date) {
  return (
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
  )
}

function errorInfo(error) {
  return {
    code: error && error.code ? String(error.code) : 'error',
    message: error && error.message ? String(error.message) : String(error),
  }
}

function codeError(code, message) {
  const error = new Error(message)
  error.code = code
  return error
}

function clampInterval(value) {
  const number = Number(value)
  if (!Number.isFinite(number)) return DEFAULT_CONFIG.intervalMinutes
  return Math.min(MAX_INTERVAL_MINUTES, Math.max(MIN_INTERVAL_MINUTES, number))
}

function normalizeConfig(input) {
  const raw = input && typeof input === 'object' ? input : {}
  const baseUrl =
    typeof raw.baseUrl === 'string' && raw.baseUrl.trim()
      ? raw.baseUrl.trim().replace(/\/+$/, '')
      : DEFAULT_CONFIG.baseUrl
  const token = typeof raw.token === 'string' ? raw.token.trim() : ''
  const collection =
    typeof raw.collection === 'string' && COLLECTION_RE.test(raw.collection.trim())
      ? raw.collection.trim()
      : DEFAULT_CONFIG.collection
  let docCollection =
    typeof raw.docCollection === 'string' && COLLECTION_RE.test(raw.docCollection.trim())
      ? raw.docCollection.trim()
      : DEFAULT_CONFIG.docCollection
  if (docCollection === collection) docCollection = `${collection}.doc`
  const intervalMinutes = clampInterval(raw.intervalMinutes)
  return { baseUrl, token, collection, docCollection, intervalMinutes }
}

function validateConfigInput(input) {
  const raw = input && typeof input === 'object' ? input : {}
  const baseUrl = String(raw.baseUrl ?? '').trim().replace(/\/+$/, '')
  if (!/^https?:\/\/[^\s]+$/.test(baseUrl)) {
    throw codeError('invalid_config', '服务地址必须以 http:// 或 https:// 开头')
  }
  const token = String(raw.token ?? '').trim()
  if (!TOKEN_RE.test(token)) {
    throw codeError('invalid_config', 'Token 格式不正确，应为 dr_ 开头的字符串')
  }
  const collection = String(raw.collection ?? '').trim()
  if (!COLLECTION_RE.test(collection)) {
    throw codeError(
      'invalid_config',
      'KV 集合名必须匹配 ^[a-z0-9][a-z0-9._-]{0,63}$（小写字母、数字、点、下划线、连字符）',
    )
  }
  const docCollection = String(raw.docCollection ?? '').trim()
  if (!COLLECTION_RE.test(docCollection)) {
    throw codeError(
      'invalid_config',
      'DOC 集合名必须匹配 ^[a-z0-9][a-z0-9._-]{0,63}$（小写字母、数字、点、下划线、连字符）',
    )
  }
  if (docCollection === collection) {
    throw codeError('invalid_config', 'KV 集合名与 DOC 集合名不能相同')
  }
  const intervalMinutes = Number(raw.intervalMinutes)
  if (
    !Number.isFinite(intervalMinutes) ||
    intervalMinutes < MIN_INTERVAL_MINUTES ||
    intervalMinutes > MAX_INTERVAL_MINUTES
  ) {
    throw codeError(
      'invalid_config',
      `定时同步间隔必须在 ${MIN_INTERVAL_MINUTES} 到 ${MAX_INTERVAL_MINUTES} 分钟之间（Chrome 最小 0.5 分钟）`,
    )
  }
  return { baseUrl, token, collection, docCollection, intervalMinutes }
}

function isConfigured(config) {
  return Boolean(config && TOKEN_RE.test(config.token))
}

async function readConfig() {
  const stored = await chrome.storage.local.get(CONFIG_KEY)
  configCache = normalizeConfig(stored[CONFIG_KEY])
  return configCache
}

async function getConfig() {
  return configCache || readConfig()
}

function baseStatus(config) {
  const cfg = normalizeConfig(config)
  const configured = isConfigured(cfg)
  return {
    state: configured ? 'idle' : 'unconfigured',
    configured,
    trigger: null,
    lastSyncAt: null,
    syncCount: 0,
    lastTimerTick: null,
    intervalMinutes: cfg.intervalMinutes,
    baseUrl: cfg.baseUrl,
    collection: cfg.collection,
    docCollection: cfg.docCollection,
    records: {},
    stats: null,
    docRecords: [],
    docStats: null,
    lastSummary: null,
    lastDocSummary: null,
    lastError: null,
    updatedAt: new Date().toISOString(),
  }
}

async function writeStatus(status) {
  lastStatus = status
  await chrome.storage.local.set({ [STATUS_KEY]: status })
}

function createStorageAdapter(storageKey, name) {
  return {
    name,
    async read() {
      const items = await chrome.storage.local.get(storageKey)
      const raw = items[storageKey]
      if (!raw) return null
      return typeof raw === 'string' ? JSON.parse(raw) : raw
    },
    async write(state) {
      await chrome.storage.local.set({ [storageKey]: JSON.stringify(state) })
    },
  }
}

async function getStore() {
  const config = await getConfig()
  if (!isConfigured(config)) {
    throw codeError('config_missing', '尚未配置客户端 Token，请在管理页保存连接配置')
  }
  if (!storePromise) {
    storePromise = createSyncedStorage({
      collection: config.collection,
      storage: createStorageAdapter(STATE_KEY, 'single-extension:state'),
      baseUrl: config.baseUrl,
      token: config.token,
      maxRetries: 1,
      retryBaseDelayMs: 400,
    }).catch((error) => {
      storePromise = null
      throw error
    })
  }
  return storePromise
}

async function getDocHandle() {
  const config = await getConfig()
  if (!isConfigured(config)) {
    throw codeError('config_missing', '尚未配置客户端 Token，请在管理页保存连接配置')
  }
  if (!docClientPromise) {
    docClientPromise = createClient({
      collections: { [config.docCollection]: 'doc' },
      storage: createStorageAdapter(DOC_STATE_KEY, 'single-extension:doc-state'),
      baseUrl: config.baseUrl,
      token: config.token,
      maxRetries: 1,
      retryBaseDelayMs: 400,
    }).catch((error) => {
      docClientPromise = null
      throw error
    })
  }
  const client = await docClientPromise
  return client.collection(config.docCollection)
}

async function ensureReadyStore() {
  const store = await getStore()
  const stats = await store.stats()
  if (!stats.initialized) {
    // 单侧有数据（通常本地为空、服务器已有数据）时可安全自动 merge；
    // 两侧都有数据时 SDK 会抛出 strategy_required，由管理页显式选择策略。
    const summary = await store.initialize({ strategy: 'merge' })
    log('auto initialized (merge)', summary)
  }
  return store
}

async function ensureReadyDocHandle() {
  const handle = await getDocHandle()
  const stats = await handle.stats()
  if (!stats.initialized) {
    const summary = await handle.initialize({ strategy: 'merge' })
    log('doc auto initialized (merge)', summary)
  }
  return handle
}

async function ensureAlarmForConfig(config, force = false) {
  if (force) {
    try {
      await chrome.alarms.clear(ALARM_NAME)
    } catch {
      // ignore
    }
  }
  if (!isConfigured(config)) return
  const existing = await chrome.alarms.get(ALARM_NAME)
  if (force || !existing) {
    await chrome.alarms.create(ALARM_NAME, {
      delayInMinutes: config.intervalMinutes,
      periodInMinutes: config.intervalMinutes,
    })
    log('alarm created', config.intervalMinutes, 'min')
  }
}

async function performSync(trigger) {
  const config = await getConfig()
  if (!isConfigured(config)) {
    const status = baseStatus(config)
    await writeStatus(status)
    return status
  }
  const previous =
    lastStatus &&
    lastStatus.configured &&
    lastStatus.collection === config.collection &&
    lastStatus.docCollection === config.docCollection
      ? lastStatus
      : baseStatus(config)
  await writeStatus({
    ...previous,
    state: 'syncing',
    configured: true,
    trigger,
    lastError: null,
    intervalMinutes: config.intervalMinutes,
    baseUrl: config.baseUrl,
    collection: config.collection,
    docCollection: config.docCollection,
    updatedAt: new Date().toISOString(),
  })
  try {
    const store = await ensureReadyStore()
    const docHandle = await ensureReadyDocHandle()
    let syncCount = Number((await store.getItem('syncCount')) || '0')
    if (!Number.isFinite(syncCount)) syncCount = 0
    let lastTimerTick = (await store.getItem('lastTimerTick')) || null
    if (trigger === 'timer') {
      const stamp = formatLocal(new Date())
      // 每次定时触发先写两个本地 KV 键，再同步：验证定时器真的触发，也验证 push + pull。
      syncCount += 1
      lastTimerTick = stamp
      await store.setItem('syncCount', String(syncCount))
      await store.setItem('lastTimerTick', stamp)
    }
    const now = new Date()
    const lastSyncIso = now.toISOString()
    const manifest =
      typeof chrome.runtime.getManifest === 'function' ? chrome.runtime.getManifest() : null
    // 每次同步都更新一条 doc 记录：管理台可以看到 JSON 文档的 rev/seq/版本历史变化。
    await docHandle.put(DOC_STATUS_RECORD_ID, {
      extension: 'DataRoost 同步助手',
      extensionVersion: manifest && manifest.version ? manifest.version : '1.0.0',
      trigger,
      syncCount,
      lastTimerTick,
      lastSyncAt: lastSyncIso,
      intervalMinutes: config.intervalMinutes,
      kvCollection: config.collection,
      docCollection: config.docCollection,
    })
    const summary = await store.sync()
    const docSummary = await docHandle.sync()
    const [stats, docStats, entries, docList] = await Promise.all([
      store.stats(),
      docHandle.stats(),
      store.entries(),
      docHandle.list(),
    ])
    const docRecords = [...docList].sort((a, b) => b.seq - a.seq || a.id.localeCompare(b.id))
    const status = {
      ...previous,
      state: 'synced',
      configured: true,
      trigger,
      lastSyncAt: formatLocal(now),
      lastSyncIso,
      lastSummary: summary,
      lastDocSummary: docSummary,
      syncCount,
      lastTimerTick,
      records: entries,
      stats: {
        initialized: stats.initialized,
        cursorSince: stats.cursorSince,
        recordCount: stats.recordCount,
        tombstoneCount: stats.tombstoneCount,
        pendingCount: stats.pendingCount,
        failedCount: stats.failedCount,
      },
      docRecords,
      docStats: {
        initialized: docStats.initialized,
        cursorSince: docStats.cursorSince,
        recordCount: docStats.recordCount,
        tombstoneCount: docStats.tombstoneCount,
        pendingCount: docStats.pendingCount,
        failedCount: docStats.failedCount,
      },
      intervalMinutes: config.intervalMinutes,
      baseUrl: config.baseUrl,
      collection: config.collection,
      docCollection: config.docCollection,
      lastError: null,
      updatedAt: new Date().toISOString(),
    }
    await writeStatus(status)
    log(
      'sync ok',
      trigger,
      'kv=',
      summary,
      'doc=',
      docSummary,
      'syncCount=',
      status.syncCount,
      'lastTimerTick=',
      status.lastTimerTick,
    )
    return status
  } catch (error) {
    const info = errorInfo(error)
    const needsInit = info.code === 'strategy_required' || info.code === 'not_initialized'
    const status = {
      ...previous,
      state: needsInit ? 'needs_init' : 'error',
      configured: true,
      trigger,
      intervalMinutes: config.intervalMinutes,
      baseUrl: config.baseUrl,
      collection: config.collection,
      docCollection: config.docCollection,
      lastError: info,
      updatedAt: new Date().toISOString(),
    }
    await writeStatus(status)
    log('sync error', trigger, info)
    throw error
  }
}

function enqueue(task) {
  const run = syncChain.then(task, task)
  syncChain = run.then(
    () => undefined,
    () => undefined,
  )
  return run
}

function doSync(trigger) {
  return enqueue(() => performSync(trigger))
}

async function initializeWithStrategy(strategy) {
  const config = await getConfig()
  if (!isConfigured(config)) {
    throw codeError('config_missing', '尚未配置客户端 Token，请在管理页保存连接配置')
  }
  await ensureAlarmForConfig(config, false)
  return enqueue(async () => {
    const store = await getStore()
    const docHandle = await getDocHandle()
    const kvSummary = await store.initialize({ strategy })
    const docSummary = await docHandle.initialize({ strategy })
    const summary = { kv: kvSummary, doc: docSummary }
    log('explicit initialize', strategy, summary)
    const status = await performSync('manual')
    return { summary, status }
  })
}

async function saveConfig(input) {
  const next = validateConfigInput(input)
  await chrome.storage.local.set({ [CONFIG_KEY]: next })
  configCache = next
  storePromise = null
  docClientPromise = null
  lastStatus = null
  await writeStatus({ ...baseStatus(next), state: 'starting', configured: true })
  await ensureAlarmForConfig(next, true)
  try {
    await doSync('config')
  } catch {
    // 错误或需要选择初始化策略的状态已经写入 STATUS_KEY，由管理页展示。
  }
  return getStateSnapshot()
}

async function getStateSnapshot() {
  const config = await getConfig()
  const stored = await chrome.storage.local.get(STATUS_KEY)
  let status = stored[STATUS_KEY] || lastStatus
  if (!status) status = baseStatus(config)
  if (!isConfigured(config) && status.configured) status = baseStatus(config)
  let scheduled = false
  try {
    scheduled = Boolean(await chrome.alarms.get(ALARM_NAME))
  } catch {
    scheduled = false
  }
  return { config, status, alarmName: ALARM_NAME, scheduled }
}

async function writeEntry(key, value) {
  const config = await getConfig()
  if (!isConfigured(config)) {
    throw codeError('config_missing', '尚未配置客户端 Token，请在管理页保存连接配置')
  }
  const cleanKey = typeof key === 'string' ? key.trim() : ''
  if (!cleanKey) throw codeError('invalid_key', 'key 不能为空')
  return enqueue(async () => {
    const store = await ensureReadyStore()
    await store.setItem(cleanKey, typeof value === 'string' ? value : String(value ?? ''))
    return performSync('manual')
  })
}

async function removeEntry(key) {
  const cleanKey = typeof key === 'string' ? key : ''
  if (!cleanKey) throw codeError('invalid_key', 'key 不能为空')
  return enqueue(async () => {
    const store = await ensureReadyStore()
    await store.removeItem(cleanKey)
    return performSync('manual')
  })
}

async function writeDoc(id, payload) {
  const config = await getConfig()
  if (!isConfigured(config)) {
    throw codeError('config_missing', '尚未配置客户端 Token，请在管理页保存连接配置')
  }
  const cleanId = typeof id === 'string' ? id.trim() : ''
  if (!cleanId) throw codeError('invalid_request', '记录 ID 不能为空')
  if (cleanId === DOC_STATUS_RECORD_ID) {
    throw codeError('invalid_request', `记录 ID ${DOC_STATUS_RECORD_ID} 为插件自动状态文档保留 ID`)
  }
  return enqueue(async () => {
    const handle = await ensureReadyDocHandle()
    await handle.put(cleanId, payload === undefined ? null : payload)
    return performSync('manual')
  })
}

async function removeDoc(id) {
  const cleanId = typeof id === 'string' ? id.trim() : ''
  if (!cleanId) throw codeError('invalid_request', '记录 ID 不能为空')
  if (cleanId === DOC_STATUS_RECORD_ID) {
    throw codeError('invalid_request', `记录 ID ${DOC_STATUS_RECORD_ID} 为插件自动状态文档保留 ID`)
  }
  return enqueue(async () => {
    const handle = await ensureReadyDocHandle()
    await handle.delete(cleanId)
    return performSync('manual')
  })
}

async function handleMessage(message) {
  if (!message || typeof message.type !== 'string') {
    throw codeError('invalid_request', '未知消息')
  }
  switch (message.type) {
    case 'dataroost-single:get-state':
      return getStateSnapshot()
    case 'dataroost-single:save-config':
      return saveConfig(message.config)
    case 'dataroost-single:initialize': {
      await initializeWithStrategy(message.strategy === 'server-wins' ? 'server-wins' : 'merge')
      return getStateSnapshot()
    }
    case 'dataroost-single:sync-now': {
      const config = await getConfig()
      if (!isConfigured(config)) {
        throw codeError('config_missing', '尚未配置客户端 Token，请在管理页保存连接配置')
      }
      await ensureAlarmForConfig(config, false)
      await doSync('manual')
      return getStateSnapshot()
    }
    case 'dataroost-single:set-item': {
      await writeEntry(message.key, message.value)
      return getStateSnapshot()
    }
    case 'dataroost-single:remove-item': {
      await removeEntry(message.key)
      return getStateSnapshot()
    }
    case 'dataroost-single:set-doc': {
      await writeDoc(message.id, message.payload)
      return getStateSnapshot()
    }
    case 'dataroost-single:remove-doc': {
      await removeDoc(message.id)
      return getStateSnapshot()
    }
    default:
      throw codeError('invalid_request', `未知消息类型: ${message.type}`)
  }
}

// 所有监听器在顶层同步注册，确保 MV3 Service Worker 可被事件唤醒。
chrome.alarms.onAlarm.addListener((alarm) => {
  if (!alarm || alarm.name !== ALARM_NAME) return
  void (async () => {
    const config = await getConfig()
    if (!isConfigured(config)) return
    try {
      await doSync('timer')
    } catch {
      // 错误状态已写入 STATUS_KEY。
    }
  })()
})

chrome.runtime.onInstalled.addListener((details) => {
  void (async () => {
    try {
      const config = await readConfig()
      await ensureAlarmForConfig(config, false)
      if (!isConfigured(config)) {
        await writeStatus(baseStatus(config))
      } else {
        await doSync('install').catch(() => undefined)
      }
    } catch (error) {
      log('onInstalled error', errorInfo(error))
    }
    if (details && details.reason === 'install') {
      try {
        await chrome.runtime.openOptionsPage?.()
      } catch {
        // 自动打开管理页失败时用户仍可通过扩展图标进入。
      }
    }
  })()
})

chrome.runtime.onStartup.addListener(() => {
  void (async () => {
    try {
      const config = await readConfig()
      await ensureAlarmForConfig(config, false)
      if (isConfigured(config)) {
        await doSync('startup').catch(() => undefined)
      } else {
        await writeStatus(baseStatus(config))
      }
    } catch (error) {
      log('onStartup error', errorInfo(error))
    }
  })()
})

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  handleMessage(message)
    .then((result) => sendResponse({ ok: true, ...result }))
    .catch((error) => sendResponse({ ok: false, error: errorInfo(error) }))
  return true
})

async function bootOnWake() {
  try {
    const config = await readConfig()
    await ensureAlarmForConfig(config, false)
    const stored = await chrome.storage.local.get(STATUS_KEY)
    if (!isConfigured(config)) {
      if (!stored[STATUS_KEY] || stored[STATUS_KEY].configured) {
        await writeStatus(baseStatus(config))
      }
    } else if (!stored[STATUS_KEY]) {
      await writeStatus({ ...baseStatus(config), state: 'idle' })
    }
  } catch (error) {
    log('boot error', errorInfo(error))
  }
}

void bootOnWake()
