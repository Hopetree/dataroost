# 浏览器扩展对接指南

本文面向希望把自己的 Chromium 浏览器扩展（MV3，Chrome / Edge 等）接入 DataRoost 的开发者：扩展可以把配置、状态或业务数据存进 DataRoost 集合，获得本地持久化、离线队列、双向同步、版本历史与管理后台。

- 完整参考实现：`frontend/examples/single-extension/`（Popup 弹出页 + Options 选项页 + Background Service Worker）
- 同步 SDK 说明：`frontend/sync-sdk/README.md`
- 底层协议与错误码：`docs/protocol.md`（发布包内为 `PROTOCOL.md`）

> **重要原则：定时同步必须运行在 Background Service Worker（`background.js`）中，绝不能放在 Popup（点击图标的小弹窗）或 Options 页（`chrome-extension://<id>/options.html` 标签页）中。**
>
> 请先明确三个术语，后续排障和对接沟通都不要混用：
>
> | 术语 | 中文叫法 | 位置/配置 | 生命周期与是否适合定时同步 |
> | --- | --- | --- | --- |
> | **Popup** | 弹出页 / 显示页 | `popup.html`，`manifest.action.default_popup` | 点击工具栏图标出现的临时弹窗；失焦或关闭后立即销毁，内部 JS 与定时器全部停止。**不能承担定时同步** |
> | **Options page** | 选项页 / 管理页 | `options.html`，`manifest.options_page`（或 `options_ui`）；地址为 `chrome-extension://<扩展ID>/options.html` | 扩展内的普通独立标签页；**它不是后台页**。关闭标签页后 JS 结束，后台标签页还可能被浏览器节流/冻结，**同样不能承担定时同步** |
> | **Background Service Worker** | 后台服务工作线程（简称后台） | `background.js`，`manifest.background.service_worker`（MV3） | 无 UI 的事件驱动后台环境，空闲时可被浏览器回收；配合 `chrome.alarms` 可在到点时被唤醒，**是定时同步与 SDK 状态所有权的唯一正确位置** |
>
> 另外：MV2 旧称的 `background page`（`background.html`）在 MV3 中已由 Background Service Worker 取代；Options 页一直都不属于后台页面。扩展页面（Extension pages）是 popup、options 等扩展内页面的统称；注入到普通网页的脚本叫 Content Script。

## 1. 总体架构

```text
扩展页面（popup / options）
        │ chrome.runtime.sendMessage
        ▼
Service Worker（唯一同步入口）
        │  SDK: createClient / createSyncedStorage / createExtensionSync
        │  storage: adapters.chromeStorage（chrome.storage.local）
        ▼
DataRoost 服务 http://127.0.0.1:8654
        │  Authorization: Bearer dr_...
        ▼
集合（kv / doc） + 版本历史 + 管理台
```

推荐做法：

- **Service Worker 作为唯一同步所有者**：popup / options 不直接持久化 SDK 状态，只通过 `chrome.runtime.sendMessage` 读取状态或提交操作，避免多处并发写 `chrome.storage.local`。
- **SDK 状态与业务配置分开存放**：SDK 使用 `dataroost:<name>:state` 保留 key；扩展自己的配置（`baseUrl`、`token`、集合名、同步间隔）使用独立 key，例如 `my-ext:config`。
- **不依赖常驻内存**：MV3 Service Worker 随时可能被回收，所有需要跨唤醒保留的状态都必须落在 `chrome.storage.local`（SDK 适配器已自动处理）。
- **Token 不写死在代码里**：由用户在扩展管理页填写，保存到 `chrome.storage.local`。

## 2. 服务端准备

1. 启动 DataRoost 服务（默认 `http://127.0.0.1:8654`），确认 `/api/v1/health` 返回 `{"status":"ok",...}`。
2. 登录管理台 `http://127.0.0.1:8654/admin/`。
3. 在「集合管理」创建集合（也可以由 SDK 首次 `initialize()` 自动创建，但建议先建好以便配置 Token 白名单）：
   - 配置 / 键值类数据用 `kv`（例如 `ext.myext.settings`）；
   - 文档 / 对象类数据用 `doc`（例如 `ext.myext.notes`）；
   - 集合名规则：`^[a-z0-9][a-z0-9._-]{0,63}$`，模式创建后不可修改。
4. 在「客户端」→「新建客户端」：
   - 类型选择「浏览器扩展」；
   - 集合权限建议选择「仅允许指定集合」，只勾选该扩展需要的集合；
   - 提交后会**一次性显示明文 Token**（`dr_...`），请立即复制保存；服务端只保存哈希，之后无法再次查看。
5. 也可以用命令行创建 Token（`--collection` 可重复，不传表示允许所有集合；`--expires-in-days N` 可选设置有效期）：

   ```bash
   python3.12 -B -m dataroost create-token \
     --name "我的扩展" --kind extension --collection ext.myext.settings
   ```

创建时可设置有效期（永不过期 / 1·7·30·90 天 / 自定义，后续也可在列表中修改）；Token 被轮换、吊销、删除或到期后立即无法调用同步 API，一个扩展改换 Token 后需要在扩展管理页重新填写。

## 3. manifest 与 SDK 打包

推荐的最小权限示例：

```json
{
  "manifest_version": 3,
  "name": "My Extension",
  "version": "1.0.0",
  "permissions": ["storage", "alarms"],
  "host_permissions": ["http://127.0.0.1:8654/*"],
  "background": {
    "service_worker": "background.js",
    "type": "module"
  },
  "options_page": "options.html",
  "action": {
    "default_popup": "popup.html",
    "default_title": "My Extension"
  }
}
```

要点：

- `storage`：保存 SDK 状态、扩展配置和 Token。
- `alarms`：需要周期同步时申请；Chrome 120+ 最小周期为 0.5 分钟（30 秒），更旧内核会自动按 1 分钟处理。
- `host_permissions`：只申请实际使用的 DataRoost 来源（默认 `http://127.0.0.1:8654/*`）；如果通过 HTTPS、局域网 IP 或其它端口访问服务，需要改成对应来源并重新加载扩展。
- MV3 禁止远程加载可执行代码，**必须把 SDK 文件打包进扩展目录**。参考实现把产物放在 `vendor/dataroost-sync.esm.js`：

  ```bash
  # 仓库开发环境：构建 SDK 并刷新示例扩展的 vendor
  ./scripts/build_frontend.sh

  # 或手工复制构建产物
  cp server/dataroost/web/sdk/dataroost-sync.esm.js \
     your-extension/vendor/dataroost-sync.esm.js
  ```

- Service Worker 使用 ESM 时在 `background.js` 顶部 `import { ... } from './vendor/dataroost-sync.esm.js'`；若使用经典 Service Worker / IIFE，则通过 `importScripts('/vendor/dataroost-sync.iife.js')` 后使用全局 `Dataroost`。

## 4. 在后台接入 SDK

### 4.1 配置与状态存储

建议扩展自己维护两个本地 key：

- 配置：`my-ext:config` → `{ baseUrl, token, collection, intervalMinutes }`；
- 状态摘要：`my-ext:status` → 供 popup / options 展示（只放可公开状态，不放 Token）。

Token 格式校验可参考 `single-extension`：以 `dr_` 开头、仅包含字母数字、下划线和连字符。注意 **不要在日志里打印 Token**。

### 4.2 KV 集合：createSyncedStorage

适合扩展配置、开关、缓存等字符串键值数据（值必须是字符串，复杂结构自行 `JSON.stringify` / `JSON.parse`）：

```js
// background.js
import { createSyncedStorage, adapters } from './vendor/dataroost-sync.esm.js'

const CONFIG_KEY = 'my-ext:config'
let storePromise = null

async function getStore() {
  if (!storePromise) {
    storePromise = (async () => {
      const { [CONFIG_KEY]: config } = await chrome.storage.local.get(CONFIG_KEY)
      if (!config?.token || !config?.collection) {
        throw new Error('尚未配置 Token 与集合')
      }
      return createSyncedStorage({
        collection: config.collection,
        storage: adapters.chromeStorage({ name: 'my-ext' }),
        baseUrl: config.baseUrl || 'http://127.0.0.1:8654',
        token: config.token,
        maxRetries: 1,
        retryBaseDelayMs: 400,
      })
    })().catch((error) => {
      storePromise = null
      throw error
    })
  }
  return storePromise
}

async function ensureInitialized(store) {
  const stats = await store.stats()
  if (stats.initialized) return
  try {
    // 仅一侧有数据时自动按 merge 处理；两侧都有数据时抛出 strategy_required。
    await store.initialize()
  } catch (error) {
    if (error?.code === 'strategy_required') {
      // 把状态标为「待初始化」，由管理页让用户显式选择 merge / server-wins。
      await chrome.storage.local.set({ 'my-ext:needsInit': true })
    }
    throw error
  }
}

// 普通写入/同步前：const store = await getStore(); await ensureInitialized(store)
// 用户显式选择策略后：await store.initialize({ strategy: 'merge' | 'server-wins' })
```

`createSyncedStorage` 暴露的方法：`getItem / setItem / removeItem / keys / entries / clear / sync / initialize / subscribe / stats`，以及底层的 `.client` 与 `.handle`。

- key 会被透明编码，不受记录 ID 规则限制；
- `setItem` / `removeItem` 先原子写入 `chrome.storage.local`（值 + outbox + base_rev），随后同步推送；离线时操作也不会丢失；
- 不要在 `chrome.storage.onChanged` 中直接把 SDK 的保留 key（`dataroost:` 前缀）当成业务变更处理。

### 4.3 doc 集合：createClient

适合结构化 JSON 文档（待办、笔记、列表等）：

```js
import { createClient, adapters } from './vendor/dataroost-sync.esm.js'

const client = await createClient({
  baseUrl: config.baseUrl || 'http://127.0.0.1:8654',
  token: config.token,
  storage: adapters.chromeStorage({ name: 'my-ext' }),
  collections: { 'ext.myext.notes': 'doc' },
  maxRetries: 1,
})

const notes = client.collection('ext.myext.notes')
notes.subscribe((event) => {
  if (event.type === 'conflict') {
    // 可提示用户查看冲突副本（event.conflictId），或写入状态摘要供管理页展示
    console.warn('已生成冲突副本', event.id, event.conflictId)
  } else if (event.type === 'error') {
    console.warn('同步错误', event.error.code, event.error.message)
  }
})

// 首次接入：不要直接写死 strategy；先 await notes.initialize()，捕获 strategy_required
// 后在管理页让用户选择，再调用 notes.initialize({ strategy: 'merge' | 'server-wins' })，见第 5 节
await notes.initialize()
await notes.put('note-001', { title: '示例', body: '内容', done: false })
await notes.sync()
const list = await notes.list() // 本地存活记录
```

`collection` 接口：`initialize / sync / put / delete / get / getRecord / list / listRecords / stats / retryFailed / subscribe`。`put`、`delete` 在本地写入后即返回，不会等待网络；同步由 `sync()` 或后台触发完成。

### 4.4 触发同步：定时、启动与手动

**定时同步的归属（兼容性关键）：**

- 同步逻辑、alarm 创建与监听器必须放在 **Background Service Worker**（`background.js`）；
- **Popup** 关闭即销毁，不能把定时器或同步逻辑放进去；它只适合展示状态、发送“立即同步”等消息；
- **Options 页** 虽然地址是 `chrome-extension://<id>/options.html`，但它只是扩展 UI 标签页，不是后台页。关闭 Options 页后其脚本结束，后台标签页的定时器还可能被节流/冻结，因此**不能依赖 Options 页执行周期同步**；它只负责配置、初始化引导与数据管理；
- 正确结构下，配置保存后即可关闭 Options 页，关闭 Popup 或 Options 页都不影响后台按 `chrome.alarms` 继续同步；
- 首次安装自动打开 Options 页只是引导用户完成配置，不代表需要一直保持该页面打开。

MV3 Service Worker 会在空闲时被回收，**不要依赖 `setInterval` 或内存定时器**。周期同步应使用 `chrome.alarms`。

最简单的方式是使用 SDK 的 `createExtensionSync`（`permissions` 需包含 `storage` 与 `alarms`）：

```js
import { createExtensionSync } from './vendor/dataroost-sync.esm.js'

const store = await getStore()
const controller = createExtensionSync({
  client: store.client,
  chrome,
  alarmName: 'my-ext-sync',
  periodInMinutes: 0.5, // 默认 5 分钟；最小 0.5（Chrome 120+ 30 秒）
  debounceMs: 1500,
  onError: (error) => console.warn('后台同步失败', error.code, error.message),
})
controller.start()
await controller.syncNow() // 手动触发；并发调用会复用同一个 Promise
```

`createExtensionSync` 会处理：安装/启动、`chrome.alarms` 周期、业务存储 key 变化（忽略 `dataroost:` 保留前缀，防抖）、手动 `syncNow()`。由于 `client.sync()` 只会同步已初始化的集合，使用前应先完成首次接入（`initialize()`），或等用户保存配置并初始化成功后再调用 `controller.start()`。

如果需要在**每次定时触发时先执行额外动作**（例如写同步心跳、更新页面状态），或希望在 Service Worker 被唤醒的第一时间同步注册监听器，可参考 `frontend/examples/single-extension/background.js` 的模式：

- 在脚本**顶层同步注册** `chrome.alarms.onAlarm`、`chrome.runtime.onInstalled`、`chrome.runtime.onStartup`、`chrome.runtime.onMessage` 监听器；
- 监听器回调内再异步读取配置、创建 client、执行 `syncedStorage.sync()`；
- 所有同步任务用 Promise 串行队列（如 `syncChain`）排队，避免定时与手动同步并发导致计数或状态互相覆盖；
- 每次写入/删除后将最新状态摘要写入 `my-ext:status`，供 popup / options 通过 `storage.onChanged` 或消息获取。

兼容性注意：

- 本示例面向 Chromium 系（Chrome / Edge）MV3：Chrome 120+ 的 alarm 最小周期为 0.5 分钟（30 秒），更旧内核或其它浏览器可能需要至少 1 分钟，需以实际环境为准；
- 如需支持 Firefox / Safari，除 API 命名空间差异外，还要分别验证后台生命周期、alarm 最小周期与权限模型，不能假设与 Chrome 行为一致；
- SDK 的 `createExtensionSync` 同样需要在 Service Worker 中调用；若配置读取是异步的，优先参考 `single-extension` 的“顶层同步注册监听器 + 回调内异步执行”模式，避免 Service Worker 被事件唤醒时错过监听器注册。

### 4.5 popup / options 与后台通信

扩展页面不要各自创建 client，推荐统一发消息：

```js
// popup.js / options.js
function send(message) {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(message, (response) => {
      const lastError = chrome.runtime.lastError
      if (lastError) return reject(new Error(lastError.message))
      if (!response?.ok) return reject(new Error(response?.error?.message || '操作失败'))
      resolve(response)
    })
  })
}

const state = await send({ type: 'my-ext:get-state' })
```

```js
// background.js（消息处理示例）
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  handleMessage(message)
    .then((result) => sendResponse({ ok: true, ...result }))
    .catch((error) => sendResponse({ ok: false, error: { code: error.code, message: error.message } }))
  return true // 异步响应必须返回 true
})
```

配置表单保存后，后台应重启同步控制器/清空缓存的 `storePromise`，并重置 alarm（`chrome.alarms.create` 会覆盖同名 alarm）。参考实现的消息协议见 `single-extension/background.js`。

## 5. 首次接入、冲突与错误处理

### 首次接入策略

`initialize()` 的行为：

- 本地与服务器都只有一侧有数据：未指定策略时自动按 `merge` 处理，安全拉取或上传；
- 本地与服务器**都已有存活数据**且未传 `strategy`：抛出 `strategy_required`，不做任何修改；
- 此时必须在 UI 上让用户显式选择：
  - `merge`（推荐）：保留两侧数据；`doc` 下同一记录两侧修改不同时生成冲突副本，不静默覆盖；
  - `server-wins`：丢弃本地该集合的数据与待推送修改，完全采用服务器快照——UI 必须二次确认。

扩展管理页应提供初始化入口；后台捕获 `strategy_required` 后把状态标记为「待初始化」，用户选择后调用：

```js
const store = await getStore() // 复用第 4.2 节，不自动触发 initialize()
await store.initialize({ strategy: 'merge' }) // 或 'server-wins'
```

### 冲突与事件

通过 `collection.subscribe(listener)` 或 `client.subscribe(listener)` 监听：

| 事件 | 说明 |
| --- | --- |
| `synced` | 一轮同步完成：`pulled / pushed / conflicts / resynced` |
| `conflict` | 产生冲突或冲突副本：`id`、`status`、`serverRecord`、`localPayload`、`conflictId` |
| `error` | 单条校验失败、网络/HTTP 错误等 |
| `local-change` | 本地 `put` / `delete` 后触发 |

- `doc` 冲突时 SDK 会把本地载荷保存为新的冲突副本记录并上传，然后采用服务器版本；管理台或扩展 UI 应提示用户核对并清理。
- `kv` 基于旧 `rev` 的写入由服务端返回 `superseded` 并按到达顺序采用最后写入者（LWW），不生成冲突副本或冲突事件；只有 `conflict` / `deleted_conflict` 等结果才会生成冲突副本并触发冲突事件，详见 `docs/protocol.md`。
- 服务器墓碑被清理或从备份恢复导致游标失效时，SDK 会自动执行全量重同步（`resynced=true`），保留本地 pending 修改为冲突副本（`doc`）或按协议裁决，无需手工干预。
- 不可重试的单条错误（如 `invalid_payload`、`payload_too_large`）会标记为 failed 并跳过后续自动同步；用户重新编辑该记录，或调用 `retryFailed()` 后会再次尝试。

### 常见错误码

| 错误 / 现象 | 原因与处理 |
| --- | --- |
| `auth_error`（401） | Token 无效、已吊销、已过期或已轮换；让用户重新保存有效 Token，并清空缓存的 client |
| `forbidden`（403） | 集合不在 Token 白名单；在管理台调整白名单或新建 Token |
| `collection_mode_mismatch`（409） | 扩展声明的集合模式（`kv` / `doc`）与服务端已有集合不一致；模式不可修改，请换集合名或统一声明 |
| `strategy_required` | 两侧都有数据；按第 5 节让用户选择策略后重试 |
| `network_error` / `Failed to fetch` | 服务未启动、`baseUrl`/端口错误，或 `manifest.json` 的 `host_permissions` 未包含该来源 |
| `protocol_mismatch` | SDK 与服务端协议版本不兼容；升级插件内置的 SDK 文件 |
| `payload_too_large` / `invalid_payload` | 单条 payload 超过限制（默认 512 KiB）或不是合法 JSON；精简/拆分数据 |
| alarm 不触发 | 缺少 `alarms` 权限、Service Worker 启动报错，或周期低于内核允许的最小值；在 `chrome://extensions` 查看 Service Worker 控制台 |
| 保存后页面仍显示旧状态 | 确认后台写入状态后更新了 `chrome.storage.local` 并通知页面刷新（`storage.onChanged` 或消息响应） |

## 6. 验证清单

1. 在 `chrome://extensions` 开启开发者模式，「加载已解压的扩展程序」选择扩展目录。
2. 管理页填写 `baseUrl`、Token、集合名、同步间隔并保存；确认拉取到服务器已有数据（或成功创建集合）。
3. 写入/修改一条记录，确认本地立即生效、服务端管理台出现对应记录或版本更新。
4. 断开服务（或 DevTools 设为 Offline）后修改记录：本地仍可读写；恢复连接后执行同步，outbox 自动补齐。
5. 等待一个同步周期（不点任何按钮），确认定时同步确实触发（例如在 Service Worker 日志或状态摘要里看到次数/时间更新）。
6. 用另一个浏览器配置 / 管理台修改同一记录，确认扩展收到变更；`doc` 冲突能生成并展示冲突副本。
7. 在管理台吊销/轮换 Token，确认扩展收到 `auth_error` 并给出重新配置提示。
8. 检查 `chrome://extensions` → Service Worker 控制台无异常；`chrome.storage.local` 中无明文密码或无关数据。

## 7. 同步状态信息展示参考

扩展的 Popup / Options 页面建议提供一块「同步状态记录」区域，让用户不打开 DevTools 也能判断：当前连接的是哪个 DataRoost、哪些集合在同步、定时任务是否工作、数据是否已推送、是否存在失败或冲突、本地数据规模，以及状态是否新鲜。

下面的格式是**统一推荐格式，不是协议接口或固定文案**；字段名称、换行、折叠方式和视觉样式可按扩展 UI 调整，但同一项目内应保持字段语义一致，不要把不可用的值写死成 `0`（未知/未触发时显示 `—` 或「尚未同步」更准确）。

```text
同步状态：已同步 · 初始化：已完成
服务地址：http://127.0.0.1:8654（站点权限：已授权）
集合：ext.sidepad.data（doc） · ext-work-todo.settings（kv）
最近同步：2026-12-27 19:47:45（定时触发）
定时同步：已设置 · 每 15 分钟 · 已触发 70 次 · 上次触发 2026-12-27 19:47:45
本地队列：待同步 0 条 · 失败 0 条 · 冲突 0 个
最近同步结果：拉取 0 · 推送 0 · 冲突 0 · 重同步 否
SDK 本地记录 / 墓碑：13 / 1
更新时间：2026-12-27 19:47:45
```

### 7.1 字段概念、意义与数据来源

| 字段 | 含义与展示目的 | 推荐数据来源 | 展示注意 |
| --- | --- | --- | --- |
| 同步状态 | 当前同步生命周期，回答「现在是否正常、是否需要用户操作」。推荐状态：`已同步` / `同步中` / `待初始化` / `未配置` / `同步异常`（可另加 `离线`）。 | 配置完整性、同步状态机、最近 `synced` / `error` / `conflict` 事件；`strategy_required` 对应待初始化。 | 状态应反映真实生命周期，不要只根据 HTTP 请求是否发出判断；异常时配合「最近错误」给出可操作提示。 |
| 初始化 | 集合是否已完成首次接入（首次建立游标与本地状态），推荐：`已完成` / `待初始化` / `未完成`。 | SDK `collection.stats().initialized` 或初始化流程结果。 | 与「同步状态」区分：首次接入需选择 `merge` / `server-wins` 时明确显示待初始化；初始化未完成时 `sync()` 会抛 `not_initialized`。 |
| 服务地址 | 当前连接的 DataRoost 地址（`baseUrl`）及连通/授权前提；扩展展示站点权限状态（`已授权` / `未授权` / `未申请`），帮助区分网络/权限/Token 问题。 | 扩展配置中的 `baseUrl`；扩展用 `chrome.permissions.contains` 查询当前 origin。 | 不要显示 Token 或 Authorization 头；非默认地址需提示用户授权或检查站点权限。 |
| 集合 | 当前配置实际使用的集合名与模式（`doc` / `kv`），多个集合用 ` · ` 分隔。 | 扩展配置/`createClient({ collections })` 声明；如需展示服务端集合列表，可调用 `GET /api/v1/collections`（需 Token）。 | 集合名与模式必须和实际配置、服务端一致；出现 `collection_mode_mismatch` 时优先核对这一行。 |
| 最近同步 | 最近一次**成功完成**同步的本地时间及触发方式（`启动` / `定时触发` / `手动同步` / `安装` / `配置保存` 等）；尚未同步时显示 `尚未同步`。 | SDK `synced` 事件时间 / 最近同步完成记录；触发方式由后台任务入口传入。 | 统一本地时间格式 `YYYY-MM-DD HH:mm:ss`；不要把「最近同步」和「上次定时触发」混为同一概念，手动同步不会更新定时触发时间。 |
| 定时同步 | 仅使用 `chrome.alarms` 的扩展展示：闹钟是否已创建、周期、累计触发次数、上次定时触发时间；推荐 `已设置 · 每 N 分钟 · 已触发 N 次 · 上次触发 ...`，未启用时显示 `未设置`。 | 后台 `chrome.alarms.get/create` 状态及本地维护的定时统计（保存在 `chrome.storage.local` 独立状态 key）。 | 用于验证 Service Worker 被唤醒且周期任务实际生效；定时次数/上次触发时间属于本地运行状态，不要为了展示它写入同步集合中的心跳/探针数据。不使用周期同步的扩展可显示「未设置」或省略该行。 |
| 本地队列 | 回答「本地还有没有没同步完的内容、是否需要用户处理」：`待同步` = outbox 中尚未被服务端确认的修改数（含离线修改）；`失败` = outbox 中标记为 failed、不会被自动重试的修改数（如 `invalid_payload` / `payload_too_large`）；`冲突` = 最近一轮同步/冲突事件产生的冲突数量，提示用户检查冲突副本。 | SDK `stats()` 的 `pendingCount` / `failedCount`；冲突数来自 `synced` 事件的 `conflicts` 或 `conflict` 事件统计。 | 多集合可汇总或按集合分行；待同步大于 0 时可补充待同步记录 ID/摘要；`失败` 不能静默忽略，应引导用户编辑记录或调用 `retryFailed()`；若界面空间有限，冲突数也可只在「最近同步结果」中出现，但两处口径必须一致。 |
| 最近同步结果 | 最近一轮同步的增量结果：`拉取` = 从服务端拉取并应用的变更数，`推送` = 成功推送的本地 mutation 数，`冲突` = 本轮冲突数，`重同步` = 是否因游标失效（墓碑水位线/备份恢复等）触发全量重同步（`是` / `否`）。 | SDK `sync()` 返回值 / `synced` 事件 / `SyncSummary`（`pulled`、`pushed`、`conflicts`、`resynced`）。 | 这些数字是「最近一轮」结果，不是历史累计；`重同步：是` 不一定代表错误，但说明本轮执行了全量快照同步；多集合可汇总或按集合展示。 |
| SDK 本地记录 / 墓碑 | 本地 SDK 状态中存活记录数（`recordCount`）/ 墓碑记录数（`tombstoneCount`），用于观察本地数据规模、删除同步与本地缓存状态。 | 各集合 `stats()` 汇总（建议多集合汇总并说明，或按集合分行）。 | 包含尚未同步到服务端的本地修改，因此不一定等于服务端当前数量；首次同步前或离线时差异更大，不要当作服务端统计。 |
| 更新时间 | 这条状态信息最近一次刷新/重新渲染或同步完成的本地时间。 | 状态摘要写入时间或 UI 最近刷新时间。 | 用来判断界面是否过期：`最近同步` 是同步完成时间，`更新时间` 是状态展示时间，两者可能不同。 |
| 最近错误（可选） | 最近一次需要用户关注的错误码 + 简要说明（如 `auth_error`、`forbidden`、`network_error`、`strategy_required`、`invalid_payload`）。 | SDK `error` 事件 / `DataroostError.code`、`message`。 | 正常时可省略；必须去除 Token、密码、Cookie、Authorization 等敏感信息；不要让完整异常对象直接暴露在 UI 或日志中。 |

### 7.2 展示原则与实现建议

- **真实数据**：状态字段必须从真实配置、SDK `stats()`、同步事件和后台本地状态中计算，禁止在 UI 写死示例值；未配置或尚未同步时使用明确的空态文案（如 `尚未同步`、`—`），不要伪造 `0` 造成「已同步」的误解。
- **区分时间概念**：`最近同步`（同步完成时间）、`上次定时触发`（alarm 触发时间）、`更新时间`（状态刷新时间）含义不同，建议分别展示；统一使用本地时间 `YYYY-MM-DD HH:mm:ss`。
- **区分队列与结果**：`本地队列` 看「还有没有没同步完或失败的本地修改」，`最近同步结果` 看「上一轮拉取/推送/冲突/重同步的增量」；`失败` 与 `冲突` 含义不同，不要合并成一个模糊的「问题数」。
- **多集合一致**：同步多个集合时，可先展示汇总数，并在展开区域按集合列出 `recordCount` / `tombstoneCount` / `pendingCount` / `failedCount`；汇总与明细口径保持一致。
- **异常可操作**：同步异常时突出错误码与下一步操作（重新配置 Token、修复 `invalid_payload`、重新授权站点权限、选择首次接入策略等），而不是只显示「同步失败」。
- **本地状态不入库**：定时次数、上次定时触发、状态刷新时间等属于 UI/本地运行状态，保存在扩展 `chrome.storage.local` 的独立状态 key 或内存即可；不要为了展示状态向 DataRoost 业务集合写入心跳、探针或时间戳记录。
- **敏感信息**：状态信息中不得出现 Token、密码、Cookie、Authorization 头或完整请求/响应体；展示服务地址时只需展示配置中的基础 URL。
- 该格式仅作为 UI 与运维排查参考，不是协议字段或服务端 API；实现时仍以 `docs/integration-extension.md` 其余章节及 `docs/protocol.md` 为准。

## 8. 安全与发布建议

- 遵循最小权限：`host_permissions` 仅包含 DataRoost 地址，不申请无关站点；不需要定时同步时可以不申请 `alarms`。
- Token 只保存在 `chrome.storage.local`，不要提交到代码仓库、不要打印到日志、不要上传到第三方。
- 浏览器扩展不能调用管理 API；需要新集合或调整权限时，由管理员在管理台操作。
- SDK 必须随扩展本地打包，不从远程 URL 加载脚本；升级 SDK 后重新加载扩展并做一次同步验证。
- 首次接入不要让用户误点「以服务器为准」；在 UI 中明确说明它会丢弃本地数据。
