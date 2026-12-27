# 单 HTML 应用对接指南

本文面向希望把自己的单个 HTML 页面（纯前端：HTML + CSS + JS，无自有后端）接入 DataRoost 的开发者。接入后，页面可获得：

- 本地优先持久化（IndexedDB，离线可读写）；
- 与 DataRoost 集合的双向同步（离线队列、失败重试、游标增量拉取）；
- 首次接入策略、冲突副本与版本历史；
- 管理台的数据查看、编辑、恢复与 Token 管理能力。

- 完整参考实现：`frontend/examples/single-html/index.html`（Roost Todo，doc 模式 `demo.todo`）
- 同步 SDK 说明：`frontend/sync-sdk/README.md`
- 底层协议与错误码：`docs/protocol.md`（发布包内为 `PROTOCOL.md`）

## 1. 两种部署方式

### 方式 A：由 DataRoost 托管（推荐，同源免 CORS）

把页面放到数据目录的 `apps/<name>/index.html`（默认数据目录 `~/.local/share/dataroost`，请以管理台「设置」中显示的路径为准）：

```bash
mkdir -p ~/.local/share/dataroost/apps/myapp
cp myapp.html ~/.local/share/dataroost/apps/myapp/index.html
cp myapp.app.json ~/.local/share/dataroost/apps/myapp/app.json  # 可选：展示元数据
# 浏览器打开 http://127.0.0.1:8654/apps/myapp/
```

- 直接通过 `/sdk/dataroost-sync.iife.js` 或 `/sdk/dataroost-sync.esm.js` 加载同源 SDK；
- `createClient({ baseUrl: '' })` 即当前服务，无需配置 CORS；
- 页面无需任何外部 CDN/远程资源，离线缓存也更容易；
- **自动进入管理台导航**：放到 `apps/<name>/index.html` 后，管理台「托管应用」页与「概览」页会自动列出入口，无需注册；默认标题取自页面 `<title>`，描述取自 `<meta name="description" content="...">`（缺失时标题回退为目录名、描述显示为暂无）；可再用 `app.json` 扩展分类、标签等展示元数据（见下）；
- **安全边界**：`/apps/` 与管理台 `/admin/` 同源，只应上传或放置你完全信任的自有页面，不要托管第三方不可信 HTML。
- **管理台上传创建**：也可在管理台「托管应用」页点击「创建应用」，填写应用目录名（`^[a-z0-9][a-z0-9._-]{0,63}$`）并上传单个 `.html`/`.htm` 页面（保存为 `index.html`）或 `.zip` 应用包。ZIP 合规要求：根目录或唯一顶层目录下必须包含 UTF-8 `index.html`；只允许静态资源扩展名 `.html/.htm/.css/.js/.mjs/.json/.webmanifest/.txt/.xml/.map/.svg/.png/.jpg/.jpeg/.gif/.webp/.avif/.ico/.bmp/.woff/.woff2/.ttf/.otf`；禁止绝对路径、`..`、反斜杠、隐藏项、符号链接、加密条目与可执行/服务端脚本（自动忽略 `__MACOSX`、`.DS_Store`、`Thumbs.db`）；最多 1000 个文件、单文件 ≤ 64 MiB、解压后总计 ≤ 128 MiB；请求体受 `limits.max_app_upload_bytes` 限制（默认 50 MiB）；若 ZIP 内含 `app.json` 必须符合下述元数据格式。

### 1.1 可选：应用元数据 `app.json`

在应用目录放置 `apps/<name>/app.json`，即可自定义管理台与概览页的展示效果。也可以在管理台「托管应用」页面点击应用卡片上的「编辑元数据」，在弹窗表单中修改字段（右侧实时预览 JSON，并校验标签数量/长度与强调色格式；强调色使用颜色选择器，可从 20 个预设颜色（2 行 × 10 列）选择、自定义取色或点击「恢复自动」留空），点击「保存元数据」后立即写入 `apps/<name>/app.json` 并刷新页面生效。

```json
{
  "title": "Roost Todo",
  "description": "DataRoost 单 HTML 待办示例：离线可用、双向同步与冲突副本演示",
  "category": "示例",
  "tags": ["待办", "单 HTML", "离线同步"],
  "icon": "✅",
  "accent": "#2f5bea",
  "badge": "示例",
  "featured": true,
  "order": 10
}
```

| 字段 | 类型 / 限制 | 说明 |
| --- | --- | --- |
| `title` | string，≤ 120 字符 | 卡片标题；覆盖 HTML `<title>` |
| `description` | string，≤ 400 字符 | 卡片描述；覆盖 `<meta name="description">` |
| `category` | string，≤ 32 字符 | 应用分类；用于管理台分类筛选与概览分类统计，留空归为「未分类」 |
| `tags` | string[]，最多 12 个、每个 ≤ 24 字符 | 标签（自动去重、去空白），用于标签筛选与搜索 |
| `icon` | string，≤ 16 字符 | 图标文字，推荐单个 emoji 或 1–2 个字符；留空取标题首字母 |
| `accent` | `#RRGGBB` | 卡片/图标强调色；留空时按应用名生成稳定配色 |
| `badge` | string，≤ 16 字符 | 卡片徽标文字（如 `NEW`、`示例`） |
| `featured` | boolean | 精选应用：列表优先排列，卡片与概览显示 ★ |
| `order` | number，范围 ±100000 | 排序权重，越小越靠前，默认 `1000` |

规则与回退：

- 排序规则：`featured` 为 `true` 的在前，其次按 `order` 升序，最后按目录名升序；
- `title` / `description` 优先级：`app.json` → HTML 元数据 → 目录名 / 空；其余字段缺省为 `category=""`、`tags=[]`、`icon=""`、`accent=""`、`badge=""`、`featured=false`、`order=1000`；
- **未知字段会被忽略**，便于后续扩展元数据模型而保持向后兼容；
- `app.json` 会被 `/apps/<name>/app.json` 静态可访问，**不要写入敏感信息**；
- 管理台「托管应用」页支持「创建应用」上传 HTML/ZIP，每个应用卡片提供「编辑元数据」按钮：弹窗会预填当前元数据，实时预览并保存，后端原子写入 `apps/<name>/app.json`（保留已有未知字段）；
- 若 `app.json` 不是合法 JSON、不是对象或个别字段类型/长度/格式错误：管理台会显示「app.json 元数据有误」提示（悬停可看具体原因），合法字段仍生效，其余回退到 HTML 元数据；单个文件上限 64 KiB、UTF-8、拒绝重复键；
- 支持同目录中文/emoji 等 UTF-8 内容；`app.json` 或 `index.html` 修改时间变化都会刷新卡片的更新时间。

### 方式 B：部署在自己的 HTTP 来源

页面由其它本地静态服务器或端口提供（例如 `http://127.0.0.1:3000`），需要显式配置 CORS 后调用 DataRoost 的同步 API：

```toml
# ~/.config/dataroost/config.toml（修改后需重启 DataRoost）
[server]
allowed_hosts = ["127.0.0.1", "localhost"]
cors_allowed_origins = ["http://127.0.0.1:3000"]
```

- CORS 只作用于 `/api/v1/*` 同步 API；管理 API `/api/admin/*` 永不跨域；
- 来源必须是确切的 `http(s)://host[:port]`，禁止通配符 `"*"`；
- `createClient({ baseUrl: 'http://127.0.0.1:8654' })`；
- 页面的脚本可引用 `http://127.0.0.1:8654/sdk/dataroost-sync.iife.js`（`/sdk/*` 允许跨域），也可以把 SDK 文件复制到自己的静态服务器本地引入；
- 如果通过局域网 IP 或其它域名访问 DataRoost，还需要把实际 Host 加入 `server.allowed_hosts` 并调整 `server.host`（参见 `docs/runbook.md`）。

> 直接双击用 `file://` 打开的 HTML 不具备可配置的 HTTP 来源（浏览器发送 `Origin: null`，且不同浏览器对本地文件请求限制不同），**无法可靠调用同步 API**。请改用方式 A 托管，或在本地起一个 HTTP 服务并用方式 B 配置 CORS。

## 2. 服务端准备

1. 启动 DataRoost 服务（默认 `http://127.0.0.1:8654`），确认 `/api/v1/health` 正常。
2. 登录管理台 `http://127.0.0.1:8654/admin/`。
3. 在「集合管理」创建集合（建议先建好，便于 Token 白名单选择；SDK 首次 `initialize()` 也会幂等创建）：
   - 键值类数据（配置、开关、简单字符串）用 `kv`，例如 `app.myapp.settings`；
   - 结构化 JSON（待办、笔记、列表等）用 `doc`，例如 `app.myapp.notes`；
   - 名称规则 `^[a-z0-9][a-z0-9._-]{0,63}$`，模式创建后不可修改。
4. 在「客户端」→「新建客户端」：
   - 类型选择「单 HTML 应用」；
   - 集合权限建议「仅允许指定集合」，只勾选本应用需要的集合；
   - 创建后**一次性显示明文 Token**（`dr_...`），请复制并交给应用保存；之后无法再次查看；
   - 创建时可在同一弹窗设置有效期（永不过期 / 1·7·30·90 天 / 自定义）；后续可在「客户端」列表修改有效期，或对已吊销客户端执行删除。
5. 命令行方式（适合脚本/本地调试，`--collection` 可重复，`--expires-in-days N` 可选设置有效期）：

   ```bash
   python3.12 -B -m dataroost create-token \
     --name "我的单页应用" --kind app --collection app.myapp.notes
   ```

## 3. 引入 SDK 与初始化客户端

同源方式（`/apps/` 托管）：

```html
<!-- IIFE：全局变量 window.Dataroost -->
<script src="/sdk/dataroost-sync.iife.js"></script>

<!-- 或 ESM（放在 <script type="module"> 中） -->
<script type="module">
  import { createClient, adapters } from '/sdk/dataroost-sync.esm.js'
</script>
```

创建客户端时声明要使用的集合与模式（`kv` / `doc` 必须与服务端集合一致）：

```js
const client = await window.Dataroost.createClient({
  baseUrl: '', // /apps/ 同源；方式 B 填 'http://127.0.0.1:8654'
  token: storedToken,
  storage: window.Dataroost.adapters.indexedDB({ name: 'myapp' }),
  collections: { 'app.myapp.notes': 'doc' },
  requestTimeoutMs: 12000,
  maxRetries: 1,
  retryBaseDelayMs: 400,
})
```

说明：

- 存储适配器推荐 `adapters.indexedDB({ name: 'myapp' })`（每个客户端一个数据库 `dataroost:myapp`，单读写事务覆盖 `records / outbox / cursors / meta`，原子替换）；极简页面可用 `localStorage` 适配器；
- Token 建议由用户输入并保存在 `localStorage` 的独立 key 中，提供「更换 Token / 断开连接」入口；**不要**硬编码在 HTML 源码或 URL 查询参数里；
- `client.subscribe(listener)` 监听同步事件（`synced` / `conflict` / `error` / `local-change`）。

## 4. 选择数据模型并使用

### 4.1 KV 门面（字符串键值，适合配置/状态）

```js
const store = await window.Dataroost.createSyncedStorage({
  collection: 'app.myapp.settings', // 服务端集合模式必须是 kv
  storage: window.Dataroost.adapters.indexedDB({ name: 'myapp-settings' }),
  baseUrl: '',
  token: storedToken,
  initial: { theme: 'auto' }, // 仅本地为空且未初始化时写入
})

await ensureInitialized(store) // 首次接入策略处理见第 5 节
await store.setItem('theme', 'dark')
await store.setItem('profile', JSON.stringify({ name: 'Roost' }))
await store.sync()
console.log(await store.getItem('theme'), await store.keys(), await store.entries())
```

- 方法：`getItem / setItem / removeItem / keys / entries / clear / sync / initialize / subscribe / stats`；
- 值是字符串；复杂对象用 `JSON.stringify` / `JSON.parse`；
- key 会自动编码（`k_` / `h_` 规则详见 `docs/protocol.md`），可使用任意非空字符串。

### 4.2 doc 集合（结构化 JSON 文档）

`ensureInitialized(coll)` 指第 5 节的首次接入处理函数，`createSyncedStorage` 返回的 `store` 同样适用。

```js
const notes = client.collection('app.myapp.notes')
notes.subscribe((event) => {
  if (event.type === 'conflict') {
    console.warn('冲突副本', event.id, event.conflictId)
  } else if (event.type === 'error') {
    console.warn('同步错误', event.error.code, event.error.message)
  } else if (event.type === 'synced') {
    renderFromLocal()
  }
})

await ensureInitialized(notes) // 首次接入策略处理见第 5 节

// 本地写入（立即返回，不等待网络；随后同步推送）
await notes.put('note-001', { title: '标题', body: '内容', updatedAt: Date.now() })
await notes.delete('note-001')

const record = await notes.get('note-001') // 不存在或已删除返回 undefined
const list = await notes.list() // 本地存活的记录数组
const stats = await notes.stats() // { initialized, pendingCount, failedCount, ... }
await notes.sync() // 拉取 → 推送 → 再拉取
```

记录约束（服务端统一校验）：

- 记录 ID：UTF-8 1–200 字节，不含 `/` 和 Unicode 控制字符；
- payload：任意合法 JSON（拒绝 `NaN` / `Infinity` / 重复对象键 / 非法代理项），嵌套深度默认 ≤ 64，规范化后大小默认 ≤ 512 KiB；
- 单请求体默认 ≤ 4 MiB；`kv` 与 `doc` 集合模式不可混用。

本地优先建议：

- 页面渲染始终读取本地数据（`get / list / getRecord`），不要等网络请求返回才渲染；
- 本地写入后做短防抖再调用 `sync()`；
- 监听 `window.addEventListener('online', ...)`、`visibilitychange` 恢复可见时以及用户点击「立即同步」时触发同步；
- 页面关闭后不会后台运行；下次打开页面时 SDK 会基于 IndexedDB 中的 outbox 继续推送与增量拉取。如果需要在页面关闭后仍定时同步，应改用浏览器扩展（参见 `docs/integration-extension.md`）。

## 5. 首次接入策略

首次调用 `initialize()` 时：

- 仅一侧有数据：自动按 `merge` 处理；
- 本地与服务器**都已有存活数据**且未传 `strategy`：抛出 `strategy_required`，不做修改；
- 必须让用户显式选择后再调用 `initialize({ strategy })`：
  - `merge`（推荐）：保留两侧数据；同一 `doc` 记录两侧修改不同时，本地载荷会保存为冲突副本（`~conflict~` 记录）并上传，不静默覆盖；
  - `server-wins`：丢弃本地该集合的数据与待推送修改，采用服务器数据；**必须二次确认**。

```js
async function ensureInitialized(collection) {
  const current = await collection.stats()
  if (current.initialized) return null
  try {
    return await collection.initialize()
  } catch (error) {
    if (error?.code !== 'strategy_required') throw error
    // 弹出页面内选择框：合并（推荐）/ 以服务器为准（需 confirm 二次确认）
    const strategy = await askUserStrategy()
    return await collection.initialize({ strategy })
  }
}
```

已有客户端扩展或其它页面在同步时，打开新浏览器/新设备会走同一流程。`initialize()` 是幂等的：已初始化时只做一轮普通同步并返回 `alreadyInitialized: true`。

## 6. 同步事件、冲突与错误

| 事件 | 载荷与用途 |
| --- | --- |
| `synced` | `{ collection, pulled, pushed, conflicts, resynced, at }`；刷新状态栏和本地视图 |
| `conflict` | `{ collection, id, status, serverRecord, localPayload, conflictId, at }`；提示用户检查冲突副本 |
| `error` | `{ collection?, error, at }`；`error.code` 用于区分鉴权、网络、校验失败 |
| `local-change` | 本地 `put` / `delete` 后触发；可用于刷新 UI |

- 单条不可重试错误（如 `invalid_payload`、`payload_too_large`）会将对应 mutation 标记为 failed；用户编辑该记录或调用 `retryFailed()` 后重新尝试。
- 墓碑清理或服务端恢复备份导致游标失效时，SDK 自动全量重同步（`resynced=true`），保留本地 pending 修改并产生冲突副本；无需页面介入。
- 常见错误码：

| 错误 / 现象 | 原因与处理 |
| --- | --- |
| `auth_error`（401） | Token 无效/已吊销/已过期/已轮换；清除保存的 Token 并显示重新输入界面 |
| `forbidden`（403） | 集合不在 Token 白名单；在管理台调整或重新签发 Token |
| `collection_mode_mismatch`（409） | 声明模式与服务端集合模式不一致；模式不可修改，请换集合名或统一声明 |
| `strategy_required` | 首次接入两侧都有数据；按第 5 节让用户选择 |
| `network_error` / CORS 错误 | 服务未启动、`baseUrl` 错误，或外部来源未加入 `cors_allowed_origins`；检查浏览器控制台的 CORS 报错，修改配置后重启服务 |
| `protocol_mismatch` | SDK 与服务端协议版本不兼容；更新 SDK 文件 |
| `storage_error` | IndexedDB 不可用/被禁用（隐私模式、存储配额等）；可降级 `localStorage` 或提示用户 |

## 7. 验证清单

1. 把页面放到 `apps/<name>/index.html`，访问 `http://127.0.0.1:8654/apps/<name>/`（或按方式 B 配置 CORS 后访问）。
2. 创建集合并粘贴 Token：首次接入应成功拉取服务器已有数据；若两侧都有数据，应弹出策略选择且不静默覆盖。
3. 添加/修改一条数据：刷新页面后数据仍在；管理台对应集合出现记录或新版本。
4. 断网（DevTools Offline 或停掉服务）后继续编辑：页面正常保存；恢复后点击同步或触发 online 同步，outbox 补齐到服务端。
5. 在管理台修改同一记录（或换一个浏览器配置修改）：重新打开页面/同步后拉到最新内容；`doc` 冲突产生冲突副本并在页面提示。
6. 在管理台吊销 Token：页面收到 `auth_error` 并引导重新填写 Token。
7. 外部来源部署时，确认 `cors_allowed_origins` 为确切来源、无通配符，且重启服务后生效；管理 API 仍不可跨域。

## 8. 安全与能力边界

- `/apps/` 与管理台同源：只放可信自有代码；不要把用户输入直接拼进 `innerHTML`，避免 XSS 读取 Token 或同源接口。
- 每个应用使用独立 Token 并限制集合白名单；Token 不要写入仓库、日志或 URL；泄露后在管理台轮换/吊销。
- DataRoost 为单 HTML 提供的是**通用 JSON 数据存储与同步后台**，不执行自定义服务端代码、不提供任意 REST 路由、复杂查询/联表、大文件/对象存储、多用户权限体系；业务逻辑仍在页面内。
- 备份文件包含完整数据，请妥善保管；页面本身请保持纯文本静态资源，不依赖外部 CDN/字体/脚本。
