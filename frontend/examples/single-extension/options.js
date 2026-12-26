;(function () {
  'use strict'

  const STATUS_KEY = 'dataroost:single:status'
  const els = {
    pill: document.getElementById('status-pill'),
    alarmState: document.getElementById('alarm-state'),
    form: document.getElementById('config-form'),
    baseUrl: document.getElementById('base-url'),
    token: document.getElementById('token'),
    toggleToken: document.getElementById('toggle-token'),
    collection: document.getElementById('collection'),
    docCollection: document.getElementById('doc-collection'),
    interval: document.getElementById('interval'),
    saveConfig: document.getElementById('save-config'),
    configHint: document.getElementById('config-hint'),
    syncStatusText: document.getElementById('sync-status-text'),
    syncCount: document.getElementById('sync-count'),
    lastSync: document.getElementById('last-sync'),
    lastTick: document.getElementById('last-tick'),
    intervalLabel: document.getElementById('interval-label'),
    statusDetail: document.getElementById('status-detail'),
    errorBox: document.getElementById('error-box'),
    btnMerge: document.getElementById('btn-merge'),
    btnServerWins: document.getElementById('btn-server-wins'),
    btnSync: document.getElementById('btn-sync'),
    btnRefresh: document.getElementById('btn-refresh'),
    statsLine: document.getElementById('stats-line'),
    entryForm: document.getElementById('entry-form'),
    entryKey: document.getElementById('entry-key'),
    entryValue: document.getElementById('entry-value'),
    entries: document.getElementById('entries'),
    docStatsLine: document.getElementById('doc-stats-line'),
    docEntryForm: document.getElementById('doc-entry-form'),
    docEntryId: document.getElementById('doc-entry-id'),
    docEntryPayload: document.getElementById('doc-entry-payload'),
    docEntries: document.getElementById('doc-entries'),
    toast: document.getElementById('toast'),
  }

  let currentState = null
  let formDirty = false
  let busy = false
  let toastTimer = null

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;')
  }

  function toast(message) {
    els.toast.textContent = message
    els.toast.classList.add('show')
    if (toastTimer) clearTimeout(toastTimer)
    toastTimer = setTimeout(() => els.toast.classList.remove('show'), 3200)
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

  function stateLabel(status) {
    if (!status) return '加载中'
    if (status.configured === false || status.state === 'unconfigured') return '未配置'
    const map = {
      synced: '已同步',
      syncing: '同步中…',
      starting: '启动中…',
      needs_init: '待初始化',
      error: '同步异常',
      idle: '等待同步',
    }
    return map[status.state] || status.state || '未知状态'
  }

  function setFormValues(config) {
    els.baseUrl.value = config.baseUrl || ''
    els.token.value = config.token || ''
    els.collection.value = config.collection || ''
    els.docCollection.value = config.docCollection || ''
    const intervalValue = String(config.intervalMinutes ?? 0.5)
    let hasOption = Array.from(els.interval.options).some((option) => option.value === intervalValue)
    if (!hasOption) {
      const option = document.createElement('option')
      option.value = intervalValue
      option.textContent = `${intervalValue} 分钟`
      els.interval.appendChild(option)
    }
    els.interval.value = intervalValue
    formDirty = false
  }

  function setBusy(value) {
    busy = value
    const configured =
      currentState &&
      currentState.status &&
      currentState.status.configured !== false &&
      currentState.status.state !== 'unconfigured'
    els.saveConfig.disabled = value
    els.btnRefresh.disabled = value
    els.btnSync.disabled = value || !configured
    els.btnMerge.disabled = value || !configured
    els.btnServerWins.disabled = value || !configured
    els.entryForm.querySelector('button[type="submit"]').disabled = value || !configured
    els.docEntryForm.querySelector('button[type="submit"]').disabled = value || !configured
  }

  function renderEntries(status, configured) {
    if (!configured) {
      els.entries.innerHTML = '<div class="empty">保存配置并连接后，这里会显示当前集合的键值数据。</div>'
      return
    }
    const records = status.records || {}
    const keys = Object.keys(records).sort((a, b) => a.localeCompare(b))
    if (keys.length === 0) {
      els.entries.innerHTML = '<div class="empty">暂无数据，写入第一个 key/value 或等待服务器同步。</div>'
      return
    }
    els.entries.innerHTML = keys
      .map(
        (key) =>
          `<div class="entry" data-key="${escapeHtml(key)}">` +
          `<span class="key">${escapeHtml(key)}</span>` +
          `<span class="value">${escapeHtml(records[key])}</span>` +
          `<button type="button" class="small" data-action="delete">删除</button>` +
          `</div>`,
      )
      .join('')
  }

  function renderDocEntries(status, configured) {
    if (!configured) {
      els.docEntries.innerHTML = '<div class="empty">保存配置并连接后，这里会显示当前 DOC 集合的文档数据。</div>'
      return
    }
    const records = Array.isArray(status.docRecords) ? status.docRecords : []
    if (records.length === 0) {
      els.docEntries.innerHTML = '<div class="empty">暂无文档数据，写入第一条 JSON 文档或等待同步。</div>'
      return
    }
    els.docEntries.innerHTML = records
      .map((record) => {
        let payloadText = ''
        try {
          payloadText = JSON.stringify(record.payload)
        } catch {
          payloadText = String(record.payload)
        }
        const reserved = record.id === 'extension-status'
        return (
          `<div class="entry doc-entry" data-id="${escapeHtml(record.id)}">` +
          `<span class="key">${escapeHtml(record.id)}<span class="rev">rev #${escapeHtml(record.rev ?? 0)}${
            reserved ? ' · 自动状态文档' : ''
          }</span></span>` +
          `<span class="value mono-value">${escapeHtml(payloadText)}</span>` +
          (reserved
            ? ''
            : '<button type="button" class="small" data-action="delete-doc">删除</button>') +
          `</div>`
        )
      })
      .join('')
  }

  function renderDetail(state) {
    const status = state.status || {}
    const config = state.config || {}
    const lines = []
    lines.push(`状态：${stateLabel(status)}${status.trigger ? ` · ${triggerText(status.trigger)}` : ''}`)
    lines.push(`服务：${status.baseUrl || config.baseUrl || '—'}`)
    lines.push(`KV 集合：${status.collection || config.collection || '—'}`)
    lines.push(`DOC 集合：${status.docCollection || config.docCollection || '—'}`)
    lines.push(
      `定时：${intervalText(status.intervalMinutes || config.intervalMinutes)} · ${
        state.scheduled ? 'alarm 已创建' : 'alarm 未创建'
      }`,
    )
    if (status.syncCount !== undefined) {
      lines.push(`定时次数：${status.syncCount} · 上次定时触发：${status.lastTimerTick || '—'}`)
    }
    if (status.stats) {
      lines.push(
        `KV 本地统计：记录 ${status.stats.recordCount ?? 0} · 墓碑 ${status.stats.tombstoneCount ?? 0} · 待推送 ${
          status.stats.pendingCount ?? 0
        } · 失败 ${status.stats.failedCount ?? 0} · 游标 seq ${status.stats.cursorSince ?? 0}`,
      )
    }
    if (status.docStats) {
      lines.push(
        `DOC 本地统计：记录 ${status.docStats.recordCount ?? 0} · 墓碑 ${
          status.docStats.tombstoneCount ?? 0
        } · 待推送 ${status.docStats.pendingCount ?? 0} · 失败 ${
          status.docStats.failedCount ?? 0
        } · 游标 seq ${status.docStats.cursorSince ?? 0}`,
      )
    }
    if (status.lastSummary) {
      const s = status.lastSummary
      lines.push(`KV 最近一轮：拉取 ${s.pulled ?? 0} · 推送 ${s.pushed ?? 0} · 冲突 ${s.conflicts ?? 0}`)
    }
    if (status.lastDocSummary) {
      const s = status.lastDocSummary
      lines.push(`DOC 最近一轮：拉取 ${s.pulled ?? 0} · 推送 ${s.pushed ?? 0} · 冲突 ${s.conflicts ?? 0}`)
    }
    if (status.updatedAt) lines.push(`更新时间：${status.updatedAt}`)
    els.statusDetail.textContent = lines.join('\n')
  }

  function render(state) {
    if (!state) return
    currentState = state
    const config = state.config || {}
    const status = state.status || {}
    const configured =
      status.configured !== false && status.state !== 'unconfigured' && Boolean(config.token)

    if (!formDirty) setFormValues(config)

    // pill
    els.pill.className = 'pill'
    if (!configured) {
      els.pill.classList.add('warn')
    } else if (status.state === 'synced') {
      els.pill.classList.add('ok')
    } else if (status.state === 'syncing' || status.state === 'starting') {
      els.pill.classList.add('busy')
    } else if (status.state === 'needs_init') {
      els.pill.classList.add('warn')
    } else if (status.state === 'error') {
      els.pill.classList.add('err')
    }
    els.pill.textContent = stateLabel(status)
    els.syncStatusText.textContent = `触发方式：${triggerText(status.trigger)}`
    els.alarmState.textContent = state.scheduled ? '定时任务已启用' : '定时任务未创建'

    els.syncCount.textContent = String(status.syncCount ?? 0)
    els.lastSync.textContent = status.lastSyncAt
      ? `${status.lastSyncAt.slice(11)} · ${triggerText(status.trigger)}`
      : '—'
    els.lastTick.textContent = status.lastTimerTick || '—'
    els.intervalLabel.textContent = intervalText(status.intervalMinutes || config.intervalMinutes)

    renderDetail(state)

    if (status.state === 'needs_init') {
      els.errorBox.hidden = false
      els.errorBox.className = 'error warn'
      els.errorBox.textContent =
        '本地与服务器都已有数据，需要显式选择初始化策略：点击「初始化 · 合并（推荐）」或「初始化 · 以服务器为准」。'
    } else if (status.lastError && status.lastError.code !== 'config_missing') {
      els.errorBox.hidden = false
      els.errorBox.className = 'error'
      els.errorBox.textContent = `${status.lastError.code}: ${status.lastError.message}`
    } else {
      els.errorBox.hidden = true
      els.errorBox.className = 'error'
      els.errorBox.textContent = ''
    }

    if (status.stats) {
      els.statsLine.textContent = `记录 ${status.stats.recordCount ?? 0} · 待推送 ${
        status.stats.pendingCount ?? 0
      } · 失败 ${status.stats.failedCount ?? 0}`
    } else {
      els.statsLine.textContent = ''
    }
    if (status.docStats) {
      els.docStatsLine.textContent = `记录 ${status.docStats.recordCount ?? 0} · 墓碑 ${
        status.docStats.tombstoneCount ?? 0
      } · 待推送 ${status.docStats.pendingCount ?? 0} · 失败 ${status.docStats.failedCount ?? 0}`
    } else {
      els.docStatsLine.textContent = ''
    }

    renderEntries(status, configured)
    renderDocEntries(status, configured)
    setBusy(busy)
  }

  async function refresh() {
    try {
      const state = await send({ type: 'dataroost-single:get-state' })
      render(state)
    } catch (error) {
      els.pill.className = 'pill err'
      els.pill.textContent = '未连接'
      els.errorBox.hidden = false
      els.errorBox.className = 'error'
      els.errorBox.textContent = error.message || '读取状态失败，请刷新重试'
    }
  }

  async function runAction(action, successMessage) {
    if (busy) return
    setBusy(true)
    try {
      const result = await action()
      if (result && result.status) render(result)
      else await refresh()
      if (successMessage) toast(typeof successMessage === 'function' ? successMessage(result) : successMessage)
    } catch (error) {
      toast(error.message || '操作失败')
      await refresh()
    } finally {
      setBusy(false)
    }
  }

  // mark config form dirty when user edits any field
  for (const input of [els.baseUrl, els.token, els.collection, els.docCollection]) {
    input.addEventListener('input', () => {
      formDirty = true
    })
  }
  els.interval.addEventListener('change', () => {
    formDirty = true
  })

  els.toggleToken.addEventListener('click', () => {
    const show = els.token.type === 'password'
    els.token.type = show ? 'text' : 'password'
    els.toggleToken.textContent = show ? '隐藏' : '显示'
  })

  els.form.addEventListener('submit', (event) => {
    event.preventDefault()
    const config = {
      baseUrl: els.baseUrl.value.trim(),
      token: els.token.value.trim(),
      collection: els.collection.value.trim(),
      docCollection: els.docCollection.value.trim(),
      intervalMinutes: Number(els.interval.value),
    }
    if (!/^dr_[A-Za-z0-9_-]+$/.test(config.token)) {
      toast('Token 格式不正确，应为 dr_ 开头的字符串')
      return
    }
    if (busy) return
    setBusy(true)
    send({ type: 'dataroost-single:save-config', config })
      .then(async (state) => {
        formDirty = false
        render(state)
        toast('配置已保存，已按新配置连接并初始化')
      })
      .catch(async (error) => {
        toast(error.message || '保存配置失败')
        await refresh()
      })
      .finally(() => setBusy(false))
  })

  els.btnMerge.addEventListener('click', () => {
    runAction(
      () => send({ type: 'dataroost-single:initialize', strategy: 'merge' }),
      '首次接入完成（合并）',
    )
  })

  els.btnServerWins.addEventListener('click', () => {
    if (!window.confirm('“以服务器为准”会丢弃本地该集合的数据和未推送修改。确定继续吗？')) return
    runAction(
      () => send({ type: 'dataroost-single:initialize', strategy: 'server-wins' }),
      '首次接入完成（以服务器为准）',
    )
  })

  els.btnSync.addEventListener('click', () => {
    runAction(() => send({ type: 'dataroost-single:sync-now' }), '同步完成')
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
      () => send({ type: 'dataroost-single:set-item', key, value }),
      `已写入 ${key} 并同步`,
    ).then(() => {
      els.entryKey.value = ''
      els.entryValue.value = ''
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
      () => send({ type: 'dataroost-single:remove-item', key }),
      `已删除 ${key} 并同步`,
    )
  })

  els.docEntryForm.addEventListener('submit', (event) => {
    event.preventDefault()
    const id = els.docEntryId.value.trim()
    const raw = els.docEntryPayload.value.trim()
    if (!id) {
      toast('请输入文档记录 ID')
      return
    }
    let payload
    try {
      payload = JSON.parse(raw)
    } catch {
      toast('JSON 载荷格式不正确，请检查引号、逗号与括号')
      return
    }
    runAction(
      () => send({ type: 'dataroost-single:set-doc', id, payload }),
      `已写入文档 ${id} 并同步`,
    ).then(() => {
      els.docEntryId.value = ''
      els.docEntryPayload.value = ''
    })
  })

  els.docEntries.addEventListener('click', (event) => {
    const target = event.target
    if (!target || !target.getAttribute) return
    if (target.getAttribute('data-action') !== 'delete-doc') return
    const row = target.closest('.entry')
    if (!row) return
    const id = row.getAttribute('data-id')
    runAction(
      () => send({ type: 'dataroost-single:remove-doc', id }),
      `已删除文档 ${id} 并同步`,
    )
  })

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== 'local') return
    if (changes[STATUS_KEY]) {
      refresh()
    }
  })

  refresh()
})()
