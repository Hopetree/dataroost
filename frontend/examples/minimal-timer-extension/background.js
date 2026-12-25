import { createSyncedStorage } from './vendor/dataroost-sync.esm.js'
import { CONFIG } from './config.js'

const ALARM_NAME = 'dataroost-timer-sync'
const STATUS_KEY = 'dataroost:minimal-timer:status'
const STATE_KEY = 'dataroost:minimal-timer:state'
const INTERVAL_MINUTES = Math.max(0.5, Number(CONFIG.intervalMinutes) || 0.5)

let storePromise = null
let syncChain = Promise.resolve()
let lastStatus = null

function log(...args) {
  console.log('[dataroost-timer]', ...args)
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

async function writeStatus(status) {
  lastStatus = status
  await chrome.storage.local.set({ [STATUS_KEY]: status })
}

function baseStatus() {
  return {
    state: 'starting',
    trigger: null,
    lastSyncAt: null,
    syncCount: 0,
    lastTimerTick: null,
    intervalMinutes: INTERVAL_MINUTES,
    baseUrl: CONFIG.baseUrl,
    collection: CONFIG.collection,
    records: {},
    lastError: null,
    updatedAt: new Date().toISOString(),
  }
}

let bootLogged = false

async function ensureStore() {
  if (!storePromise) {
    storePromise = (async () => {
      const store = await createSyncedStorage({
        collection: CONFIG.collection,
        storage: {
          name: 'minimal-timer:state',
          async read() {
            const items = await chrome.storage.local.get(STATE_KEY)
            const raw = items[STATE_KEY]
            if (!raw) return null
            return typeof raw === 'string' ? JSON.parse(raw) : raw
          },
          async write(state) {
            await chrome.storage.local.set({ [STATE_KEY]: JSON.stringify(state) })
          },
        },
        baseUrl: CONFIG.baseUrl,
        token: CONFIG.token,
        maxRetries: 1,
        retryBaseDelayMs: 400,
      })
      const stats = await store.stats()
      if (!stats.initialized) {
        const summary = await store.initialize({ strategy: 'merge' })
        log('initialized', summary)
      }
      return store
    })().catch((error) => {
      storePromise = null
      throw error
    })
  }
  return storePromise
}

async function ensureAlarm() {
  // 只在不存在时创建，避免 Service Worker 每次唤醒都重置倒计时。
  const existing = await chrome.alarms.get(ALARM_NAME)
  if (!existing) {
    await chrome.alarms.create(ALARM_NAME, {
      delayInMinutes: INTERVAL_MINUTES,
      periodInMinutes: INTERVAL_MINUTES,
    })
    log('alarm created', INTERVAL_MINUTES, 'min')
  }
}

async function performSync(trigger) {
  const previous = lastStatus || baseStatus()
  await writeStatus({
    ...previous,
    state: 'syncing',
    trigger,
    lastError: null,
    intervalMinutes: INTERVAL_MINUTES,
    baseUrl: CONFIG.baseUrl,
    collection: CONFIG.collection,
    updatedAt: new Date().toISOString(),
  })
  try {
    const store = await ensureStore()
    if (trigger === 'timer') {
      const currentCount = Number((await store.getItem('syncCount')) || '0')
      const nextCount = Number.isFinite(currentCount) ? currentCount + 1 : 1
      const stamp = formatLocal(new Date())
      // 每次定时触发先写两个本地键，再同步：既验证定时器真的触发，也验证 push+pull。
      await store.setItem('syncCount', String(nextCount))
      await store.setItem('lastTimerTick', stamp)
    }
    const summary = await store.sync()
    const stats = await store.stats()
    const entries = await store.entries()
    const syncCount = Number((await store.getItem('syncCount')) || '0')
    const lastTimerTick = (await store.getItem('lastTimerTick')) || null
    const status = {
      ...previous,
      state: 'synced',
      trigger,
      lastSyncAt: formatLocal(new Date()),
      lastSyncIso: new Date().toISOString(),
      lastSummary: summary,
      syncCount: Number.isFinite(syncCount) ? syncCount : 0,
      lastTimerTick,
      records: entries,
      stats: {
        initialized: stats.initialized,
        cursorSince: stats.cursorSince,
        recordCount: stats.recordCount,
        pendingCount: stats.pendingCount,
        failedCount: stats.failedCount,
      },
      intervalMinutes: INTERVAL_MINUTES,
      baseUrl: CONFIG.baseUrl,
      collection: CONFIG.collection,
      lastError: null,
      updatedAt: new Date().toISOString(),
    }
    await writeStatus(status)
    log('sync ok', trigger, summary, 'syncCount=', status.syncCount, 'lastTimerTick=', status.lastTimerTick)
    return status
  } catch (error) {
    const info = errorInfo(error)
    const status = {
      ...previous,
      state: 'error',
      trigger,
      intervalMinutes: INTERVAL_MINUTES,
      baseUrl: CONFIG.baseUrl,
      collection: CONFIG.collection,
      lastError: info,
      updatedAt: new Date().toISOString(),
    }
    await writeStatus(status)
    log('sync error', trigger, info)
    throw error
  }
}

// 串行执行每一次同步：即使手动同步与定时器同时触发，也不会丢掉定时计数。
function doSync(trigger) {
  const task = syncChain.then(
    () => performSync(trigger),
    () => performSync(trigger),
  )
  syncChain = task.then(
    () => undefined,
    () => undefined,
  )
  return task
}

async function boot(trigger) {
  try {
    await ensureAlarm()
    await doSync(trigger)
    if (!bootLogged) {
      bootLogged = true
      log('boot ready', { trigger, intervalMinutes: INTERVAL_MINUTES, collection: CONFIG.collection })
    }
  } catch {
    // 错误已经写入 status，由弹窗展示。
  }
}

async function handleMessage(message) {
  if (!message || typeof message.type !== 'string') {
    throw new Error('未知消息')
  }
  if (message.type === 'dataroost-timer:get-state') {
    const stored = await chrome.storage.local.get(STATUS_KEY)
    const status = stored[STATUS_KEY] || lastStatus || baseStatus()
    return { status, alarmName: ALARM_NAME }
  }
  if (message.type === 'dataroost-timer:sync-now') {
    await ensureAlarm()
    const status = await doSync('manual')
    return { status, alarmName: ALARM_NAME }
  }
  throw new Error(`未知消息类型: ${message.type}`)
}

// 所有监听器在顶层同步注册，确保 MV3 Service Worker 可被事件唤醒。
chrome.alarms.onAlarm.addListener((alarm) => {
  if (!alarm || alarm.name !== ALARM_NAME) return
  void boot('timer')
})

chrome.runtime.onInstalled.addListener(() => {
  void boot('install')
})

chrome.runtime.onStartup.addListener(() => {
  void boot('startup')
})

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  handleMessage(message)
    .then((result) => sendResponse({ ok: true, ...result }))
    .catch((error) => sendResponse({ ok: false, error: errorInfo(error) }))
  return true
})

// 确保 Service Worker 唤醒时 alarm 已存在（不重置已有倒计时、不额外触发同步）。
void ensureAlarm().catch(() => undefined)
