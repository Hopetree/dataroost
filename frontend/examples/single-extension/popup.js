;(function () {
  'use strict'

  const STATUS_KEY = 'dataroost:single:status'
  const els = {
    pill: document.getElementById('status-pill'),
    setupCard: document.getElementById('setup-card'),
    setupOpen: document.getElementById('setup-open-options'),
    summaryCard: document.getElementById('summary-card'),
    entriesCard: document.getElementById('entries-card'),
    actionsRow: document.getElementById('actions-row'),
    syncCount: document.getElementById('sync-count'),
    interval: document.getElementById('interval'),
    lastSync: document.getElementById('last-sync'),
    lastTick: document.getElementById('last-tick'),
    errorBox: document.getElementById('error-box'),
    collection: document.getElementById('collection-name'),
    docCollection: document.getElementById('doc-collection-name'),
    records: document.getElementById('records'),
    docRecords: document.getElementById('doc-records'),
    syncNow: document.getElementById('sync-now'),
    openOptions: document.getElementById('open-options'),
  }

  let busy = false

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

  function openOptionsPage() {
    try {
      chrome.runtime.openOptionsPage()
    } catch {
      // ignore
    }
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
      config: '保存配置',
      install: '安装时',
      startup: '浏览器启动',
    }
    return map[trigger] || trigger || '—'
  }

  function isUnconfigured(status) {
    return !status || status.configured === false || status.state === 'unconfigured'
  }

  function render(status) {
    if (!status) return
    const unconfigured = isUnconfigured(status)
    els.setupCard.hidden = !unconfigured
    els.summaryCard.hidden = unconfigured
    els.entriesCard.hidden = unconfigured
    els.actionsRow.hidden = unconfigured

    els.pill.className = 'pill'
    let pillText = '等待同步'
    if (unconfigured) {
      els.pill.classList.add('warn')
      pillText = '未配置'
    } else if (status.state === 'synced') {
      els.pill.classList.add('ok')
      pillText = '已同步'
    } else if (status.state === 'syncing' || status.state === 'starting') {
      els.pill.classList.add('busy')
      pillText = status.state === 'syncing' ? '同步中…' : '启动中…'
    } else if (status.state === 'needs_init') {
      els.pill.classList.add('warn')
      pillText = '待初始化'
    } else if (status.state === 'error') {
      els.pill.classList.add('err')
      pillText = '同步异常'
    }
    els.pill.textContent = pillText
    if (unconfigured) return

    els.syncCount.textContent = String(status.syncCount ?? 0)
    els.interval.textContent = intervalText(status.intervalMinutes)
    els.lastSync.textContent = status.lastSyncAt
      ? `${status.lastSyncAt.slice(11)} · ${triggerText(status.trigger)}`
      : '—'
    els.lastTick.textContent = status.lastTimerTick || '—'
    els.collection.textContent = status.collection || ''
    els.docCollection.textContent = status.docCollection || ''

    if (status.state === 'needs_init') {
      els.errorBox.hidden = false
      els.errorBox.className = 'error warn'
      els.errorBox.textContent =
        '本地与服务器都已有数据，需要显式选择初始化策略。请打开管理页选择「合并」或「以服务器为准」。'
    } else if (status.lastError) {
      els.errorBox.hidden = false
      els.errorBox.className = 'error'
      els.errorBox.textContent = `${status.lastError.code}: ${status.lastError.message}`
    } else {
      els.errorBox.hidden = true
      els.errorBox.className = 'error'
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
      els.records.innerHTML = '<div class="empty">暂无 KV 数据，等待首次同步…</div>'
    } else {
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

    const docRecords = Array.isArray(status.docRecords) ? status.docRecords : []
    if (docRecords.length === 0) {
      els.docRecords.innerHTML = '<div class="empty">暂无 DOC 文档，等待首次同步…</div>'
    } else {
      els.docRecords.innerHTML = docRecords
        .map((record) => {
          let payloadText = ''
          try {
            payloadText = JSON.stringify(record.payload)
          } catch {
            payloadText = String(record.payload)
          }
          const highlight = record.id === 'extension-status'
          return (
            `<div class="record${highlight ? ' highlight' : ''}">` +
            `<span class="key">${escapeHtml(record.id)} · #${escapeHtml(record.rev ?? 0)}</span>` +
            `<span class="value">${escapeHtml(payloadText)}</span>` +
            `</div>`
          )
        })
        .join('')
    }
  }

  async function refresh() {
    try {
      const response = await send({ type: 'dataroost-single:get-state' })
      render(response.status)
    } catch (error) {
      els.pill.className = 'pill err'
      els.pill.textContent = '未连接'
      els.summaryCard.hidden = false
      els.errorBox.hidden = false
      els.errorBox.className = 'error'
      els.errorBox.textContent = error.message || '读取状态失败，请刷新重试'
    }
  }

  async function syncNow() {
    if (busy) return
    busy = true
    els.syncNow.disabled = true
    els.syncNow.textContent = '同步中…'
    try {
      const response = await send({ type: 'dataroost-single:sync-now' })
      render(response.status)
    } catch (error) {
      await refresh()
      els.errorBox.hidden = false
      els.errorBox.className = 'error'
      els.errorBox.textContent = error.message || '同步失败'
    } finally {
      busy = false
      els.syncNow.disabled = false
      els.syncNow.textContent = '立即同步一次'
    }
  }

  els.syncNow.addEventListener('click', syncNow)
  els.openOptions.addEventListener('click', openOptionsPage)
  els.setupOpen.addEventListener('click', openOptionsPage)

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== 'local') return
    if (changes[STATUS_KEY] && changes[STATUS_KEY].newValue) {
      render(changes[STATUS_KEY].newValue)
    }
  })

  refresh()
  window.setInterval(refresh, 5000)
})()
