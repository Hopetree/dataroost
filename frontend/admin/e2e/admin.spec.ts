import { createServer } from 'node:http'
import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test'

const PASSWORD = 'e2e-password-123'
const PORT = Number(process.env.E2E_PORT || 8899)
const APPS_PORT = Number(process.env.E2E_APPS_PORT || PORT + 1)
const APPS_ORIGIN = `http://127.0.0.1:${APPS_PORT}`

async function loginViaApi(request: APIRequestContext): Promise<string> {
  const response = await request.post('/api/admin/login', { data: { password: PASSWORD } })
  expect(response.ok()).toBeTruthy()
  const data = (await response.json()) as { csrf_token: string }
  return data.csrf_token
}

async function setJsonEditor(page: Page, editorRoot: Locator, text: string): Promise<void> {
  const content = editorRoot.locator('.cm-content').first()
  await content.click()
  await page.keyboard.press(process.platform === 'darwin' ? 'Meta+A' : 'Control+A')
  await page.keyboard.insertText(text)
}

test('登录、未授权跳转与概览', async ({ page }) => {
  const mainHeading = (name: string) => page.getByRole('main').getByRole('heading', { name, exact: true })
  await page.goto('/admin/')
  await expect(page).toHaveURL(/\/admin\/login/)
  await expect(page.getByRole('heading', { name: 'DataRoost' })).toBeVisible()
  await page.getByRole('button', { name: '忘记密码？' }).click()
  await expect(page.getByText('python3.12 -B -m dataroost init --reset-password')).toBeVisible()

  // Wrong password shows an inline error.
  await page.getByPlaceholder('请输入管理员密码').fill('wrong-password')
  await page.getByRole('button', { name: '登录管理台' }).click()
  await expect(page.getByText('密码错误，请重试')).toBeVisible()

  // Correct password logs in and redirects to the overview.
  await page.getByPlaceholder('请输入管理员密码').fill(PASSWORD)
  await page.getByRole('button', { name: '登录管理台' }).click()
  await expect(page).toHaveURL(/\/admin\/?$/)
  await expect(mainHeading('概览')).toBeVisible()
  await expect(page.getByText('服务版本', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('数据库大小', { exact: true })).toBeVisible()
  await expect(page.getByText('全局序号 head')).toBeVisible()

  // Three-mode theme switching: light / dark / follow system.
  const html = page.locator('html')
  await expect(html).not.toHaveClass(/dark/)
  await page.getByRole('button', { name: '主题模式：跟随系统' }).click()
  await page.locator('.theme-menu-item').filter({ hasText: '深色' }).click()
  await expect(html).toHaveClass(/dark/)
  await expect(page.getByRole('button', { name: '主题模式：深色' })).toBeVisible()
  await page.getByRole('button', { name: '主题模式：深色' }).click()
  await page.locator('.theme-menu-item').filter({ hasText: '浅色' }).click()
  await expect(html).not.toHaveClass(/dark/)
  await expect(page.getByRole('button', { name: '主题模式：浅色' })).toBeVisible()
  await page.getByRole('button', { name: '主题模式：浅色' }).click()
  await page.locator('.theme-menu-item').filter({ hasText: '跟随系统' }).click()
  await expect(page.getByRole('button', { name: '主题模式：跟随系统' })).toBeVisible()

  // Reload keeps the session (cookie + /session fetch).
  await page.reload()
  await expect(mainHeading('概览')).toBeVisible()

  // Logout returns to the login page and protects routes again.
  await page.getByRole('button', { name: '退出' }).click()
  await expect(page).toHaveURL(/\/admin\/login/)
  await page.goto('/admin/clients')
  await expect(page).toHaveURL(/\/admin\/login/)
})

test('长页面滚动时侧边栏保持固定', async ({ page }) => {
  const request = page.request
  await loginViaApi(request)
  await page.setViewportSize({ width: 1280, height: 700 })
  await page.goto('/admin/settings')
  await expect(page.getByRole('main').getByRole('heading', { name: '设置（只读）', exact: true })).toBeVisible()
  const scrollHeight = await page.evaluate(() => document.documentElement.scrollHeight)
  expect(scrollHeight).toBeGreaterThan(900)
  await page.evaluate(() => window.scrollTo(0, 600))
  const sidebarTop = await page.locator('.sidebar').evaluate((el) => el.getBoundingClientRect().top)
  expect(sidebarTop).toBe(0)
})

test('托管应用菜单：概览入口、列表、搜索与新标签打开', async ({ page, context }) => {
  await loginViaApi(page.request)
  await page.goto('/admin/')
  await expect(
    page.getByRole('main').getByRole('heading', { name: '概览', exact: true }),
  ).toBeVisible()

  const overviewPanel = page.locator('.hosted-panel')
  await expect(overviewPanel).toContainText('共 1 个 · 1 个分类')
  const quickLink = overviewPanel.getByRole('link', { name: /Roost Todo/ })
  await expect(quickLink).toHaveAttribute('href', `${APPS_ORIGIN}/apps/todo/`)
  await expect(quickLink).toContainText('示例 · /apps/todo/')

  await page
    .getByRole('navigation', { name: '主导航' })
    .getByRole('link', { name: '托管应用' })
    .click()
  await expect(page).toHaveURL(/\/admin\/apps$/)
  await expect(
    page.getByRole('main').getByRole('heading', { name: '托管应用', exact: true }),
  ).toBeVisible()

  const card = page.locator('.app-card')
  await expect(card).toHaveCount(1)
  await expect(card).toContainText('Roost Todo')
  await expect(card).toContainText('/apps/todo/')
  await expect(card).toContainText('DataRoost 单 HTML 待办示例：离线可用、双向同步与冲突副本演示')
  await expect(card).toContainText('示例')
  await expect(card).toContainText('#待办')
  await expect(card).toContainText('#离线同步')

  const search = page.getByPlaceholder('搜索名称、标题、描述、分类或标签')
  await search.fill('离线同步')
  await expect(card).toHaveCount(1)
  await search.fill('不存在的应用')
  await expect(card).toHaveCount(0)
  await expect(page.getByText('没有符合条件的托管应用。')).toBeVisible()
  await page.getByRole('button', { name: '清空筛选' }).first().click()
  await expect(card).toHaveCount(1)

  const filterBar = page.locator('.filter-bar')
  await filterBar.getByRole('button', { name: /^示例/ }).click()
  await expect(card).toHaveCount(1)
  await expect(page.locator('.apps-title')).toContainText('筛选出 1 / 1 个')
  await filterBar.getByRole('button', { name: /^#待办/ }).click()
  await expect(card).toHaveCount(1)
  await filterBar.getByRole('button', { name: /^#待办/ }).click()
  await expect(card).toHaveCount(1)
  await filterBar.getByRole('button', { name: /^全部/ }).click()
  await expect(card).toHaveCount(1)
  await expect(page.locator('.apps-title')).toContainText('共 1 个')

  const [newPage] = await Promise.all([
    context.waitForEvent('page'),
    card.getByRole('link', { name: /打开/ }).click(),
  ])
  await newPage.waitForLoadState('domcontentloaded')
  expect(newPage.url()).toContain('/apps/todo/')
  await newPage.close()
})

test('托管应用元数据编辑：预填、保存并持久化', async ({ page }) => {
  await loginViaApi(page.request)
  await page.goto('/admin/apps')
  const card = page.locator('.app-card[data-app-name="todo"]')
  await expect(card).toBeVisible()
  await card.getByRole('button', { name: '编辑元数据' }).click()

  const dialog = page.getByRole('dialog', { name: /编辑元数据/ })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByPlaceholder('例如 江南百景图 · 江南人物志')).toHaveValue('Roost Todo')
  await expect(dialog.getByPlaceholder('例如 游戏 / 工具 / 数据')).toHaveValue('示例')
  await expect(dialog.getByPlaceholder('用逗号分隔，例如：待办, 离线同步, 工具')).toHaveValue(
    '待办, 单 HTML, 离线同步',
  )

  await dialog.getByPlaceholder('例如 江南百景图 · 江南人物志').fill('Roost Todo（已编辑）')
  await dialog.getByPlaceholder('例如 NEW / 示例').fill('已编辑')
  await dialog.getByPlaceholder('用逗号分隔，例如：待办, 离线同步, 工具').fill('待办, 已编辑')
  await dialog.getByRole('button', { name: '保存元数据' }).click()

  await expect(dialog).toBeHidden()
  await expect(page.getByText('已保存 todo 的元数据')).toBeVisible()
  await expect(card).toContainText('Roost Todo（已编辑）')
  await expect(card).toContainText('已编辑')
  await expect(card).toContainText('#已编辑')

  await page.reload({ waitUntil: 'networkidle' })
  await expect(page.locator('.app-card[data-app-name="todo"]')).toContainText('Roost Todo（已编辑）')
})

test('集合管理、记录 CRUD、409 冲突、版本对比与恢复', async ({ page }) => {
  const request = page.request
  const mainHeading = (name: string) => page.getByRole('main').getByRole('heading', { name, exact: true })
  const csrf = await loginViaApi(request)
  await page.goto('/admin/collections')
  await expect(mainHeading('集合管理')).toBeVisible()

  // Create collection.
  await page.getByRole('button', { name: '新建集合' }).first().click()
  const createDialog = page.getByRole('dialog', { name: '新建集合' })
  await createDialog.getByPlaceholder('例如 todo.tasks 或 ext.page-scroll.settings').fill('e2e.tasks')
  await createDialog.getByRole('button', { name: '创建', exact: true }).click()
  await expect(page.getByRole('cell', { name: 'e2e.tasks' })).toBeVisible()
  const row = page.getByRole('row', { name: /e2e\.tasks/ })
  await expect(row.getByText('doc', { exact: true })).toBeVisible()
  await expect(row.getByText('v1', { exact: true })).toBeVisible()

  // Edit schema version.
  await row.getByRole('button', { name: '修改 schema 版本' }).click()
  const schemaDialog = page.getByRole('dialog', { name: '修改 schema 版本' })
  await schemaDialog.locator('input').fill('3')
  await schemaDialog.getByRole('button', { name: '保存', exact: true }).click()
  await expect(row.getByText('v3', { exact: true })).toBeVisible()

  // Enter records and create a record via the JSON editor dialog.
  await row.getByRole('button', { name: '查看记录' }).click()
  await expect(page).toHaveURL(/\/admin\/collections\/e2e\.tasks\/records$/)
  await page.getByRole('button', { name: '新建记录' }).first().click()
  const recordDialog = page.getByRole('dialog', { name: '新建记录' })
  const dialogEditor = recordDialog.locator('.json-editor')
  const dialogBox = await recordDialog.locator('.el-dialog').boundingBox()
  const editorBox = await dialogEditor.boundingBox()
  expect(dialogBox).not.toBeNull()
  expect(editorBox).not.toBeNull()
  // The editor must fill the dialog width, not shrink inside Element Plus's flex form content.
  expect(editorBox!.width).toBeGreaterThan(dialogBox!.width - 48)
  expect(editorBox!.height).toBeGreaterThanOrEqual(278)
  await recordDialog.getByPlaceholder('例如 task-001').fill('task-1')
  await setJsonEditor(page, recordDialog, '{"title":"hello","done":false}')
  await recordDialog.getByRole('button', { name: '创建记录' }).click()
  await expect(page).toHaveURL(/\/admin\/collections\/e2e\.tasks\/records\/task-1$/)
  await expect(page.getByRole('heading', { name: /task-1/ })).toBeVisible()
  await expect(page.locator('.editor-panel .cm-content')).toContainText('"hello"')

  // Edit and save -> rev 2.
  await setJsonEditor(page, page.locator('.editor-panel'), '{"title":"edited","done":false}')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  await expect(page.getByText('已保存为版本号 #2')).toBeVisible()
  await expect(page.locator('.kv-list')).toContainText('#2')

  // Another client updates the record -> stale UI save gets 409 with current record.
  const apiUpdate = await request.put('/api/admin/collections/e2e.tasks/records/task-1', {
    headers: { 'X-CSRF-Token': csrf },
    data: {
      base_rev: 2,
      payload: { title: 'from-api', done: false },
      mutation_id: 'e2e-api-update-0001',
    },
  })
  expect(apiUpdate.status()).toBe(200)
  expect((await apiUpdate.json()) as { rev: number }).toMatchObject({ rev: 3 })

  await setJsonEditor(page, page.locator('.editor-panel'), '{"title":"local-stale","done":false}')
  await page.getByRole('button', { name: '保存', exact: true }).click()
  const conflictPanel = page.locator('.conflict-panel')
  await expect(conflictPanel).toBeVisible()
  await expect(conflictPanel).toContainText('409 rev_mismatch')
  await expect(conflictPanel).toContainText('版本号 #3')
  await expect(conflictPanel).toContainText('from-api')

  // Compare local vs server in the merge view.
  await conflictPanel.getByRole('button', { name: '对比差异' }).click()
  const diffDialog = page.getByRole('dialog')
  await expect(diffDialog.locator('.cm-mergeView')).toBeVisible()
  await expect(diffDialog).toContainText('服务器当前版本号 #3')
  await page.keyboard.press('Escape')
  await expect(diffDialog).toBeHidden()

  // Load latest discards local edits and clears the conflict.
  await conflictPanel.getByRole('button', { name: '加载最新版本（放弃本地修改）' }).click()
  await expect(conflictPanel).toBeHidden()
  await expect(page.locator('.editor-panel .cm-content')).toContainText('from-api')
  await expect(page.locator('.kv-list')).toContainText('#3')

  // Version history: default selects latest two; compare and restore rev 1.
  await page.getByRole('button', { name: '版本历史' }).click()
  await expect(page).toHaveURL(/\/versions$/)
  await expect(page.getByRole('main').getByRole('heading', { name: /版本历史/ })).toBeVisible()
  await expect(page.locator('.el-table__body tbody tr')).toHaveCount(3)
  await page.getByRole('button', { name: /对比所选（2\/2）/ }).click()
  const versionsDiff = page.getByRole('dialog', { name: '版本对比' })
  await expect(versionsDiff.locator('.cm-mergeView')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(versionsDiff).toBeHidden()

  const versionRow = page
    .locator('.el-table__body tbody tr')
    .filter({ has: page.locator('td:nth-child(2)', { hasText: '#1' }) })
  await versionRow.getByRole('button', { name: '恢复', exact: true }).click()
  const confirm = page.getByRole('dialog', { name: '从历史版本恢复' })
  await confirm.getByRole('button', { name: '恢复此版本' }).click()
  await expect(page.getByText(/已恢复版本 #1/)).toBeVisible()
  await expect(page.locator('.el-table__body tbody tr')).toHaveCount(4)
  await expect(page.locator('.el-table__body tbody tr').first()).toContainText('#4')

  // Back to detail: restored payload and rev 4.
  await page.getByRole('button', { name: '返回记录详情' }).first().click()
  await expect(page.locator('.editor-panel .cm-content')).toContainText('"hello"')
  await expect(page.locator('.kv-list')).toContainText('#4')

  // Delete -> tombstone; save resurrects it on the tombstone rev.
  await page.getByRole('button', { name: '删除', exact: true }).click()
  await page.getByRole('dialog', { name: '删除记录' }).getByRole('button', { name: '确认删除' }).click()
  await expect(page.getByRole('heading', { name: /task-1/ })).toContainText('墓碑')
  await expect(page.locator('.tombstone-banner')).toBeVisible()
  await expect(page.locator('.kv-list')).toContainText('#5')
  await page.getByRole('button', { name: '恢复为存活记录' }).click()
  await expect(page.getByRole('heading', { name: /task-1/ })).toContainText('存活')
  await expect(page.locator('.kv-list')).toContainText('#6')

  // Delete the collection and its contents from the collection list.
  await page.goto('/admin/collections')
  await expect(row.getByText('v3', { exact: true })).toBeVisible()
  // All collection columns fit the table without horizontal scrolling or clipped cells.
  const collectionTable = page.locator('.collections-table')
  const clippedCells = await collectionTable.evaluate((table) => {
    const wrap = table.querySelector('.el-scrollbar__wrap') as HTMLElement | null
    const overflow = wrap ? wrap.scrollWidth - wrap.clientWidth : 0
    const clipped = Array.from(table.querySelectorAll('.el-table__cell .cell'))
      .filter((cell) => (cell as HTMLElement).scrollWidth > (cell as HTMLElement).clientWidth + 1)
      .map((cell) => (cell.textContent || '').trim())
    return { overflow, clipped }
  })
  expect(clippedCells.overflow).toBeLessThanOrEqual(1)
  expect(clippedCells.clipped).toEqual([])
  await row.getByRole('button', { name: '删除', exact: true }).click()
  const deleteCollectionDialog = page.getByRole('dialog', { name: '删除集合' })
  await deleteCollectionDialog.getByRole('button', { name: '确认删除' }).click()
  await expect(page.getByText('集合 e2e.tasks 已删除')).toBeVisible()
  await expect(page.getByRole('cell', { name: 'e2e.tasks' })).toHaveCount(0)
})

test('客户端 Token、备份与只读设置', async ({ page }) => {
  const request = page.request
  const mainHeading = (name: string) => page.getByRole('main').getByRole('heading', { name, exact: true })
  await loginViaApi(request)
  await page.goto('/admin/clients')
  await expect(mainHeading('客户端')).toBeVisible()

  await page.getByRole('button', { name: '新建客户端' }).first().click()
  const createDialog = page.getByRole('dialog', { name: '新建客户端' })
  await createDialog.getByPlaceholder('例如 页面滚动按钮扩展 / 待办单页应用').fill('E2E 客户端')
  await createDialog.getByText('单 HTML 应用', { exact: true }).click()
  await createDialog.getByText('7 天', { exact: true }).click()
  await createDialog.getByRole('button', { name: '创建并生成 Token' }).click()

  const tokenDialog = page.getByRole('dialog', { name: '客户端已创建' })
  await expect(tokenDialog).toBeVisible()
  const token1 = (await tokenDialog.locator('.token-value').textContent())?.trim() ?? ''
  expect(token1).toMatch(/^dr_[A-Za-z0-9_-]+$/)
  await tokenDialog.getByRole('button', { name: '我已保存' }).click()
  await expect(tokenDialog).toBeHidden()

  const row = page.getByRole('row', { name: /E2E 客户端/ })
  await expect(row).toBeVisible()
  await expect(row.getByText('正常', { exact: true })).toBeVisible()
  await expect(row.getByText('全部集合', { exact: true })).toBeVisible()
  await expect(row.locator('.expiry-text')).toContainText('至 ')

  // Update expiry to never expires.
  await row.getByRole('button', { name: '有效期' }).click()
  const expiryDialog = page.getByRole('dialog', { name: '修改有效期' })
  await expect(expiryDialog).toBeVisible()
  await expiryDialog.getByText('永不过期', { exact: true }).click()
  await expiryDialog.getByRole('button', { name: '保存有效期' }).click()
  await expect(expiryDialog).toBeHidden()
  await expect(row.locator('.expiry-text')).toHaveText('永不过期')

  // Rotate issues a new token.
  await row.getByRole('button', { name: '轮换 Token' }).click()
  await page.getByRole('dialog', { name: '轮换 Token' }).getByRole('button', { name: '轮换 Token' }).click()
  const rotateDialog = page.getByRole('dialog', { name: '新的客户端 Token' })
  await expect(rotateDialog).toBeVisible()
  const token2 = (await rotateDialog.locator('.token-value').textContent())?.trim() ?? ''
  expect(token2).toMatch(/^dr_/)
  expect(token2).not.toBe(token1)
  await rotateDialog.getByRole('button', { name: '我已保存' }).click()

  // Revoke changes status and exposes delete for the revoked client.
  await row.getByRole('button', { name: '吊销', exact: true }).click()
  await page.getByRole('dialog', { name: '吊销客户端' }).getByRole('button', { name: '确认吊销' }).click()
  await expect(row.getByText('已吊销', { exact: true })).toBeVisible()
  await expect(row.getByRole('button', { name: '轮换 Token' })).toHaveCount(0)
  await expect(row.getByRole('button', { name: '吊销', exact: true })).toHaveCount(0)

  // Old token is rejected by the sync API.
  const denied = await request.get('/api/v1/meta', { headers: { Authorization: `Bearer ${token1}` } })
  expect(denied.status()).toBe(401)

  // Delete the revoked client permanently.
  await row.getByRole('button', { name: '删除', exact: true }).click()
  await page.getByRole('dialog', { name: '删除客户端' }).getByRole('button', { name: '确认删除' }).click()
  await expect(page.getByText('客户端已删除')).toBeVisible()
  await expect(row).toHaveCount(0)

  // Backups.
  await page.goto('/admin/backups')
  await expect(mainHeading('备份')).toBeVisible()
  await page.getByRole('button', { name: '立即备份' }).first().click()
  await expect(page.getByText(/备份已创建/)).toBeVisible()
  const backupRow = page.locator('.el-table__body tbody tr').first()
  await expect(backupRow).toContainText('dataroost-')
  const href = await backupRow.locator('a.download-link').getAttribute('href')
  expect(href).toMatch(/^\/api\/admin\/backups\/dataroost-/)
  const download = await request.get(href as string)
  expect(download.status()).toBe(200)
  expect(download.headers()['content-type']).toContain('application/octet-stream')
  const body = await download.body()
  expect(body.subarray(0, 15).toString('utf8')).toBe('SQLite format 3')

  // Settings (read-only).
  await page.goto('/admin/settings')
  await expect(mainHeading('设置（只读）')).toBeVisible()
  await expect(page.getByText('网络与安全')).toBeVisible()
  await expect(page.getByText('请求与数据限制')).toBeVisible()
  await expect(page.getByText('limits.max_payload_bytes')).toBeVisible()
  await expect(page.getByText('retention.tombstone_retention_days')).toBeVisible()
})

test('客户端集合范围：长集合名完整显示不截断', async ({ page }) => {
  const request = page.request
  const csrf = await loginViaApi(request)
  const longCollection = 'ext-work-todo.settings-and-extra-long-scope-name'
  const collectionResp = await request.post('/api/admin/collections', {
    headers: { 'X-CSRF-Token': csrf },
    data: { name: longCollection, mode: 'kv' },
  })
  expect(collectionResp.ok()).toBeTruthy()
  const clientResp = await request.post('/api/admin/clients', {
    headers: { 'X-CSRF-Token': csrf },
    data: {
      name: 'E2E 长集合客户端',
      kind: 'extension',
      collections: [longCollection],
    },
  })
  expect(clientResp.ok()).toBeTruthy()
  const clientData = (await clientResp.json()) as { client: { id: string } }

  try {
    await page.goto('/admin/clients')
    const row = page.getByRole('row', { name: /E2E 长集合客户端/ })
    await expect(row).toBeVisible()
    const tag = row.locator('.collection-tags .el-tag').first()
    await expect(tag).toHaveText(longCollection)
    const geometry = await tag.evaluate((element) => {
      const tagEl = element as HTMLElement
      const cell = tagEl.closest('.cell') as HTMLElement
      const tagRect = tagEl.getBoundingClientRect()
      const cellRect = cell.getBoundingClientRect()
      return {
        whiteSpace: getComputedStyle(tagEl).whiteSpace,
        tagFits: tagEl.scrollWidth <= tagEl.clientWidth + 1,
        cellFits: cell.scrollWidth <= cell.clientWidth + 1,
        withinCell: tagRect.right <= cellRect.right + 1 && tagRect.left >= cellRect.left - 1,
      }
    })
    expect(geometry.whiteSpace).toBe('normal')
    expect(geometry.tagFits).toBe(true)
    expect(geometry.cellFits).toBe(true)
    expect(geometry.withinCell).toBe(true)
  } finally {
    await request.post(`/api/admin/clients/${clientData.client.id}/revoke`, {
      headers: { 'X-CSRF-Token': csrf },
    })
    await request.delete(`/api/admin/clients/${clientData.client.id}`, {
      headers: { 'X-CSRF-Token': csrf },
    })
    await request.delete(`/api/admin/collections/${longCollection}`, {
      headers: { 'X-CSRF-Token': csrf },
    })
  }
})

test('单 HTML 托管示例：首次接入、离线编辑、冲突副本与恢复同步', async ({ page, context }) => {
  const request = page.request
  const csrf = await loginViaApi(request)
  const created = await request.post('/api/admin/clients', {
    headers: { 'X-CSRF-Token': csrf },
    data: { name: 'demo-e2e', kind: 'app', collections: null },
  })
  expect(created.status()).toBe(201)
  const { token } = (await created.json()) as { token: string }

  // Legacy main-origin URL redirects to the isolated apps origin.
  await page.goto('/apps/todo/')
  await expect(page).toHaveURL(`${APPS_ORIGIN}/apps/todo/`)
  await expect(page.getByRole('heading', { name: 'Roost Todo' })).toBeVisible()
  await page.locator('#token-input').fill(token)
  await page.getByRole('button', { name: '保存并连接' }).click()
  await expect(page.locator('#app-panel')).toBeVisible()
  await expect(page.locator('#board-title')).toHaveValue('我的待办')

  // Add a task online; it should sync automatically.
  await page.locator('#new-task').fill('第一项')
  await page.locator('#add-form button[type="submit"]').click()
  await expect(page.locator('#task-list')).toContainText('第一项')
  await expect.poll(async () => await page.locator('#meta-line').textContent()).toContain('待推送 0')
  await expect.poll(async () => await page.locator('#meta-line').textContent()).toContain('游标 seq ')

  const headers = { Authorization: `Bearer ${token}` }
  const snapshot = async () => {
    const response = await request.get('/api/v1/collections/demo.todo/changes?since=0', { headers })
    expect(response.status()).toBe(200)
    const data = (await response.json()) as {
      records: Array<{ id: string; payload: { tasks?: Array<{ text: string }> }; rev: number }>
    }
    return data.records
  }
  let records = await snapshot()
  expect(records.find((r) => r.id === 'board')?.payload.tasks?.map((t) => t.text)).toEqual(['第一项'])

  // Go offline, add a task (pending in outbox), while another client updates the board.
  await context.setOffline(true)
  await page.locator('#new-task').fill('离线任务')
  await page.locator('#add-form button[type="submit"]').click()
  await expect(page.locator('#task-list')).toContainText('离线任务')
  await expect.poll(async () => await page.locator('#meta-line').textContent()).toContain('待推送 1')

  const remoteUpdate = await request.post('/api/v1/batch', {
    headers: { ...headers, 'Content-Type': 'application/json' },
    data: {
      mutations: [
        {
          mutation_id: 'e2e-demo-remote-0001',
          collection: 'demo.todo',
          id: 'board',
          op: 'put',
          base_rev: 1,
          payload: {
            title: '远程标题',
            tasks: [
              {
                id: 'task-remote',
                text: '远程任务',
                done: false,
                createdAt: '2026-12-25T08:00:00.000Z',
              },
            ],
          },
        },
      ],
    },
  })
  expect(remoteUpdate.status()).toBe(200)
  const remoteResults = (await remoteUpdate.json()) as { results: Array<{ status: string }> }
  expect(remoteResults.results[0].status).toBe('applied')

  // Back online and sync: doc conflict -> conflict copy upload + server value adopted.
  await context.setOffline(false)
  await page.getByRole('button', { name: '立即同步' }).click()
  await expect(page.locator('#conflict-panel')).toBeVisible()
  await expect(page.locator('#conflict-list')).toContainText('~conflict~')
  await expect(page.locator('#task-list')).toContainText('远程任务')
  await expect(page.locator('#task-list')).not.toContainText('离线任务')
  await expect.poll(async () => await page.locator('#meta-line').textContent()).toContain('待推送 0')

  records = await snapshot()
  const board = records.find((r) => r.id === 'board')
  expect(board?.payload.tasks?.map((t) => t.text)).toEqual(['远程任务'])
  const copy = records.find((r) => r.id.includes('~conflict~'))
  expect(copy?.payload.tasks?.map((t) => t.text)).toEqual(['第一项', '离线任务'])

  // Reload keeps the token and synced state (IndexedDB persistence).
  await page.reload()
  await expect(page.locator('#app-panel')).toBeVisible()
  await expect(page.locator('#task-list')).toContainText('远程任务')
  await expect(page.locator('#meta-line')).toContainText('待推送 0')

  // Invalid token shows a clear error.
  await page.getByRole('button', { name: '更换 Token' }).click()
  await page.locator('#token-input').fill('dr_invalid-token')
  await page.getByRole('button', { name: '保存并连接' }).click()
  await expect(page.locator('#setup-alert')).toContainText('Token 无效或已吊销')
})

test('AI 管理：模型配置、会话筛选与全局对话抽屉', async ({ page }) => {
  const request = page.request
  const csrf = await loginViaApi(request)
  const mainHeading = (name: string) => page.getByRole('main').getByRole('heading', { name, exact: true })
  await page.goto('/admin/ai')
  await expect(mainHeading('AI 管理')).toBeVisible()
  await expect(page.getByText('未配置', { exact: true })).toBeVisible()
  await expect(page.getByPlaceholder('例如 http://127.0.0.1:8000/v1')).toBeVisible()

  const response = await request.put('/api/admin/ai/settings', {
    headers: { 'X-CSRF-Token': csrf },
    data: {
      base_url: 'http://127.0.0.1:18080/v1',
      api_key: 'e2e-model-key',
      models: ['e2e-model-a', 'e2e-model-b'],
      default_model: 'e2e-model-a',
    },
  })
  expect(response.ok()).toBeTruthy()

  await page.reload()
  await expect(mainHeading('AI 管理')).toBeVisible()
  await expect(page.getByText('已配置', { exact: true })).toBeVisible()
  await expect(page.getByPlaceholder('例如 http://127.0.0.1:8000/v1')).toHaveValue(
    'http://127.0.0.1:18080/v1',
  )

  // Conversation management: filters, date shortcuts and batch delete state.
  await page.getByRole('tab', { name: '会话管理' }).click()
  await expect(page.getByPlaceholder('按对话标题搜索')).toBeVisible()
  await expect(page.getByText('仅看有待确认操作')).toBeVisible()
  await expect(page.getByRole('button', { name: '批量删除' })).toBeDisabled()
  await page.locator('.filter-date-range input').first().click()
  await expect(page.getByText('今天', { exact: true })).toBeVisible()
  await expect(page.getByText('最近 7 天', { exact: true })).toBeVisible()
  await page.keyboard.press('Escape')

  // Reusable prompts: create, list and edit enabled state.
  await page.getByRole('tab', { name: '常用提示词' }).click()
  await expect(page.getByRole('button', { name: '新建提示词' }).first()).toBeVisible()
  await page.getByRole('button', { name: '新建提示词' }).first().click()
  const promptDialog = page.getByRole('dialog', { name: '新建提示词' })
  await promptDialog.getByPlaceholder('例如：数据汇总').fill('数据汇总')
  await promptDialog
    .getByPlaceholder(/请输入提示词内容/)
    .fill('请汇总平台当前所有集合与记录数量')
  await promptDialog.getByRole('button', { name: '保存' }).click()
  await expect(promptDialog).toBeHidden()
  await expect(page.getByRole('cell', { name: '数据汇总' })).toBeVisible()

  // Topbar AI assistant drawer works everywhere and has no model config button.
  await page.goto('/admin/')
  await expect(mainHeading('概览')).toBeVisible()
  await page.locator('.topbar').getByRole('button', { name: 'AI 助手', exact: true }).click()
  const drawer = page.locator('.ai-chat-drawer')
  await expect(drawer).toBeVisible()
  await expect(drawer.getByText('在任意页面快速对话')).toBeVisible()
  await expect(drawer.getByRole('button', { name: '模型配置', exact: true })).toHaveCount(0)
  const composer = drawer.getByPlaceholder(
    '描述你要读取或处理的数据，例如：查看 todo.tasks 集合的记录并总结...',
  )
  await expect(composer).toBeEnabled()
  await expect(drawer.getByText('常用提示词')).toBeVisible()
  await drawer.getByRole('button', { name: '数据汇总' }).click()
  await expect(composer).toHaveValue('请汇总平台当前所有集合与记录数量')
  await drawer.locator('.el-drawer__close-btn').click()
  await expect(drawer).toBeHidden()
})

test('创建应用：上传单页面 HTML', async ({ page, context }) => {
  await loginViaApi(page.request)
  await page.goto('/admin/apps')
  await page.getByRole('button', { name: '创建应用' }).first().click()
  const dialog = page.getByRole('dialog', { name: '创建应用' })
  await expect(dialog).toBeVisible()
  await dialog.locator('#create-app-name').fill('e2e.uploaded')
  await dialog.locator('#create-app-file').setInputFiles({
    name: 'uploaded.html',
    mimeType: 'text/html',
    buffer: Buffer.from(
      '<!doctype html><html><head><title>E2E 上传应用</title>' +
        '<meta name="description" content="通过管理台上传的单页应用"></head>' +
        '<body><h1>Uploaded OK</h1></body></html>',
      'utf-8',
    ),
  })
  await expect(dialog.locator('.file-picked')).toContainText('uploaded.html')
  await dialog.getByRole('button', { name: '创建应用' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('应用 e2e.uploaded 已创建')).toBeVisible()

  const card = page.locator('.app-card[data-app-name="e2e.uploaded"]')
  await expect(card).toContainText('E2E 上传应用')
  await expect(card).toContainText('通过管理台上传的单页应用')
  const [newPage] = await Promise.all([
    context.waitForEvent('page'),
    card.getByRole('link', { name: /打开/ }).click(),
  ])
  await newPage.waitForLoadState('domcontentloaded')
  expect(newPage.url()).toContain('/apps/e2e.uploaded/')
  await expect(newPage.getByRole('heading', { name: 'Uploaded OK' })).toBeVisible()
  await newPage.close()
})

test('更新应用：重新上传包并选择是否覆盖元数据', async ({ page }) => {
  const request = page.request
  const csrf = await loginViaApi(request)
  const initialHtml =
    '<!doctype html><html><head><title>旧页面标题</title></head>' +
    '<body><h1>Old Version</h1></body></html>'
  const created = await request.post('/api/admin/apps?name=e2e.update&filename=old.html', {
    headers: { 'X-CSRF-Token': csrf, 'Content-Type': 'text/html' },
    data: Buffer.from(initialHtml, 'utf-8'),
  })
  expect(created.ok()).toBeTruthy()
  const metadataResponse = await request.put('/api/admin/apps/e2e.update/metadata', {
    headers: { 'X-CSRF-Token': csrf },
    data: {
      title: '保留的旧元数据',
      description: '旧描述',
      category: '旧分类',
      tags: ['旧标签'],
    },
  })
  expect(metadataResponse.ok()).toBeTruthy()

  await page.goto('/admin/apps')
  const card = page.locator('.app-card[data-app-name="e2e.update"]')
  await expect(card).toBeVisible()
  await expect(card).toContainText('保留的旧元数据')

  await card.getByRole('button', { name: '更新应用' }).click()
  const dialog = page.getByRole('dialog', { name: /更新应用/ })
  await expect(dialog).toBeVisible()
  const newHtml =
    '<!doctype html><html><head><title>新页面标题</title>' +
    '<meta name="description" content="新页面描述"></head>' +
    '<body><h1>New Version</h1></body></html>'
  await dialog.locator('#update-app-file').setInputFiles({
    name: 'new.html',
    mimeType: 'text/html',
    buffer: Buffer.from(newHtml, 'utf-8'),
  })
  const overwrite = dialog.getByRole('checkbox', { name: '覆盖现有元数据' })
  await expect(overwrite).not.toBeChecked()
  await dialog.getByRole('button', { name: '更新应用' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('应用 e2e.update 已更新')).toBeVisible()
  await expect(card).toContainText('保留的旧元数据')
  await expect(card).toContainText('旧描述')
  await expect(card).not.toContainText('新页面标题')
  expect(await (await request.get('/apps/e2e.update/')).text()).toContain('New Version')

  await card.getByRole('button', { name: '更新应用' }).click()
  const dialog2 = page.getByRole('dialog', { name: /更新应用/ })
  await expect(dialog2).toBeVisible()
  const overwriteHtml =
    '<!doctype html><html><head><title>覆盖后的页面标题</title>' +
    '<meta name="description" content="覆盖后的页面描述"></head>' +
    '<body><h1>Overwritten Version</h1></body></html>'
  await dialog2.locator('#update-app-file').setInputFiles({
    name: 'v3.html',
    mimeType: 'text/html',
    buffer: Buffer.from(overwriteHtml, 'utf-8'),
  })
  await dialog2.getByText('覆盖现有元数据', { exact: true }).click()
  await dialog2.getByRole('button', { name: '更新应用' }).click()
  await expect(dialog2).toBeHidden()
  await expect(card).toContainText('覆盖后的页面标题')
  await expect(card).toContainText('覆盖后的页面描述')
  await expect(card).not.toContainText('保留的旧元数据')
  await expect(card).not.toContainText('旧分类')
  expect(await (await request.get('/apps/e2e.update/')).text()).toContain('Overwritten Version')
})

test('集合导出与导入：JSON 文件合并导入并下载 NDJSON', async ({ page }) => {
  const request = page.request
  await loginViaApi(request)
  const document = {
    format: 'dataroost.collection.v1',
    exported_at: '2026-12-31T00:00:00.000Z',
    collection: { name: 'e2e.imported', mode: 'doc', schema_version: 1 },
    record_count: 1,
    records: [{ id: 'e2e-1', payload: { hello: 'world' } }],
  }
  await page.goto('/admin/collections')
  await page.getByRole('button', { name: '导入集合' }).click()
  const dialog = page.getByRole('dialog', { name: '导入集合' })
  await expect(dialog).toBeVisible()
  await dialog.locator('#collection-import-file').setInputFiles({
    name: 'e2e-import.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(document), 'utf-8'),
  })
  await expect(dialog.locator('.file-picked')).toContainText('e2e-import.json')
  const nameInput = dialog.getByPlaceholder('例如 todo.tasks 或 todo.copy')
  await expect(nameInput).toHaveValue('e2e.imported')
  await dialog.getByRole('button', { name: '开始导入' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText(/已导入 e2e\.imported/)).toBeVisible()

  const row = page.locator('.el-table__row').filter({ hasText: 'e2e.imported' })
  await expect(row).toBeVisible()
  const record = await request.get('/api/admin/collections/e2e.imported/records/e2e-1')
  expect(record.ok()).toBeTruthy()
  expect((await record.json()).record.payload).toEqual({ hello: 'world' })

  const [download] = await Promise.all([
    page.waitForEvent('download'),
    (async () => {
      await row.getByRole('button', { name: /导出/ }).click()
      await page
        .locator('.el-dropdown-menu__item')
        .filter({ hasText: '导出 NDJSON' })
        .filter({ visible: true })
        .click()
    })(),
  ])
  expect(download.suggestedFilename()).toMatch(/^dataroost-e2e\.imported-.*\.ndjson$/)
})

test('托管应用：重命名与删除', async ({ page }) => {
  const request = page.request
  const csrf = await loginViaApi(request)
  const created = await request.post('/api/admin/apps?name=e2e.rename&filename=old.html', {
    headers: { 'X-CSRF-Token': csrf, 'Content-Type': 'text/html' },
    data: Buffer.from(
      '<!doctype html><html><head><title>Rename App</title></head>' +
        '<body><h1>Rename OK</h1></body></html>',
      'utf-8',
    ),
  })
  expect(created.ok()).toBeTruthy()

  await page.goto('/admin/apps')
  const card = page.locator('.app-card[data-app-name="e2e.rename"]')
  await expect(card).toBeVisible()
  await card.getByRole('button', { name: '重命名' }).click()
  const renameDialog = page.getByRole('dialog', { name: /重命名应用/ })
  await expect(renameDialog).toBeVisible()
  await renameDialog.locator('#rename-app-name').fill('e2e.renamed')
  await renameDialog.getByRole('button', { name: '确认重命名' }).click()
  await expect(renameDialog).toBeHidden()
  await expect(page.getByText('应用 e2e.rename 已重命名为 e2e.renamed')).toBeVisible()

  const renamedCard = page.locator('.app-card[data-app-name="e2e.renamed"]')
  await expect(renamedCard).toBeVisible()
  expect(await (await request.get('/apps/e2e.renamed/')).text()).toContain('Rename OK')
  expect((await request.get('/apps/e2e.rename/')).status()).toBe(404)

  await renamedCard.getByRole('button', { name: '删除' }).click()
  const deleteDialog = page.getByRole('dialog', { name: '删除托管应用' })
  await deleteDialog.getByRole('button', { name: '确认删除' }).click()
  await expect(page.getByText('应用 e2e.renamed 已删除')).toBeVisible()
  await expect(renamedCard).toHaveCount(0)
  expect((await request.get('/apps/e2e.renamed/')).status()).toBe(404)
})

test('审计日志：时间线与筛选', async ({ page }) => {
  const request = page.request
  const csrf = await loginViaApi(request)
  const collectionResponse = await request.post('/api/admin/collections', {
    headers: { 'X-CSRF-Token': csrf },
    data: { name: 'e2e.audit', mode: 'doc' },
  })
  expect(collectionResponse.status()).toBe(201)
  const putResponse = await request.put('/api/admin/collections/e2e.audit/records/audit-1', {
    headers: { 'X-CSRF-Token': csrf },
    data: { base_rev: 0, payload: { v: 1 }, mutation_id: 'e2e-audit-0001' },
  })
  expect(putResponse.ok()).toBeTruthy()

  await page.goto('/admin/audit')
  await expect(page.locator('.page-heading h1')).toHaveText('审计日志')
  await expect(page.locator('.el-table__header-wrapper')).toContainText('全局序号')
  await expect(page.locator('.el-table__header-wrapper')).toContainText('版本号')
  const filterBar = page.locator('.audit-filter-bar')
  await expect(filterBar).toHaveCSS('display', 'flex')
  await expect(filterBar).toHaveCSS('padding-left', '20px')
  await expect(filterBar).toHaveCSS('border-bottom-style', 'solid')
  await expect(
    filterBar.getByPlaceholder('操作者（admin / ai / import / cl_...）'),
  ).toBeVisible()
  const actorBox = await filterBar.locator('.audit-filter-actor').boundingBox()
  expect(actorBox).not.toBeNull()
  expect(actorBox!.width).toBeGreaterThanOrEqual(300)
  await filterBar.getByPlaceholder('集合名（精确匹配）').fill('e2e.audit')
  await page.getByRole('button', { name: '查询' }).click()
  const row = page.locator('.el-table__row').filter({ hasText: 'audit-1' })
  await expect(row).toBeVisible()
  await expect(row).toContainText('写入')
  await expect(row).toContainText('admin')
  await row.getByRole('link', { name: 'audit-1' }).click()
  await expect(page).toHaveURL(/\/admin\/collections\/e2e\.audit\/records\/audit-1$/)
})

test('修改管理员密码：保留当前会话并可使新密码登录', async ({ page, request }) => {
  await loginViaApi(page.request)
  await page.goto('/admin/')
  await expect(
    page.getByRole('main').getByRole('heading', { name: '概览', exact: true }),
  ).toBeVisible()

  await page.getByRole('button', { name: '管理员菜单' }).click()
  await page.getByText('修改密码', { exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '修改密码' })
  await expect(dialog).toBeVisible()
  await dialog.getByPlaceholder('请输入当前密码').fill('e2e-password-123')
  await dialog.getByPlaceholder('请输入新密码（至少 8 个字符）').fill('new-password-456')
  await dialog.getByPlaceholder('请再次输入新密码').fill('different-password')
  await dialog.getByRole('button', { name: '确认修改' }).click()
  await expect(page.getByText('两次输入的新密码不一致')).toBeVisible()
  await dialog.getByPlaceholder('请再次输入新密码').fill('new-password-456')
  await dialog.getByRole('button', { name: '确认修改' }).click()
  await expect(dialog).toBeHidden()
  await expect(page.getByText('密码已修改，其他管理会话已失效')).toBeVisible()

  await page.reload()
  await expect(
    page.getByRole('main').getByRole('heading', { name: '概览', exact: true }),
  ).toBeVisible()
  expect(
    (await request.post('/api/admin/login', { data: { password: 'e2e-password-123' } })).status(),
  ).toBe(401)
  expect(
    (await request.post('/api/admin/login', { data: { password: 'new-password-456' } })).status(),
  ).toBe(200)

  // Restore the original password so shared test state stays consistent.
  await page.getByRole('button', { name: '管理员菜单' }).click()
  await page.getByText('修改密码', { exact: true }).click()
  const restoreDialog = page.getByRole('dialog', { name: '修改密码' })
  await restoreDialog.getByPlaceholder('请输入当前密码').fill('new-password-456')
  await restoreDialog.getByPlaceholder('请输入新密码（至少 8 个字符）').fill('e2e-password-123')
  await restoreDialog.getByPlaceholder('请再次输入新密码').fill('e2e-password-123')
  await restoreDialog.getByRole('button', { name: '确认修改' }).click()
  await expect(restoreDialog).toBeHidden()
})

test('AI 助手过程：实时展示模型分析与工具调用状态', async ({ page }) => {
  const request = page.request
  const csrf = await loginViaApi(request)
  let upstreamCalls = 0
  const upstream = createServer((req, res) => {
    if (req.method !== 'POST' || !req.url?.endsWith('/chat/completions')) {
      res.writeHead(404)
      res.end()
      return
    }
    let raw = ''
    req.on('data', (chunk: Buffer) => {
      raw += chunk.toString()
    })
    req.on('end', () => {
      upstreamCalls += 1
      const call = upstreamCalls
      const payload =
        call === 1
          ? {
              choices: [
                {
                  message: {
                    role: 'assistant',
                    content: null,
                    tool_calls: [
                      {
                        id: 'call_e2e_settings',
                        type: 'function',
                        function: { name: 'get_settings', arguments: '{}' },
                      },
                      {
                        id: 'call_e2e_missing',
                        type: 'function',
                        function: {
                          name: 'get_record',
                          arguments: JSON.stringify({ collection: 'missing', id: 'x' }),
                        },
                      },
                    ],
                  },
                },
              ],
            }
          : {
              choices: [
                {
                  message: {
                    role: 'assistant',
                    content: '平台当前监听 127.0.0.1，已读取只读配置。',
                  },
                },
              ],
            }
      setTimeout(
        () => {
          res.writeHead(200, { 'Content-Type': 'application/json' })
          res.end(JSON.stringify(payload))
        },
        call === 1 ? 600 : 1200,
      )
    })
  })
  await new Promise<void>((resolve) => upstream.listen(0, '127.0.0.1', resolve))
  const address = upstream.address()
  const port = typeof address === 'object' && address ? address.port : 0
  try {
    const longModel = 'e2e-stream-model-with-very-long-name-for-overflow-layout-regression'
    const settingsResponse = await request.put('/api/admin/ai/settings', {
      headers: { 'X-CSRF-Token': csrf },
      data: {
        base_url: `http://127.0.0.1:${port}/v1`,
        api_key: 'e2e-stream-key',
        models: [longModel],
        default_model: longModel,
      },
    })
    expect(settingsResponse.ok()).toBeTruthy()

    await page.goto('/admin/')
    await page.locator('.topbar').getByRole('button', { name: 'AI 助手', exact: true }).click()
    const drawer = page.locator('.ai-chat-drawer')
    await expect(drawer).toBeVisible()
    await drawer.getByRole('button', { name: '新建对话' }).click()
    const composer = drawer.getByPlaceholder(
      '描述你要读取或处理的数据，例如：查看 todo.tasks 集合的记录并总结...',
    )
    await composer.fill(
      '读取平台当前配置并检查所有集合同步状态以及托管应用客户端备份信息用于验证超长标题省略显示',
    )
    await drawer.getByRole('button', { name: '发送' }).click()

    const liveTrace = drawer.locator('.process-trace.live')
    await expect(liveTrace).toBeVisible()
    await expect(liveTrace).toContainText('AI 执行过程')
    await expect(liveTrace).toContainText('模型分析（第 1 轮）')
    await expect(liveTrace).toContainText('分析中')

    await expect(drawer.getByText('平台当前监听 127.0.0.1，已读取只读配置。')).toBeVisible({
      timeout: 15_000,
    })
    const storedTrace = drawer.locator('.process-trace').last()
    await expect(storedTrace).toBeVisible()
    await expect(storedTrace).toContainText('执行过程')
    await expect(storedTrace).toContainText('2 个工具调用')
    await expect(storedTrace).toContainText('1 个失败')
    await expect(storedTrace).toContainText('有失败')
    await storedTrace.locator('.trace-header').click()
    await expect(storedTrace).toContainText('读取平台当前生效配置')
    await expect(storedTrace).toContainText('get_settings')
    await expect(storedTrace).toContainText('读取记录 missing/x')
    await expect(storedTrace).toContainText('get_record')
    await expect(storedTrace).toContainText('成功')
    await expect(storedTrace).toContainText('失败')
    await expect(storedTrace).toContainText('集合不存在')
    await expect(storedTrace).toContainText('耗时')
    expect(upstreamCalls).toBe(2)

    // Long conversation title/model/time must be clipped inside the sidebar
    // without causing horizontal overflow in Chromium/Firefox/WebKit.
    const conversationItem = drawer.locator('.conversation-item').first()
    await expect(conversationItem).toBeVisible()
    const overflow = await conversationItem.evaluate((element) => {
      const item = element as HTMLElement
      const title = item.querySelector('.conversation-title') as HTMLElement
      const meta = item.querySelector('.conversation-meta') as HTMLElement
      const list = item.parentElement as HTMLElement
      const titleStyle = getComputedStyle(title)
      const metaStyle = getComputedStyle(meta)
      return {
        titleOverflow: titleStyle.textOverflow,
        metaOverflow: metaStyle.textOverflow,
        titleClipped: title.scrollWidth > title.clientWidth,
        metaClipped: meta.scrollWidth > meta.clientWidth,
        itemNoOverflow: item.scrollWidth <= item.clientWidth + 1,
        listNoOverflow: list.scrollWidth <= list.clientWidth + 1,
      }
    })
    expect(overflow.titleOverflow).toBe('ellipsis')
    expect(overflow.metaOverflow).toBe('ellipsis')
    expect(overflow.titleClipped).toBe(true)
    expect(overflow.metaClipped).toBe(true)
    expect(overflow.itemNoOverflow).toBe(true)
    expect(overflow.listNoOverflow).toBe(true)
  } finally {
    await new Promise<void>((resolve) => upstream.close(() => resolve()))
  }
})
