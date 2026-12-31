# @dataroost/sync-sdk

DataRoost 的无框架 TypeScript 同步 SDK：为单 HTML 应用与浏览器扩展提供本地持久化、outbox、游标、首次接入合并、冲突副本与幂等重试。不依赖 Vue / Pinia / Element Plus 或任何运行时第三方库。

按场景接入请参考：

- [浏览器扩展对接指南](../../docs/integration-extension.md)
- [单 HTML 应用对接指南](../../docs/integration-html.md)

构建产物（由后端在 `/sdk/` 提供，主端口与托管应用独立来源均可用）：

- `/sdk/dataroost-sync.iife.js` → 全局变量 `window.Dataroost`
- `/sdk/dataroost-sync.esm.js` → ESM 命名导出

## 快速开始

```js
// IIFE: <script src="/sdk/dataroost-sync.iife.js"></script>
// ESM:  import { createClient, adapters } from '/sdk/dataroost-sync.esm.js'

const client = await Dataroost.createClient({
  baseUrl: '', // 同源默认；跨域时填写服务地址
  token: 'dr_xxx',
  storage: Dataroost.adapters.indexedDB({ name: 'todo-app' }),
  collections: { 'todo.tasks': 'doc' },
  // 可选：requestTimeoutMs=15000, maxRetries=2, retryBaseDelayMs=300, fetch
})

const tasks = client.collection('todo.tasks')
tasks.subscribe((event) => {
  if (event.type === 'conflict') console.warn('已生成冲突副本', event.conflictId)
})

await tasks.initialize({ strategy: 'merge' }) // 首次接入；两侧都有数据时必须显式选择 merge / server-wins
await tasks.put('task-001', { title: '写方案', done: false })
await tasks.sync()
```

## 客户端选项

| 选项 | 说明 |
| --- | --- |
| `baseUrl` | 服务地址；空字符串表示同源（默认） |
| `token` | `dr_` 开头的客户端 Token |
| `storage` | 存储适配器：`adapters.indexedDB` / `adapters.localStorage` / `adapters.chromeStorage` / `adapters.memory`（同时导出 `*Adapter` 全名） |
| `collections` | `{ 集合名: 'kv' \| 'doc' }` |
| `fetch` | 可选自定义 `fetch`（测试/特殊环境） |
| `requestTimeoutMs` | 单请求超时（默认 15000ms） |
| `maxRetries` | 网络错误/超时/429/5xx 重试次数（默认 2，指数退避） |
| `retryBaseDelayMs` | 退避基础间隔（默认 300ms） |

`createClient` 会请求 `/api/v1/meta` 检查协议版本与 Token；协议不兼容抛出 `protocol_mismatch`，Token 无效抛出 `auth_error`。

## 集合接口（`client.collection(name)`）

- `initialize({ strategy? })`：首次接入。`strategy` 为 `'merge'` 或 `'server-wins'`；本地与服务器都已有存活数据且未指定策略时抛出 `strategy_required`（不做修改）。已初始化时执行一轮普通同步并返回 `alreadyInitialized: true`。
- `sync()`：一轮完整同步（拉取 → 推送 → 再拉取），返回 `{ pulled, pushed, conflicts, resynced }`。集合未初始化时抛出 `not_initialized`。
- `put(id, payload)` / `delete(id)`：本地写入（先落盘值 + outbox + base_rev），返回 `mutation_id`；在途期间的新编辑进入下一条待推送项，未发送的同记录编辑自动合并。
- `get(id)`：返回本地存活记录载荷（已删除/不存在返回 `undefined`）。
- `getRecord(id)`：返回完整本地记录（载荷、deleted、rev、seq、pending、failed 等）。
- `list()` / `listRecords()`：存活记录列表 / 全部本地记录（含墓碑）。
- `stats()`：`{ initialized, cursorSince, recordCount, tombstoneCount, pendingCount, failedCount, lastSyncedAt }`。
- `retryFailed()`：清除失败标记，使失败 mutation 在下一次同步重试（通常编辑记录即可替换失败项）。
- `subscribe(listener)`：返回取消订阅函数。

`client.sync()` 同步所有已初始化集合；`client.meta()` 获取最新服务器元数据；`client.subscribe(listener)` 订阅全部事件。

## 事件

| type | 载荷 |
| --- | --- |
| `synced` | `{ collection, pulled, pushed, conflicts, resynced, at }` |
| `conflict` | `{ collection, id, status: 'conflict' \| 'deleted_conflict', serverRecord, localPayload?, conflictId?, at }` |
| `error` | `{ collection?, error: DataroostError, at }`（校验失败单条错误、网络/HTTP 错误） |
| `local-change` | `{ collection, id?, at }`（本地 put/delete 后触发） |

## 错误类型

- `DataroostError`：`code`、`message`、`details`（如 `protocol_mismatch`、`auth_error`、`forbidden`、`not_initialized`、`strategy_required`、`invalid_id`、`invalid_payload`、`storage_error`、`collection_mode_mismatch` 等）。
- `DataroostHttpError extends DataroostError`：`status`、`retryAfter`、`retryable`。
- `DataroostNetworkError extends DataroostError`：`code` 为 `network_error` 或 `timeout`。

## KV 门面：`createSyncedStorage`

```js
const store = await Dataroost.createSyncedStorage({
  collection: 'ext.page-scroll.settings',
  storage: Dataroost.adapters.chromeStorage({ name: 'page-scroll' }),
  initial: { theme: 'auto' }, // 仅本地集合为空且未初始化时写入
  baseUrl: 'http://127.0.0.1:8654',
  token: 'dr_xxx',
})

await store.initialize({ strategy: 'merge' })
await store.setItem('theme', 'dark')
await store.sync()
await store.getItem('theme') // 'dark'
```

提供 `getItem / setItem / removeItem / keys / entries / clear / sync / initialize / subscribe / stats`，并暴露 `store.client` 与 `store.handle`。

键编码规则：有效记录 ID 且不以 `k_` / `h_` 开头 → 直接作为记录 ID；否则载荷包装为 `{ "$dr_key": key, "value": value }`，记录 ID 使用 `k_ + base64url(UTF-8 key)`（≤200 字节时）或超长键的 `h_ + base64url(sha256(UTF-8 key))`。

## 存储适配器与原子性

| 适配器 | 存储位置 | 原子性 |
| --- | --- | --- |
| `adapters.indexedDB({ name, indexedDB? })` | 数据库 `dataroost:<name>`，对象仓库 `records` / `outbox` / `cursors` / `meta` | 每次读写单个 IndexedDB 事务 |
| `adapters.localStorage({ name, storage?, prefix? })` | 单 key `<prefix><name>:state`（默认 `dataroost:<name>:state`） | 单次 `setItem` 序列化整个状态 |
| `adapters.chromeStorage({ name, area?, chrome?, prefix? })` | `chrome.storage.local` 单保留 key（默认 `dataroost:<name>:state`），与扩展业务 key 隔离 | 单次 `set` 调用；兼容 callback 与 Promise API |
| `adapters.memory({ name, initial? })` | 仅内存 | 测试/演示 |

自定义适配器实现：`{ name: string; read(): Promise<ClientState | null>; write(state: ClientState): Promise<void> }`，`write` 必须原子替换整个状态。

## 浏览器扩展触发封装：`createExtensionSync`

```js
const controller = createExtensionSync({
  client,
  chrome, // 默认 globalThis.chrome
  alarmName: 'dataroost-sync',
  periodInMinutes: 5,
  debounceMs: 1500,
  // watchKeys: ['business.key'], // 默认监听 dataroost: 命名空间之外的 key
  onEvent: (event) => {},
  onError: (error) => {},
  // initialSync: false, // 需要自己控制首次同步时可关闭
})
controller.start()
await controller.syncNow()
controller.scheduleSync()
controller.stop()
```

触发时机：安装/启动、`chrome.storage.onChanged`（忽略 `dataroost:` 保留前缀，防抖）、`chrome.alarms` 周期、手动 `syncNow()`。并发 `syncNow()` 共享同一个 Promise；状态全部持久化，Service Worker 被回收后可继续。

## 开发与测试

```bash
pnpm install --frozen-lockfile
pnpm run typecheck
pnpm test          # Vitest：适配器、状态/SHA-256、扩展封装、真实后端集成测试
pnpm run build     # 输出到 ../../server/dataroost/web/sdk/
```

集成测试会启动真实的 `python3.12 -B -m dataroost serve`（优先使用仓库 `.venv/bin/python`，可用 `PYTHON_BIN` 覆盖），需要环境中已安装 `starlette==1.10.0` 与 `uvicorn==0.58.0`。

协议与冲突矩阵详见仓库根目录 `docs/protocol.md`。
