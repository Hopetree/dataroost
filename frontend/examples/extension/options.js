;(function () {
  'use strict'

  const els = {
    form: document.getElementById('config-form'),
    baseUrl: document.getElementById('base-url'),
    token: document.getElementById('token'),
    collection: document.getElementById('collection'),
    statusPill: document.getElementById('status-pill'),
    statusDetail: document.getElementById('status-detail'),
    statsLine: document.getElementById('stats-line'),
    btnMerge: document.getElementById('btn-initialize-merge'),
    btnServerWins: document.getElementById('btn-initialize-server'),
    btnSync: document.getElementById('btn-sync'),
    btnRefresh: document.getElementById('btn-refresh'),
    entryForm: document.getElementById('entry-form'),
    entryKey: document.getElementById('entry-key'),
    entryValue: document.getElementById('entry-value'),
    entries: document.getElementById('entries'),
    toast: document.getElementById('toast'),
  }

  let busy = false
  let lastState = null

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;')
  }

  let toastTimer = null
  function toast(message) {
    els.toast.textContent = message
    els.toast.classList.add('show')
    if (toastTimer) clearTimeout(toastTimer)
    toastTimer = setTimeout(() => els.toast.classList.remove('show'), 3000)
  }

  function send(message) {
    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage(message, (response) => {
        const lastError = chrome.runtime.lastError
        if (lastError) {
          reject(new Error(lastError.message || '后台通信失败'))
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

  function setBusy(value) {
    busy = value
    for (const button of [els.btnMerge, els.btnServerWins, els.btnSync, els.btnRefresh]) {
      button.disabled = value
    }
  }

  function renderStatus(state) {
    const status = (state && state.status) || { state: 'unconfigured' }
    const stats = state && state.stats
    const pill = els.statusPill
    pill.className = 'pill'
    let label = '未配置'
    let detail = '请填写并保存连接配置。'
    if (status.state === 'synced') {
      pill.classList.add('ok')
      label = '已同步'
      detail =
        `最近同步：集合 ${status.collection || '-'}\n` +
        `拉取 ${status.pulled ?? 0} 条 · 推送 ${status.pushed ?? 0} 条 · 冲突 ${status.conflicts ?? 0} 个` +
        (status.resynced ? ' · 已完整重同步' : '') +
        `\n时间：${status.updatedAt || '-'}`
    } else if (status.state === 'needs_init') {
      pill.classList.add('warn')
      label = '待初始化'
      detail =
        `集合 ${status.collection || '-'} 尚未初始化（本地与服务器可能都有数据）。\n` +
        '请选择「初始化 · 合并（推荐）」或「初始化 · 以服务器为准」。'
    } else if (status.state === 'conflict') {
      pill.classList.add('warn')
      label = '检测到冲突'
      detail =
        `记录 ${status.id} 状态：${status.conflictStatus}\n` +
        (status.conflictId ? `本地修改已保存为冲突副本：${status.conflictId}\n` : '') +
        `时间：${status.updatedAt || '-'}`
    } else if (status.state === 'error') {
      pill.classList.add('err')
      label = '同步异常'
      detail = `${status.code || 'error'}：${status.message || '未知错误'}\n时间：${status.updatedAt || '-'}`
    } else if (status.state === 'unconfigured') {
      pill.classList.add('warn')
      label = '未配置'
      detail = '尚未配置 Token。填写上方连接配置并保存。'
    } else {
      detail = JSON.stringify(status, null, 2)
    }
    if (stats) {
      detail += `\n\n本地：记录 ${stats.recordCount} · 墓碑 ${stats.tombstoneCount} · 待推送 ${stats.pendingCount} · 失败 ${stats.failedCount} · 游标 seq ${stats.cursorSince}`
    }
    els.statusDetail.textContent = detail
    if (stats) {
      els.statsLine.textContent = `记录 ${stats.recordCount} · 待推送 ${stats.pendingCount} · 失败 ${stats.failedCount}`
    } else {
      els.statsLine.textContent = ''
    }
  }

  function renderEntries(state) {
    const entries = (state && state.entries) || {}
    const keys = Object.keys(entries).sort()
    if (keys.length === 0) {
      els.entries.innerHTML = '<div class="empty">还没有业务数据。写入第一个 key/value 后会立即进入本地 outbox 并触发同步。</div>'
      return
    }
    els.entries.innerHTML = keys
      .map(
        (key) =>
          `<div class="entry" data-key="${escapeHtml(key)}">` +
          `<span class="key">${escapeHtml(key)}</span>` +
          `<span class="value">${escapeHtml(entries[key])}</span>` +
          `<button type="button" class="small" data-action="delete">删除</button>` +
          `</div>`,
      )
      .join('')
  }

  function render(state) {
    lastState = state
    if (state && state.config && document.activeElement !== els.baseUrl && document.activeElement !== els.token) {
      els.baseUrl.value = state.config.baseUrl || ''
      if (!els.token.value) els.token.value = state.config.token || ''
      els.collection.value = state.config.collection || ''
    }
    renderStatus(state)
    renderEntries(state)
  }

  async function refresh() {
    try {
      const response = await send({ type: 'dataroost-example:get-state' })
      render(response.state)
    } catch (error) {
      toast('读取状态失败：' + error.message)
    }
  }

  async function runAction(fn, successMessage) {
    if (busy) return
    setBusy(true)
    try {
      const response = await fn()
      if (response && response.state) render(response.state)
      if (successMessage) toast(typeof successMessage === 'function' ? successMessage(response) : successMessage)
    } catch (error) {
      toast('操作失败：' + error.message)
      await refresh()
    } finally {
      setBusy(false)
    }
  }

  els.form.addEventListener('submit', (event) => {
    event.preventDefault()
    const config = {
      baseUrl: els.baseUrl.value.trim(),
      token: els.token.value.trim(),
      collection: els.collection.value.trim(),
    }
    if (!/^dr_[A-Za-z0-9_-]+$/.test(config.token)) {
      toast('Token 格式不正确，应为 dr_ 开头的字符串')
      return
    }
    runAction(
      () => send({ type: 'dataroost-example:save-config', config }),
      '配置已保存，正在连接 dataroost…',
    )
  })

  els.btnMerge.addEventListener('click', () => {
    runAction(
      () => send({ type: 'dataroost-example:initialize', strategy: 'merge' }),
      '首次接入完成（合并）',
    )
  })

  els.btnServerWins.addEventListener('click', () => {
    if (!window.confirm('“以服务器为准”会丢弃本地该集合的数据和未推送修改。确定继续吗？')) return
    runAction(
      () => send({ type: 'dataroost-example:initialize', strategy: 'server-wins' }),
      '首次接入完成（以服务器为准）',
    )
  })

  els.btnSync.addEventListener('click', () => {
    runAction(() => send({ type: 'dataroost-example:sync' }), '同步完成')
  })

  els.btnRefresh.addEventListener('click', () => {
    runAction(() => refresh(), null)
  })

  els.entryForm.addEventListener('submit', (event) => {
    event.preventDefault()
    const key = els.entryKey.value.trim()
    const value = els.entryValue.value
    if (!key) {
      toast('请输入 key')
      return
    }
    runAction(
      () => send({ type: 'dataroost-example:set-item', key, value }),
      '已写入本地并安排同步',
    ).then(() => {
      els.entryKey.value = ''
      els.entryValue.value = ''
      window.setTimeout(refresh, 1200)
    })
  })

  els.entries.addEventListener('click', (event) => {
    const target = event.target
    if (!target || !target.getAttribute) return
    if (target.getAttribute('data-action') !== 'delete') return
    const row = target.closest('.entry')
    if (!row) return
    const key = row.getAttribute('data-key')
    runAction(
      () => send({ type: 'dataroost-example:remove-item', key }),
      `已删除 ${key}，等待同步`,
    ).then(() => window.setTimeout(refresh, 1200))
  })

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== 'local') return
    if (changes['dataroost:example:status']) {
      refresh()
    }
  })

  refresh()
})()
