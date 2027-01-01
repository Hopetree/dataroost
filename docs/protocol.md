# DataRoost 同步协议与 API 契约

- 协议版本：`protocol_version = 1`（SDK 版本 `0.6.1`）
- 适用服务版本：`0.6.1`
- 管理台、管理 API 与同步 API 默认地址 `http://127.0.0.1:8654`；托管应用独立来源默认 `http://127.0.0.1:8655`（`server.apps_port`），提供 `/apps/*`、`/sdk/*`、`/api/v1/*` 与公开 `/api/branding`，不挂载 `/api/admin/*` 或 `/admin/*`

## 1. 通用约定

- 请求与响应均为 UTF-8 JSON（静态文件与备份下载除外）；响应头为
  `Content-Type: application/json; charset=utf-8` 与 `Cache-Control: no-store`。
- 所有时间戳为 UTC ISO-8601（毫秒精度、`Z` 结尾），例如 `2026-12-25T08:00:00.000Z`。
- 记录顺序、游标与并发控制只依赖整数 `seq` / `rev`，不依赖客户端时钟。
- 请求体 JSON 采用**严格解析**：
  - 拒绝重复对象键（任意层级）；
  - 拒绝 `NaN`、`Infinity`、`-Infinity`；
  - 拒绝非法 Unicode 代理项；
  - 嵌套深度上限 `limits.json_max_depth`（默认 64，容器从第 1 层开始计数）；
  - 请求体同时检查 `Content-Length` 与**实际读取字节数**，超过 `limits.max_request_bytes`（默认 4 MiB）立即返回 HTTP 413，不把整个超限请求读入内存；托管应用上传/更新 `POST /api/admin/apps` 与 `PUT /api/admin/apps/{name}` 使用独立上限 `limits.max_app_upload_bytes`（默认 50 MiB），集合导入 `POST /api/admin/collections/{name}/import` 使用独立上限 `limits.max_import_bytes`（默认 50 MiB）。JSON 端点要求 `Content-Type: application/json`（否则 415）。
- 除 `/api/v1/health`、`/api/branding` 与 `/api/admin/login` 外均需对应认证。错误统一格式：

```json
{
  "error": {
    "code": "rev_mismatch",
    "message": "记录已被其他客户端修改",
    "details": { "current_rev": 2 },
    "current": null
  }
}
```

`current` 仅出现在管理端 `409 rev_mismatch` 的响应顶层，值为服务器当前记录对象（不存在时为 `null`）。

### 1.1 错误码

| code | HTTP | 说明 |
| --- | --- | --- |
| `invalid_request` | 400 / 415 | 字段缺失、类型错误、查询参数非法、`Content-Type` 非 JSON |
| `invalid_json` | 400 | JSON 语法错误、重复键、NaN/Infinity、深度或 Unicode 非法 |
| `unauthorized` | 401 | 缺少/无效/吊销/过期的 Token，未登录或会话过期，密码错误 |
| `forbidden` | 403 | 集合白名单不允许（不泄露集合是否存在）、CSRF 校验失败 |
| `not_found` | 404 | 集合、记录、版本、托管应用、备份或客户端不存在 |
| `method_not_allowed` | 405 | 路由存在但方法不允许 |
| `collection_mode_mismatch` | 409 | 集合已存在且模式不同（模式创建后不可修改） |
| `collection_exists` | 409 | 管理台创建集合时名称已存在 |
| `app_exists` | 409 | 创建托管应用或重命名目标时应用目录名已存在 |
| `rev_mismatch` | 409 | 管理端乐观锁失败，响应顶层附带 `current` |
| `client_revoked` | 409 | 对已吊销客户端执行轮换或修改有效期 |
| `client_expired` | 409 | 对已过期客户端执行 Token 轮换（需先调整有效期） |
| `client_not_revoked` | 409 | 删除尚未吊销的客户端（需先吊销） |
| `ai_not_configured` | 400 | 尚未配置 AI 模型渠道、模型列表或默认模型 |
| `ai_upstream_error` | 502 | 上游 OpenAI 兼容模型接口连接失败、返回非 2xx、超时或响应格式非法 |
| `ai_tls_config_error` | 500 | `ai.ca_file` 指向的 CA 证书无法加载 |
| `ai_action_not_pending` | 409 | AI 待确认操作已执行/已取消/已失败，不能重复确认或取消 |
| `payload_too_large` | 413 | 请求体或 payload 超过大小上限（批量单条超限时返回该条 `error`，HTTP 仍为 200） |
| `rate_limited` | 429 | 管理员登录失败次数过多，响应头 `Retry-After` |
| `not_initialized` | 503 | 管理员尚未初始化（所有 `/api/admin/*`） |
| `internal_error` | 500 | 未预期服务端错误 |

同步批量中的单条 `error` 带有额外的 `retryable` 布尔值：校验类错误为 `false`（SDK 标记失败并停止自动重试）；数据库 `OperationalError` 等临时错误为 `true`（保留在 outbox 重试）；其他 `sqlite3.Error` 返回 `internal_error` 且 `retryable=false`。

### 1.2 通用校验规则

- **集合名**：`^[a-z0-9][a-z0-9._-]{0,63}$`，固定小写，模式 `kv` 或 `doc` 创建后不可修改。
- **记录 ID**：字符串，UTF-8 编码 1–200 字节，不含 `/`，不含 Unicode 控制字符（C0/C1），区分大小写。
- **`mutation_id`**：8–64 个字符，字符集 `[A-Za-z0-9._:-]`。同一客户端内唯一，重试保持不变；管理台写操作的幂等命名空间为 `admin`。
- **`payload`**：任意合法 JSON 值（对象、数组、字符串、数字、布尔、`null`）。服务端以规范化 JSON 文本持久化：`sort_keys=True`、`ensure_ascii=False`、紧凑分隔符、拒绝 NaN/Infinity。`op=put` 必须携带 `payload` 键（值可以是 `null`）；`op=delete` 不允许出现 `payload` 键。规范化后 UTF-8 字节数上限 `limits.max_payload_bytes`（默认 524288，512 KiB）。服务端不校验业务 schema。
- **`base_rev`**：非负整数。
- **未知字段**：请求体中的未知字段通常被忽略（向前兼容）；管理端集合 PATCH 与托管应用重命名明确拒绝未知字段。
- `payload` 为 JSON `null` 的存活记录与墓碑是不同状态：前者存储文本 `"null"` 且 `deleted=false`，后者存储 SQL `NULL` 且 `deleted=true`，对外均表现为 `payload: null`。

## 2. 数据模型

- **集合（collection）**：命名空间，模式 `kv` 或 `doc`。
- **术语约定**：`rev` 中文统一称**版本号**（记录级版本号，从 1 开始，每次被接受的变更 +1）；`seq` 中文统一称**全局序号**（全局单调递增，用于同步游标、增量拉取与审计时间线）。管理台页面与中文文案显示「版本号」「全局序号」；API/JSON 字段与错误码保持 `rev`/`seq`（如 `base_rev`、`rev_mismatch`、`before_seq`）。版本号（`rev`）不同于集合的 `schema_version`（页面显示为「schema 版本」），也不要与全局序号（`seq`）混用。
- **记录（record）**：`(collection, id)` 唯一；字段 `payload`、`rev`（版本号，从 1 开始，每次被接受的变更 +1）、`seq`（全局序号，最近一次变更的全局递增序号）、`deleted`、`updated_at`、`updated_by`。
- **`seq`（全局序号）**：由 `change_log.seq AUTOINCREMENT` 在写入事务内产生，`meta.last_seq` 即 `head`。冲突/`noop`/校验失败不会消耗 `seq`。
- **版本历史 `record_versions`**：每次被接受的写入将**新状态**插入为该 `rev` 的版本行（`op` 为 `put` / `delete` / `restore`）；旧版本保持不变。
- **墓碑**：删除写入 `deleted=1, payload=NULL` 的新 `rev`/`seq`，不物理抹除。
- **清理水位线 `tombstone_watermark`**：后台清理过期墓碑后更新为被清理墓碑的最大 `seq`（全局、单调递增、只增不减）。清理同时删除其版本行。
- 管理端删除集合会永久移除该集合及其记录、墓碑、版本历史、审计行与关联幂等结果，并清理客户端白名单中的该集合授权；若平台已有历史序号，`head` 与 `tombstone_watermark` 同步前进 1，使旧游标客户端在下次同步时触发 `resync_required` 而不是保留过期本地数据。
- 记录对象（同步拉取、批量结果、管理 API 共用）：

```json
{
  "collection": "todo.tasks",
  "id": "task-001",
  "payload": { "title": "整理同步方案", "done": false },
  "rev": 8,
  "seq": 42,
  "deleted": false,
  "updated_at": "2026-12-25T08:00:00.000Z",
  "updated_by": "cl_ab12cd34"
}
```

墓碑记录 `payload` 为 `null`、`deleted` 为 `true`。`updated_by` 为客户端 ID（`cl_...`）、`admin`、`ai` 或集合导入的 `import`。

## 3. 客户端认证（同步 API）

- 请求头：`Authorization: Bearer dr_<random>`。Token 由管理 API/CLI 创建，至少 256 位随机熵；服务端只保存 SHA-256 十六进制摘要与前 10 位 `token_hint`。
- 吊销、轮换、过期或删除后旧 Token 立即返回 `401 unauthorized`（过期时错误消息为“访问令牌已过期”）。
- 客户端可选集合白名单：`collections = null` 表示全部集合，或集合名数组。**白名单检查先于集合存在性检查**，白名单外的任何集合操作（含 `changes`、`batch` 的单条）一律返回 `403 forbidden`，不泄露集合是否存在。
- `last_seen_at` 在鉴权请求时限频更新（最多每 60 秒一次）。
- SDK 每个请求附带 `X-Dataroost-SDK: 0.6.1`，便于服务端排查。

## 4. 同步 API `/api/v1`

### 4.1 `GET /api/v1/health`

无需鉴权，仅返回 `{"status":"ok","version":"0.6.1"}`。不暴露数据库路径、Token 或内部配置。

### 4.2 `GET /api/v1/meta`

Bearer 鉴权。

```json
{
  "protocol_version": 1,
  "server_version": "0.6.1",
  "head": 42,
  "tombstone_watermark": 0,
  "limits": {
    "max_payload_bytes": 524288,
    "max_request_bytes": 4194304,
    "max_batch_items": 100,
    "pull_page_size": 500,
    "pull_page_size_max": 1000,
    "json_max_depth": 64
  }
}
```

SDK 在 `createClient` 时请求该接口；`protocol_version` 不等于 SDK 支持的版本时抛出 `protocol_mismatch`。

### 4.3 `GET /api/v1/collections`

返回 Token 可访问且已存在的集合：`{"collections":[Collection, ...]}`，按名称排序。

### 4.4 `PUT /api/v1/collections/{name}`

幂等创建集合。请求体 `{"mode":"doc","schema_version":1}`（`schema_version` 可选，默认 1，非负整数）。

- 白名单外 → 403；名称/模式/版本非法 → 400。
- 不存在 → 创建并返回 **201** `{"collection": {...}}`。
- 已存在且模式一致 → **200** `{"collection": {...}}`（不修改已有 `schema_version`）。
- 已存在但模式不同 → **409 `collection_mode_mismatch`**，`details` 包含 `existing_mode`、`requested_mode`。

### 4.5 `GET /api/v1/collections/{name}/changes`

查询参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `since` | 0 | 该集合游标；`0` 表示全量快照 |
| `until` | 当前 `head` | 可选上界；翻页时保持同一个 `until`。若 `until < since` → 400；`until > head` 时取 `min(until, head)` |
| `limit` | `limits.pull_page_size` (500) | 1 .. `limits.pull_page_size_max` (1000)，否则 400 |

校验顺序：先校验 `until >= since`，再做重同步判定。

**重同步判定**：令 `head = meta.last_seq`、`watermark = tombstone_watermark`。

- `since > 0` 且（`since < watermark` 或 `since > head`）→ 返回 `resync_required: true`，`records: []`、`until: head`、`next_since: 0`、`has_more: false`。
- `since = 0` 永远是全量快照，即使 `watermark > 0` 也不触发 `resync_required`。
- 其他情况正常分页：

```sql
SELECT ... FROM records
WHERE collection = ? AND seq > ? AND seq <= ?
ORDER BY seq ASC LIMIT ?   -- 实际查询 limit + 1 判断 has_more
```

响应示例：

```json
{
  "collection": "todo.tasks",
  "mode": "doc",
  "since": 10,
  "until": 25,
  "next_since": 17,
  "head": 25,
  "has_more": true,
  "resync_required": false,
  "tombstone_watermark": 0,
  "records": [ /* 按 seq 升序，包含墓碑 */ ]
}
```

- 多出一行 → `has_more=true`，`next_since` = 本次最后返回记录的 `seq`；否则 `has_more=false`，`next_since = until`（有效值）。
- 返回当前记录状态（每个记录只出现一次，即其最新 `seq` 所在位置），包含 `deleted=true, payload=null` 的墓碑。
- 全量快照 = `since=0` + 固定 `until=head` 的分页。分页期间被修改的记录 `seq` 会超过 `until`，因此会在后续增量中拉取，不会漏；也不会因持续写入导致无界翻页。
- 集合不存在 → 404；白名单外 → 403（先于存在性检查）。

### 4.6 `POST /api/v1/batch`

请求体 `{"mutations":[...]}`，最多 `limits.max_batch_items`（默认 100）条；超出 → HTTP 400 `invalid_request`；`mutations` 非数组 → 400。单条校验失败只影响该条（HTTP 仍为 200）。

Mutation 结构：

```json
{
  "mutation_id": "01JQ8Z6K5Y9C3M2V7T4R1X0B8A",
  "collection": "todo.tasks",
  "id": "task-001",
  "op": "put",
  "base_rev": 7,
  "payload": { "title": "整理同步方案", "done": false }
}
```

- 每条 mutation 在**独立事务**（`BEGIN IMMEDIATE`）中处理：查幂等表 → 校验 → 读当前记录 → 按冲突矩阵判定 → 写入（若接受）→ 保存结果。一条失败/冲突不会回滚其他条。
- 幂等：`(client_id, mutation_id)` 首次处理的结果（包括 `conflict`、`deleted_conflict`、`noop`、校验类 `error`）写入 `mutations` 表；重试直接返回已保存结果并标记 `"replayed": true`，不产生新 `rev/seq`。格式非法的 `mutation_id` 无法作为幂等键，直接返回未存储的 `error` 结果。
- 每条结果结构：

```json
{
  "results": [
    {
      "mutation_id": "01JQ...",
      "status": "applied",
      "replayed": false,
      "collection": "todo.tasks",
      "id": "task-001",
      "rev": 8,
      "seq": 42,
      "record": { /* 应用后的当前记录；无记录时为 null */ }
    },
    {
      "mutation_id": "bad-id",
      "status": "error",
      "replayed": false,
      "collection": "todo.tasks",
      "id": "task-002",
      "error": {
        "code": "invalid_request",
        "message": "op 必须是 put 或 delete",
        "details": { "field": "op" },
        "retryable": false
      }
    }
  ]
}
```

| status | 含义 | 客户端处理 |
| --- | --- | --- |
| `applied` | 按预期应用并产生新 `rev` | 采用 `record`，移出 outbox |
| `superseded` | `kv` 模式下基于旧 `rev` 的写入仍按到达顺序应用（LWW），覆盖较新版本；旧值保留在历史 | 视为成功，采用 `record`，移出 outbox |
| `conflict` | `doc` 模式版本冲突，或 `base_rev > 当前 rev`，或记录不存在且 `base_rev > 0` | 不自动重试；`put` 生成冲突副本，采用 `record`（可为 `null`），发出冲突事件 |
| `deleted_conflict` | 目标已是墓碑且 `base_rev ≠ 墓碑 rev`，不会自动复活 | `put` 生成冲突副本，采用墓碑状态，发出冲突事件 |
| `noop` | 无状态变化的成功请求（删除不存在记录且 `base_rev=0`、重复删除墓碑且 `base_rev=rev`） | 移出 outbox；`record` 为当前记录或 `null` |
| `error` | 该条校验失败或暂时不可处理 | `retryable=false`：标记失败并停止自动重试；`retryable=true`：保留 outbox 并退避重试 |

## 5. 冲突矩阵

令 `current` 为服务端当前记录；不存在视为 `rev=0`。`base_rev` 必须为非负整数（否则该条 `error`）。

### 5.1 `op=put`

| 当前状态 | 条件 | 结果 | 写入 |
| --- | --- | --- | --- |
| 不存在 | `base_rev = 0` | `applied` | 新建 `rev=1` |
| 不存在 | `base_rev > 0` | `conflict` | 否，`record=null` |
| 存活 | `base_rev = rev` | `applied` | `rev+1` |
| 存活 | `base_rev > rev` | `conflict` | 否，返回当前记录 |
| 存活 | `base_rev < rev`，`kv` | `superseded` | 是，`rev+1`（LWW） |
| 存活 | `base_rev < rev`，`doc` | `conflict` | 否，返回当前记录 |
| 墓碑 | `base_rev = rev` | `applied` | 显式恢复：`rev+1, deleted=0` |
| 墓碑 | `base_rev ≠ rev` | `deleted_conflict` | 否，返回墓碑 |

### 5.2 `op=delete`

| 当前状态 | 条件 | 结果 | 写入 |
| --- | --- | --- | --- |
| 不存在 | `base_rev = 0` | `noop` | 否，`record=null` |
| 不存在 | `base_rev > 0` | `conflict` | 否，`record=null` |
| 存活 | `base_rev = rev` | `applied` | 墓碑 `rev+1` |
| 存活 | `base_rev > rev` | `conflict` | 否，返回当前记录 |
| 存活 | `base_rev < rev`，`kv` | `superseded` | 墓碑 `rev+1`（LWW） |
| 存活 | `base_rev < rev`，`doc` | `conflict` | 否，返回当前记录 |
| 墓碑 | `base_rev = rev` | `noop` | 否，返回墓碑 |
| 墓碑 | `base_rev ≠ rev` | `deleted_conflict` | 否，返回墓碑 |

补充：

- 冲突解决不做字段级合并；`doc` 冲突副本由客户端以“新 ID + `base_rev=0` 的 put”上传。
- 管理端写入（编辑/删除/恢复）采用**严格乐观锁**：`base_rev` 必须等于当前记录 `rev`（记录不存在时为 0），否则 409 + `current`，即使集合是 `kv` 也不走 LWW。
- 历史版本恢复 == 以旧版本载荷执行一次正常 put，生成新 `rev`/`seq`，`op=restore`，不改写历史；删除态版本不可恢复（400）。

## 6. 客户端同步流程与不变量

标准一轮同步（互斥执行）：

1. 确保集合存在且模式一致（`PUT /collections/{name}`；409 → 抛出 `collection_mode_mismatch`）。
2. **拉取**：从游标分页拉取到固定 `until`，应用远端记录；遇到本地有未推送修改（outbox 中存在该记录）的记录**不覆盖本地待推送值**，但游标照常推进。遇到 `resync_required` 进入重同步流程。
3. **推送**：按 outbox 顺序分批提交（每批 ≤ 服务端 `max_batch_items`）；逐条处理结果并原子更新本地记录/outbox/游标。`conflict`/`deleted_conflict` 生成冲突副本并加入 outbox（下一轮推送），发出冲突事件。
4. **再拉取**：拉取到最新 `head`，接收其他客户端与本轮新写入（如冲突副本）的结果。
5. 发出 `synced` 事件。

本地状态（每个适配器以单次原子操作持久化）：

```text
records[collection+'\0'+id] = { collection, id, payload, deleted, rev, seq, updated_at, updated_by,
                                pending?, failed?, updated_locally_at? }
outbox[] = { mutation_id, collection, id, op, base_rev, payload?, created_at, local_edit_seq, failed? }
cursors[collection] = { since, initialized }
meta = { editSeq }
```

必须满足的不变量：

- **先落盘再发送**：本地修改在一个适配器写入中同时持久化值、待推送 mutation 与 `base_rev`；游标只在应用成功后与本地数据/outbox 原子保存。
- **同一记录同一时间最多一个在途 mutation**：在途期间的新编辑进入下一条待推送项；在途成功（`applied/superseded/noop`）拿到新 `rev` 后会把该记录剩余待推送项的 `base_rev` 更新为新 `rev` 并保留本地意图。未发送的同记录多次编辑合并为一条（使用新 `mutation_id`）。
- **重试使用同一 `mutation_id`**：传输层超时/网络错误/429/5xx 自动退避重试（默认 2 次，指数退避），崩溃重放由服务端幂等吸收。
- **不把远端数据直接覆盖到有待推送修改的本地记录**。
- **错误处理**：HTTP 层 401 → `auth_error`；403 → `forbidden`；网络错误 → `network_error`（outbox 保留）；批量单条 `retryable=false` 的 `error` 标记该 outbox 项与记录 `failed=true`，之后同步跳过，编辑记录会替换失败项（也可调用 `retryFailed()` 清除标记）；`retryable=true` 时保留 outbox 并停止本轮推送。
- 本地编辑在 `put`/`delete` 前端校验记录 ID（`invalid_id`）与 JSON 载荷（`invalid_payload`：非有限数字、undefined、函数、非普通对象、循环引用等）。

### 6.1 首次接入（`initialize`）

`collection.initialize({ strategy?: 'merge' | 'server-wins' })`：

1. 确保服务器集合存在（模式不一致抛错）。
2. 通过 `since=0` + 固定 `until=head` 分页拉取服务器全量快照（`until` 即快照游标）。
3. 若本地游标已 `initialized`：仅执行一轮普通同步并返回 `alreadyInitialized: true`，不做覆盖合并。
4. 若本地与服务器**都已有存活数据**（任一侧存在 `deleted=false` 的记录）且未指定 `strategy`：抛出 `strategy_required`，不做任何修改。
5. 仅一侧有数据且未指定策略时按 `merge` 处理。两种策略：
   - `server-wins`：丢弃本地该集合的记录与 outbox（UI 需二次确认），采用服务器快照，游标设为快照 `until`。
   - `merge`：
     - 仅服务器有的记录 → 写入本地；
     - 仅本地有的记录：存活记录 → 若无待推送项则创建 `base_rev=0` 的 put 上传，否则保留现有待推送项；本地墓碑且无待推送 → 丢弃；本地墓碑且有 pending → 保留（推送后由服务端裁决，通常为 noop/conflict）；
     - 两侧都有且本地无待推送 → 采用服务器值；
     - 两侧都有且本地有待推送：
       - `kv`：本地值作为最新写入（LWW），把待推送 mutation 的 `base_rev` 改为服务器当前 `rev` 后推送；
       - `doc`：
         - 若待推送 mutation 的 `base_rev` 等于服务器当前 `rev`（基于当前服务器版本的修改）→ 保留待推送项，推送时将正常应用；
         - 否则若为 `put` 且与服务器存活记录规范化载荷相同 → 采用服务器并清除待推送项；
         - 否则为 `put`（不同载荷，或服务器为墓碑）→ 把本地值作为**冲突副本**新记录上传（`base_rev=0`，发出冲突事件），然后采用服务器记录；
         - 否则为 `delete` → 采用服务器记录，清除待推送删除，发出冲突事件。
     - 游标设为快照 `until`，`initialized=true`。
6. 随后执行一轮普通同步（推送本地/冲突副本并再拉取），返回：

```json
{
  "collection": "todo.tasks",
  "strategy": "merge",
  "alreadyInitialized": false,
  "pulled": 0,
  "pushed": 2,
  "conflicts": 1,
  "localOnlyUploaded": 1,
  "conflictCopies": 1
}
```

### 6.2 重同步（`resync_required`）

客户端收到 `resync_required: true` 后：

1. 用 `since=0` + 固定 `until` 分页拉取服务器全量快照。
2. 快照中无待推送修改的本地记录直接替换为快照；快照中不存在的无待推送本地记录被移除（服务器已清理/不存在）。
3. 快照中存在且有 pending 的记录按 6.1 的 `merge` 规则处理；快照中不存在的 pending 记录保留本地意图并按原 `base_rev` 推送（`doc` 下通常得到 `conflict`，本地载荷保存为冲突副本）。
4. 游标设为快照 `until`，`initialized` 保持 `true`，之后继续正常推送/拉取并发出 `synced` 事件（`resynced: true`）。

### 6.3 冲突副本

- 触发：推送结果为 `conflict` 或 `deleted_conflict` 且原 mutation 为 `put`；以及接入/重同步合并中的 `doc` 冲突。
- 新记录 ID：`<截断到 ≤120 UTF-8 字节的原 ID>~conflict~<base36 时间戳>-<随机后缀>`，保证合法且 ≤200 字节、在本地当前集合与 outbox 中唯一。
- 载荷为本地意图内容；作为 `base_rev=0` 的新 `put` 进入 outbox 并随后上传；原记录采用服务器状态。
- 冲突事件：`{type:'conflict', collection, id, status:'conflict'|'deleted_conflict', serverRecord, localPayload?, conflictId?, at}`。

### 6.4 KV 门面键编码

- 应用 key 满足记录 ID 规则且不以 `k_` / `h_` 开头 → 直接作为记录 ID，载荷为字符串值本身。
- 其他 key → 载荷包装为 `{"$dr_key":"<原始 key>","value":"<字符串值>"}`：
  - 若 `k_` + `base64url(UTF-8 key)` 的 UTF-8 长度 ≤ 200 字节 → 记录 ID 使用该值；
  - 否则记录 ID 为 `h_` + `base64url(sha256(UTF-8 key))`（45 字节固定长度）。
- 读取时 `k_`/`h_` 前缀且载荷为包装对象的记录透明还原原始 key 与值。包装/还原只发生在 KV 门面内，服务端不感知。

## 7. 管理 API `/api/admin`

### 7.1 鉴权

- 管理员密码由 `dataroost init` 通过 `getpass`（或 `--password-stdin`）设置，使用 `hashlib.scrypt`（N=16384, r=8, p=1, dklen=32，16 字节随机盐）。无默认密码；至少 8 个字符。
- **未初始化拦截**：管理员不存在时，所有 `/api/admin/*`（包括 `login`、`session` 与未知路径）返回 **503 `not_initialized`**，错误消息提示执行 `python3.12 -B -m dataroost init`。
- `POST /api/admin/login`：`{"password":"..."}` → 成功返回 `{authenticated:true, csrf_token, expires_at}` 并设置 Cookie：
  `dataroost_session=<随机会话 Token>; HttpOnly; SameSite=Strict; Path=/; Max-Age=<ttl>`；TLS 启用（或请求为 https）时附加 `Secure`。数据库只保存会话 Token 的 SHA-256；`csrf_token` 为随机会话绑定值，存于 `admin_sessions.csrf_token`（非认证凭据，用于在页面刷新后通过 `GET /session` 返回给前端并保存在内存）。
  连续失败 5 次后锁定 30 秒（`429 rate_limited`，`Retry-After` 头与 `details.retry_after_seconds`）；登录成功清零计数；锁定过期后清零。状态为单进程内存态。
- `GET /api/admin/session`：Cookie 有效返回 `{authenticated:true, csrf_token, expires_at}`；无效/过期 401。
- `POST /api/admin/logout`：需会话 + CSRF，删除会话并清除 Cookie。
- 除 `POST /api/admin/login` 外，所有非 `GET` 管理请求（包括 logout）必须携带 `X-CSRF-Token` 头且匹配会话的 `csrf_token`，否则 403 `forbidden`。
- 重置管理员密码（`init --reset-password`）会删除全部管理会话。
- 修改管理员密码（`POST /api/admin/password`，需会话 + CSRF）：`{current_password, new_password}`；校验当前密码，新密码需 8-1024 个字符、非纯空白且不得与当前密码相同；成功后保留当前管理会话并删除其他全部管理会话，返回 `{ok:true}`；当前密码错误/新密码不合法返回 400。
- 管理端写操作与同步使用同一领域写入流程：生成正常 `rev/seq/change_log/record_versions`，actor/updated_by 为 `admin`（集合导入写入记为 `import`），幂等命名空间 `admin`（`mutation_id` 重试返回已保存结果并标记 `replayed:true`）。集合删除仅通过管理端 `DELETE /api/admin/collections/{name}` 提供，同步 API 不提供删除集合。
- 所有管理端写响应都是完整 mutation 结果：`{mutation_id, status, replayed, collection, id, rev, seq, record}`；乐观锁失败返回 409，响应顶层 `current` 为当前记录或 `null`，事务回滚（不保存幂等结果）。

### 7.2 端点清单

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/admin/password` | 修改管理员密码（需 CSRF）：`{current_password, new_password}`；校验当前密码，新密码 8-1024 字符且不得与当前密码相同；成功返回 `{ok:true}`，当前会话保留、其他管理会话失效 |
| `GET` | `/api/admin/overview` | 服务/数据库/集合/记录/墓碑/客户端/head/水位线/备份/uptime |
| `GET` | `/api/admin/settings` | 只读生效配置（`branding`/`server`/`paths`/`limits`/`retention`/`auth`/`ai`），含 `server.apps_port`、`server.apps_public_url` 与 `ai.tls_verify`/`ai.ca_file`/`ai.ssl_verify_enabled`，不含密码/Token/API Key |
| `GET` | `/api/admin/apps` | 托管应用列表 `{apps_origin, apps:[{name,title,description,category,tags,icon,accent,badge,featured,order,url,updated_at,metadata_error}]}`：`apps_origin` 为当前请求对应的托管应用来源（`server.apps_public_url` 或由请求 scheme/host + `server.apps_port` 推导），`url` 保持相对路径 `/apps/<name>/`；扫描 `apps_dir` 下名称合法且包含 `index.html` 的直接子目录（跳过隐藏项、非法名称与越界符号链接）；可选 `app.json` 覆盖/补充展示元数据，缺省回退页面 `<title>`/`<meta name="description">` 与目录名；按 `featured` 优先、`order` 升序、`name` 升序排列；`metadata_error` 在 `app.json` 非法时给出提示并回退 |
| `POST` | `/api/admin/apps` | 创建托管应用（需 CSRF）：查询参数 `name`（目录名匹配 `^[a-z0-9][a-z0-9._-]{0,63}$`）与 `filename`（仅 `.html`/`.htm`/`.zip`），请求体为文件原始字节（受 `limits.max_app_upload_bytes` 限制，默认 50 MiB，Content-Length 与实际读取双重校验）；HTML 单页保存为 `index.html`；ZIP 必须合规：根目录或唯一顶层目录含 UTF-8 `index.html`，仅允许静态资源扩展名（`.html/.htm/.css/.js/.mjs/.json/.webmanifest/.txt/.xml/.map/.svg/.png/.jpg/.jpeg/.gif/.webp/.avif/.ico/.bmp/.woff/.woff2/.ttf/.otf`），禁止绝对路径、`..`、反斜杠、隐藏项、符号链接、加密条目及非 STORED/DEFLATED 压缩，自动忽略 `__MACOSX/`、`.DS_Store` 与 `Thumbs.db`，最多 1000 个文件、单文件 ≤ 64 MiB、解压总计 ≤ 128 MiB，`app.json` 若存在必须合法；临时目录原子落盘到 `apps/<name>/`，返回 201 `{app}`；已存在 → 409 `app_exists`；不合规 → 400；超限 → 413 |
| `PUT` | `/api/admin/apps/{name}` | 更新已有托管应用（需 CSRF）：查询参数 `filename`（仅 `.html`/`.htm`/`.zip`）与 `overwrite_metadata`（`true`/`false`，默认 `false`），请求体为文件原始字节（受 `limits.max_app_upload_bytes` 限制，默认 50 MiB，Content-Length 与实际读取双重校验）；HTML/ZIP 校验、扩展名白名单、大小/数量限制与 `app.json` 校验均与 `POST /api/admin/apps` 一致；新包先写入 `.upload-*` 临时目录完整校验，再备份旧应用目录并整体替换 `apps/<name>/`（旧包中不在新包里的文件会被移除，失败时恢复旧目录并清理临时目录）；`overwrite_metadata=false` 时若现有应用存在合法 `app.json` 则保留原文件（忽略上传包中的 `app.json`），`overwrite_metadata=true` 时使用上传包中的 `app.json`（上传包不含 `app.json` 时会移除现有 `app.json` 并回退到新页面 HTML 元数据）；返回 200 `{app}`；应用不存在/名称非法 → 404；不合规或参数非法 → 400；超限 → 413 |
| `DELETE` | `/api/admin/apps/{name}` | 删除已有托管应用（需 CSRF）：要求合法应用目录且包含 `index.html`，拒绝符号链接与越界路径，永久删除 `apps/<name>/` 全部文件；返回 `{ok:true, name}`；应用不存在/非法 → 404 |
| `POST` | `/api/admin/apps/{name}/rename` | 重命名已有托管应用（需 CSRF）：请求体 `{new_name}`（`new_name` 匹配 `^[a-z0-9][a-z0-9._-]{0,63}$`，不接受未知字段）；在同级 `apps/` 内原子重命名目录并保持文件/元数据不变；目标已存在 → 409 `app_exists`；源应用不存在 → 404；名称非法 → 400；返回 200 `{app}`（新名称与 `/apps/<new_name>/`） |
| `PUT` | `/api/admin/apps/{name}/metadata` | 更新应用元数据：请求体为 `app.json` 字段对象（需 CSRF）；按 `app.json` 规则校验，失败 400 且不修改原文件；校验通过后原子写入 `apps/<name>/app.json`（清理空值/默认值并保留已有未知字段），返回 `{app}`（与列表项同结构）；应用不存在或名称非法 → 404 |
| `GET` | `/api/admin/audit` | 审计日志时间线（只读）：查询参数 `limit`(1..admin_page_size_max，默认 `min(admin_page_size, 100)`，默认配置下为 50)、`before_seq`(可选，仅返回 `seq < before_seq`)、`collection`(精确集合名)、`op=put\|delete\|restore`、`actor`(精确操作者)；按 `seq` 倒序返回 `{items:[{seq,collection,record_id,rev,op,actor,created_at}], has_more, next_before_seq}`；非法参数 → 400 |
| `GET` | `/api/admin/collections` | 集合列表（含 `record_count`、`tombstone_count`、`data_bytes`（存活记录规范化 JSON 的 UTF-8 字节数）、`history_bytes`（全部版本行 JSON 字节数）、`size_bytes`（`data_bytes + history_bytes`，不含 SQLite 页/索引开销）、`last_change_at`） |
| `POST` | `/api/admin/collections` | `{name, mode, schema_version?}`；已存在 409 `collection_exists`；返回 201 `{collection}` |
| `PATCH` | `/api/admin/collections/{name}` | 仅允许 `{schema_version}`；携带 `mode` 或未知字段 → 400；返回 `{collection}` |
| `DELETE` | `/api/admin/collections/{name}` | 永久删除集合及其记录、墓碑、版本历史、审计行、关联幂等结果，并移除客户端白名单授权；返回 `{ok:true, collection, deleted:{records,versions,change_log,mutations,clients_updated}}`；不存在 → 404 |
| `GET` | `/api/admin/collections/{name}/export` | 导出集合存活记录（只读）：查询参数 `format=json\|ndjson`（默认 `json`，仅取存活记录、按记录 `id` 排序、不含墓碑）；返回 `Content-Disposition: attachment` 文件（JSON 为 `{format:"dataroost.collection.v1", exported_at, collection:{name,mode,schema_version}, record_count, records:[{id,payload}]}`；NDJSON 第一行为 `{type:"collection",format,...}` 集合元数据，之后每行为 `{type:"record",id,payload}`）；集合不存在 → 404；非法 format → 400 |
| `POST` | `/api/admin/collections/{name}/import` | 合并导入集合 JSON/NDJSON（需 CSRF）：查询参数 `format=json\|ndjson`（默认 `json`）与 `create=true\|false`（默认 `false`，为 `true` 且目标集合不存在时按文件元数据 `mode`/`schema_version` 创建）；请求体为文件原始字节（受 `limits.max_import_bytes` 限制，默认 50 MiB）；写入前完整解析并校验全部记录（格式 `dataroost.collection.v1`、唯一记录 ID、合法 payload、拒绝墓碑记录），目标已存在时校验模式一致；按 ID 合并：新 ID 创建、已存在不同载荷生成新版本、相同规范化载荷跳过、墓碑通过导入载荷复活，写入者 `updated_by`/`change_log.actor` 记为 `import`，不删除导入文件中未出现的现有记录；成功返回 `{collection,format,source_collection,created_collection,total,created,updated,unchanged}`；结构/校验错误 → 400（或载荷超限 413），目标缺失且未启用自动创建 → 404，模式不匹配 → 409 `collection_mode_mismatch`，超限 → 413 |
| `GET` | `/api/admin/collections/{name}/records` | `offset`(≥0) / `limit`(1..admin_page_size_max) / `q`(区分大小写的 ID 前缀) / `deleted=exclude\|include\|only`；返回 `{items,total,offset,limit}`，items 为不含 `payload` 的记录摘要，按最近更新倒序（`updated_at DESC, seq DESC, id ASC`） |
| `GET` | `/api/admin/collections/{name}/records/{id}` | 当前记录详情（含载荷与墓碑）：`{record}` |
| `PUT` | `/api/admin/collections/{name}/records/{id}` | `{base_rev, payload, mutation_id}`；严格乐观锁；409 附 `current`；墓碑上 `base_rev=墓碑 rev` 可显式复活 |
| `POST` | `/api/admin/collections/{name}/records/{id}/delete` | `{base_rev, mutation_id}`；生成墓碑；记录不存在且 `base_rev=0` 或已是墓碑（`base_rev=rev`）→ `noop` |
| `GET` | `/api/admin/collections/{name}/records/{id}/versions` | `before_rev`(可选，仅返回 `rev < before_rev`) / `limit`；返回 `{items, has_more}`，元数据含 `payload_bytes`，不含完整载荷，按 rev 降序 |
| `GET` | `/api/admin/collections/{name}/records/{id}/versions/{rev}` | 指定版本完整内容：`{version}`（墓碑 `payload:null, deleted:true`） |
| `POST` | `/api/admin/collections/{name}/records/{id}/restore` | `{version_rev, base_rev, mutation_id}`；严格乐观锁；生成新 `rev/seq`，`op=restore`；版本为墓碑 → 400；版本不存在 → 404 |
| `GET` | `/api/admin/clients` | 客户端列表 `{clients:[...]}`（含 `expires_at`，不含 Token 明文/哈希） |
| `POST` | `/api/admin/clients` | `{name, kind: extension\|app\|other, collections: null\|[...], expires_at?: ISO-8601\|null}` → 201 `{client, token}`；`expires_at` 必须晚于当前时间，缺省/null 永不过期；明文 Token 仅此一次 |
| `PATCH` | `/api/admin/clients/{id}/expiry` | `{expires_at: ISO-8601\|null}`：修改有效期（null 为永不过期，非空必须晚于当前时间）；已吊销 → 409 `client_revoked`；返回 `{client}` |
| `DELETE` | `/api/admin/clients/{id}` | 删除客户端记录；仅已吊销客户端可删除，未吊销 → 409 `client_not_revoked`；成功返回 `{ok:true, client_id}` |
| `POST` | `/api/admin/clients/{id}/revoke` | 吊销（幂等）；返回 `{client}` |
| `POST` | `/api/admin/clients/{id}/rotate` | 生成新 Token 并返回一次 `{client, token}`；旧 Token 立即失效；已吊销 → 409 `client_revoked`；已过期 → 409 `client_expired` |
| `GET` | `/api/admin/backups` | `{backups:[{filename,kind,size,created_at}]}`，按时间新到旧；仅白名单文件名且非符号链接 |
| `POST` | `/api/admin/backups` | 创建一致性备份并返回 201 `{backup}`；同时更新 `last_backup_at`、按 `backup_keep` 清理常规备份 |
| `GET` | `/api/admin/backups/{filename}` | 下载备份（`Content-Disposition: attachment`，`Cache-Control: no-store`）；文件名必须匹配白名单正则，否则 404 |
| `POST` | `/api/admin/login` / `logout`；`GET` `/api/admin/session` | 见 7.1 |

`overview` 响应字段：`version, server_version, protocol_version, database_size_bytes, database_file_size_bytes, database_wal_size_bytes, collections_count, records_count, tombstones_count, clients_count(可用：未吊销且未过期), clients_total, head, tombstone_watermark, backups_count, latest_backup, uptime_seconds, started_at, initialized_at, instance_id`。

其中 `uptime_seconds` 为 `started_at` 到当前 UTC 时间的墙钟秒数（包含系统睡眠/挂起时间），与界面显示的启动时间保持一致。

### 7.3 备份文件名白名单

```regex
^(dataroost|pre-migrate|pre-restore)-\d{8}T\d{6}Z(?:-\d{1,4})?\.db$
```

- 同一秒内多次备份追加 `-1`、`-2`…。
- 自动清理（`backup_keep`）只作用于 `dataroost-*` 常规备份；`pre-migrate-*` 与 `pre-restore-*` 安全副本不会被自动删除。
- 备份通过 `sqlite3.Connection.backup()` 生成；恢复只能通过停止服务后的 CLI `restore`（管理台不提供在线恢复）。

### 7.4 AI 助手接口（`/api/admin/ai/*`）

所有 AI 管理接口均需管理员会话；非 GET 请求必须携带 `X-CSRF-Token`。AI 能力与工具边界见 `docs/ai-capabilities.md`（发布包内 `AI_CAPABILITIES.md`）。

| 方法 | 路径 | 请求/响应 |
| --- | --- | --- |
| `GET` | `/api/admin/ai/settings` | 返回脱敏模型配置与 TLS 状态：`{settings:{configured, base_url, api_key_configured, api_key_masked, models, default_model, updated_at}, tls:{verify, tls_verify, ca_file}}`；不返回 API Key 明文 |
| `PUT` | `/api/admin/ai/settings` | `{base_url, models, default_model, api_key?}`；`base_url` 仅支持 `http/https`；`models` 非空、去重、最多 100 个；`default_model` 必须在 `models` 中；`api_key` 省略保持原值，空字符串清除；返回更新后的脱敏配置与 `tls` 状态 |
| `GET` | `/api/admin/ai/conversations` | 对话列表与分页：查询参数 `page`(默认 1)、`page_size`(默认 20，1–100)、`q`(标题关键词，最长 200)、`model`(精确匹配)、`date_field=created\|updated`(默认 updated)、`date_from`/`date_to`(日期 `YYYY-MM-DD` 或 ISO-8601，含边界；`date_from` 不能晚于 `date_to`)、`pending=true\|false`（仅看/排除有待确认操作的会话）；返回 `{conversations:[{id,title,model,created_at,updated_at,message_count,pending_count}], total, page, page_size, pages, models:[...]}`，按最近更新倒序 |
| `GET` | `/api/admin/ai/conversations/{id}` | `{conversation, messages:[{id,role,content,model,created_at,meta?}], pending_actions:[{id,tool_name,arguments,summary,status,result,error,created_at,resolved_at}]}`；助手消息 `meta` 可包含 `pending_action_ids`、`tool_steps`（工具调用摘要/状态/耗时/截断参数与结果预览/错误）与 `duration_ms` |
| `DELETE` | `/api/admin/ai/conversations/{id}` | 删除对话并级联删除消息与待确认操作，返回 `{ok:true, conversation_id}` |
| `POST` | `/api/admin/ai/conversations/batch-delete` | 批量删除会话（需 CSRF）：`{ids:[...]}`（非空数组，最多 200 个，自动去重）；返回 `{ok:true, deleted}`；级联删除消息与待确认操作 |
| `POST` | `/api/admin/ai/chat` | `{message, conversation_id?, model?}`；`message` 非空且 ≤32000 字符；`model` 省略使用默认模型，否则必须在已配置 `models` 中；返回 `{conversation, model, user_message, assistant_message, pending_actions}`；上游错误返回 `502 ai_upstream_error`（用户消息保留在对话中） |
| `POST` | `/api/admin/ai/chat/stream` | 与 `/chat` 相同请求体与校验（需 CSRF）；返回 `application/x-ndjson; charset=utf-8` 流，每行一个 JSON 事件：`started`、`model_start`、`model_end`、`tool_start`、`tool_end`、`heartbeat`（约每 10 秒）、`done`（`result` 与 `/chat` 返回一致）、`error`；配置/模型/对话校验错误在开流前按普通 4xx JSON 返回；流内上游错误以 `error` 事件结束（事件 `error` 含 `code/message/details/status`，用户消息保留在对话中） |
| `POST` | `/api/admin/ai/actions/{id}/confirm` | 确认并执行待确认操作，返回 `{action, result}`；`create_client`/`rotate_client` 额外返回一次性 `token`（不写入对话或操作结果）；失败时操作标记为 `failed` 并返回对应领域错误（如 `409 rev_mismatch`） |
| `POST` | `/api/admin/ai/actions/{id}/cancel` | 取消待确认操作，返回 `{action}`；已处理的操作返回 `409 ai_action_not_pending` |
| `GET` | `/api/admin/ai/prompts` | 常用提示词列表：可选 `enabled=true\|false` 过滤；返回 `{prompts:[{id,title,content,enabled,created_at,updated_at}]}`（按创建时间升序）；非法 `enabled` → 400 |
| `POST` | `/api/admin/ai/prompts` | 新建提示词（需 CSRF）：`{title, content, enabled?}`，`title` 去空白后 1–80 字符且不能含控制字符，`content` 去空白后 1–32000 字符，`enabled` 默认 `true`；返回 201 `{prompt}` |
| `PATCH` | `/api/admin/ai/prompts/{id}` | 更新提示词（需 CSRF）：`title` / `content` / `enabled` 至少提供一项且不允许未知字段；返回 `{prompt}`；不存在 → 404 |
| `DELETE` | `/api/admin/ai/prompts/{id}` | 删除提示词（需 CSRF），返回 `{ok:true, prompt_id}`；不存在 → 404 |

- 模型请求发往 `<base_url>/chat/completions`（也兼容直接填完整 `/chat/completions` 地址），请求体包含 `model`、`messages`、`tools`、`tool_choice:"auto"`、`stream:false`。HTTPS 证书校验由配置 `[ai] tls_verify`（默认 `false`）与 `ca_file` 控制：`tls_verify=true` 使用系统 CA，配置 `ca_file` 使用私有 CA 并启用校验；配置 `ca_file` 不存在/无法加载时返回 `500 ai_tls_config_error`。管理台 AI 设置页会展示当前校验状态与数据外发提示。
- 只读工具直接执行并返回给模型；写入类工具只创建 `pending` 待确认操作，管理员确认后才通过领域写入函数执行，记录 `updated_by`/`change_log.actor` 为 `ai`。
- 平台知识问答：只读工具 `search_platform_docs` 在内存中检索随程序发布的平台文档（中文二元组 + ASCII 分词的 BM25），返回匹配章节片段、来源与章节路径；不读写数据库、不访问任意文件路径、不需要数据库迁移或额外依赖。
- 执行过程追踪：管理台默认使用 `/api/admin/ai/chat/stream`；服务端在独立工作线程执行对话编排并通过 NDJSON 实时推送模型轮次与工具调用事件（`tool_end` 含 `success` / `error` / `pending_confirmation` 状态、耗时、截断参数/结果预览与错误）；助手消息完成后将 `tool_steps` 与 `duration_ms` 写入现有 `ai_messages.meta_json`，不新增表结构或迁移；完整工具原始结果不持久化，一次性 Token 不写入事件或过程记录。
- 对话和待确认操作存储在 schema v3 的 `ai_settings`、`ai_conversations`、`ai_messages`、`ai_pending_actions` 表中；常用提示词存储在 schema v4 的 `ai_prompts` 表中；删除对话会级联清理。

## 8. 静态托管与安全

| 路径（来源） | 行为 |
| --- | --- |
| 主端口与托管应用端口 `/api/branding` | 公开只读平台标识：`{"name":"...","description":"..."}`（来自配置 `[branding]`，`Cache-Control: no-store`，无需鉴权，用于管理台登录页与侧边栏） |
| 主端口 `/` | 302 → `/admin/` |
| 主端口 `/admin`、`/admin/`、`/admin/<spa-route>` | 管理台 SPA；`/admin/*` 非文件路径回退 `index.html`；看起来像缺失文件（最后一段含 `.`）返回 404；`assets/*` 长缓存（immutable），`index.html` `no-cache` + CSP |
| 主端口与托管应用端口 `/sdk/{filename}` | 仅允许 `dataroost-sync.esm.js`、`dataroost-sync.iife.js`；`Cache-Control: no-cache`、`Access-Control-Allow-Origin: *` |
| 主端口 `/apps/<name>...` | 302 跳转到托管应用来源（`server.apps_public_url` 或请求 host + `server.apps_port`），不直接提供应用文件 |
| 托管应用端口 `/apps/<name>/...` | 数据目录 `apps/<name>/` 下的自有 HTML 应用；`/apps/<name>` → 302 加斜杠；禁止路径穿越、`..`、反斜杠与 NUL；目录默认 `index.html`；`Cache-Control: no-cache` |
| 托管应用端口其他路径 | 仅挂载 `/apps/*`、`/sdk/*`、`/api/v1/*`（与主端口共用同步 API）及公开 `/api/branding`；`/admin/*`、`/api/admin/*` 及 AI 路由返回 404，不挂载 |

安全中间件与响应头：

- **Host 校验**：`TrustedHostMiddleware` 只允许配置的 `allowed_hosts`（默认 `127.0.0.1`、`localhost`，自动忽略端口）；非法 Host 返回 400，防止 DNS rebinding。
- **CORS**：默认关闭；仅当配置 `server.cors_allowed_origins`（不允许 `*`）时，对 `/api/v1/*` 生效（简单请求与 OPTIONS 预检）；**管理 API 永不返回 CORS 头**；不使用 Cookie 跨域。
- **来源隔离**：托管应用运行在独立端口 `server.apps_port`（默认 8655），该来源只挂载 `/apps/*`、`/sdk/*`、`/api/v1/*` 与公开 `/api/branding`，不挂载管理台、管理 API 或 AI 路由；托管页面 JS 无法读取管理台会话响应或 CSRF，也不能跨来源调用管理 API。
- **安全头**：所有响应带 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`X-Request-ID`。
- **管理台 CSP**：`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`。
- **请求日志**：记录方法、路径、状态码、耗时、request_id、client_id、remote（来源 IP）与错误请求的 error_code；5xx 以 ERROR 级别记录错误码/消息/截断详情，未处理异常记录完整 traceback，500 响应保留 `X-Request-ID` 与安全响应头；不记录 Token 明文、密码、Cookie 值、API Key、请求体、对话内容或工具参数/结果原文。

## 9. 保留期与维护任务

服务启动时执行一次清理与自动备份检查，之后每 `maintenance_interval_hours`（默认 24）小时执行一次（进程内线程，不使用外部 cron/子进程；失败仅记录日志，下个周期或下次启动重试）：

| 配置 | 默认 | 行为 |
| --- | --- | --- |
| `versions_per_record` | 100 | 每条记录最多保留最新 N 个版本；当前版本永不清理 |
| `version_retention_days` | 180 | 清理超过天数且非当前的旧版本 |
| `tombstone_retention_days` | 90 | 清理过期墓碑及其版本行，推进 `tombstone_watermark` |
| `mutation_retention_days` | 180 | 清理过期的幂等结果（不得短于墓碑保留期） |
| `change_log_retention_days` | 30 | 清理审计行；不影响 `seq` 递增与增量拉取（拉取基于 `records.seq`） |
| `backup_keep` | 14 | 常规备份保留份数 |
| 自动备份 | 24h | 若 `last_backup_at` 缺失或距今 ≥24 小时则创建备份（服务未运行时在下次启动补做） |
