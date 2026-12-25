;(function () {
  'use strict'

  const STATUS_KEY = 'dataroost:minimal-timer:status'
  const els = {
    pill: document.getElementById('status-pill'),
    syncCount: document.getElementById('sync-count'),
    interval: document.getElementById('interval'),
    lastSync: document.getElementById('last-sync'),
    lastTick: document.getElementById('last-tick'),
    errorBox: document.getElementById('error-box'),
    collection: document.getElementById('collection-name'),
    records: document.getElementById('records'),
    syncNow: document.getElementById('sync-now'),
    refresh: document.getElementById('refresh'),
  }

  let busy = false
  let currentStatus = null

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;')
  }

  function send(message) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage(message, (response) => {
        const lastError = chrome.runtime.lastError
        if (lastError) {
          reject(new Error(lastError.message || '后台 Service Worker 未响应'))
          return
        }
        if (!response) {
          reject(new Error('后台没有响应'))
          return
        }
        if (!response.ok) {
          const err = response.error || {}
          const error = new Error(err.message || '操作失败')
          error.code = err.code
          reject(error)
          return
        }
        resolve(response)
      })
    })
  }

  function intervalText(minutes) {
    if (!minutes) return '—'
    if (minutes < 1) return `每 ${Math.round(minutes * 60)} 秒`
    return `每 ${minutes} 分钟`
  }

  function triggerText(trigger) {
    const map = {
      timer: '定时触发',
      manual: '手动触发',
      wake: '后台唤醒',
      install: '安装时',
      startup: '浏览器启动',
    }
    return map[trigger] || trigger || '—'
  }

  function render(status) {
    if (!status) return
    currentStatus = status
    els.pill.className = 'pill'
    let pillText = '等待同步'
    if (status.state === 'synced') {
      els.pill.classList.add('ok')
      pillText = '已同步'
    } else if (status.state === 'syncing' || status.state === 'starting') {
      els.pill.classList.add('busy')
      pillText = status.state === 'syncing' ? '同步中…' : '启动中…'
    } else if (status.state === 'error') {
      els.pill.classList.add('err')
      pillText = '同步异常'
    }
    els.pill.textContent = pillText
    els.syncCount.textContent = String(status.syncCount ?? 0)
    els.interval.textContent = intervalText(status.intervalMinutes)
    els.lastSync.textContent = status.lastSyncAt
      ? `${status.lastSyncAt.slice(11)} · ${triggerText(status.trigger)}`
      : '—'
    els.lastTick.textContent = status.lastTimerTick || '—'
    els.collection.textContent = status.collection || ''

    if (status.lastError) {
      els.errorBox.hidden = false
      els.errorBox.textContent = `${status.lastError.code}: ${status.lastError.message}`
    } else {
      els.errorBox.hidden = true
      els.errorBox.textContent = ''
    }

    const records = status.records || {}
    const keys = Object.keys(records).sort((a, b) => {
      const priority = ['serverNote', 'greeting', 'syncCount', 'lastTimerTick']
      const ai = priority.indexOf(a)
      const bi = priority.indexOf(b)
      if (ai !== -1 || bi !== -1) {
        return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi)
      }
      return a.localeCompare(b)
    })
    if (keys.length === 0) {
      els.records.innerHTML = '<div class="empty">暂无本地数据，等待首次同步…</div>'
      return
    }
    els.records.innerHTML = keys
      .map((key) => {
        const highlight = key === 'syncCount' || key === 'lastTimerTick' || key === 'serverNote'
        return (
          `<div class="record${highlight ? ' highlight' : ''}">` +
          `<span class="key">${escapeHtml(key)}</span>` +
          `<span class="value">${escapeHtml(records[key])}</span>` +
          `</div>`
        )
      })
      .join('')
  }

  async function refresh() {
    try {
      const response = await send({ type: 'dataroost-timer:get-state' })
      render(response.status)
    } catch (error) {
      els.pill.className = 'pill err'
      els.pill.textContent = '未连接'
      els.errorBox.hidden = false
      els.errorBox.textContent = error.message || '读取状态失败，请刷新重试'
    }
  }

  async function syncNow() {
    if (busy) return
    busy = true
    els.syncNow.disabled = true
    els.syncNow.textContent = '同步中…'
    try {
      const response = await send({ type: 'dataroost-timer:sync-now' })
      render(response.status)
    } catch (error) {
      await refresh()
      els.errorBox.hidden = false
      els.errorBox.textContent = error.message || '同步失败'
    } finally {
      busy = false
      els.syncNow.disabled = false
      els.syncNow.textContent = '立即同步一次'
    }
  }

  els.syncNow.addEventListener('click', syncNow)
  els.refresh.addEventListener('click', refresh)

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== 'local') return
    if (changes[STATUS_KEY] && changes[STATUS_KEY].newValue) {
      render(changes[STATUS_KEY].newValue)
    }
  })

  // 弹窗打开时主动拉取最新状态；轮询只用于兜底，正常更新走 storage.onChanged。
  refresh()
  window.setInterval(refresh, 5000)
})()
