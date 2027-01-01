# 架构与设计说明

本文记录 DataRoost 的架构、存储模型、运行环境门禁、安全模型，以及相对初始开发方案（v1.0）所做的合理优化与取舍。

## 1. 目标与约束

- **场景**：纯内网、本地自用、单用户、单进程的个人 JSON 数据中枢；为浏览器扩展与单 HTML 应用提供本地持久化与双向同步，并提供管理后台与可选外部模型驱动的 AI 助手（OpenAI 兼容接口，工具调用操作平台资源）。
- **最高优先级约束（二进制门禁）**：发布物必须在已预装 `starlette==1.10.0` / `uvicorn==0.58.0` 的零安装 Python 3.12 环境中直接运行（发布包不包含依赖包）；运行期只允许标准库（含 Python 自带 stdlib 扩展模块）+ `starlette` + `uvicorn` 及其纯 Python 传递依赖；不加载第三方原生扩展、不启动外部进程、不调用外部二进制；前端产物只能是纯文本静态资源，无 CDN / 在线字体 / 在线图标 / WASM。
- **开发环境无约束**：开发期可使用 Node、pnpm、Vitest、pytest、Playwright 等工具，但产物必须满足门禁。
- **规模假设**：万级以内记录、KB 级 JSON；不针对高并发或大数据量设计；最终一致，不要求亚秒级实时。

## 2. 组件与请求流

```text
管理台（Vue SPA /admin/，同源 Cookie + CSRF，默认 :8654）
浏览器扩展 / 其它 HTTP 客户端（Bearer Token，/api/v1/*，默认 :8654）
        │
        ▼
管理端 Starlette 应用（Uvicorn: loop=asyncio, http=h11, ws=none, workers=1, reload=False）
  ├─ RequestContextMiddleware   request_id、安全头、结构化请求日志
  ├─ TrustedHostMiddleware      Host 白名单（防 DNS rebinding）
  ├─ SyncCorsMiddleware         仅 /api/v1/* 的可选 CORS（默认关闭）
  ├─ BodyLimitMiddleware        Content-Length 早拒绝（413）
  ├─ AdminGuardMiddleware       /api/admin/* 未初始化 → 503 not_initialized
  ├─ 路由与异常映射             DomainError / HTTPException / 500 JSON
  ├─ 静态路由                   /admin/*（SPA fallback + CSP）、/sdk/*、/ → /admin/、
  │                             /apps/* → 302 跳转到托管应用独立来源（默认 :8655）
  ├─ 公开信息                   GET /api/branding（平台名称/描述）
  ├─ 同步 API /api/v1/*         health、meta、collections、changes、batch
  ├─ 管理 API /api/admin/*      login/session/logout、overview、collections、records（含导出/导入）、
  │                             versions、restore、audit、clients、backups、settings、ai/*
  └─ 领域层 + 存储层             纯 Python 同步；同步函数经 Starlette 线程池执行

托管应用 Starlette 应用（独立来源，默认 :8655；只挂载以下路由，不含管理台/AI）
  ├─ 同步 API /api/v1/*         同源调用，无需 CORS
  ├─ /api/branding              公开只读平台标识
  ├─ /sdk/*                     SDK 静态文件
  └─ /apps/*                    数据目录 apps/<name>/ 下的静态 HTML/资源
        │
        ▼
SQLite（单文件、WAL）+ backups/ + apps/ + logs/
```

- 路由处理器为 `async def`：使用 `read_json_body` 流式读取并限制请求体，再通过 `run_in_threadpool` 调用同步领域函数，避免阻塞事件循环；SQLite 使用短连接与短事务。
- 写事务以 `BEGIN IMMEDIATE` 开始（`isolation_level=None` 手动管理），每次写入是一个独立事务；读请求使用自动提交连接。
- 维护任务运行在进程内后台线程（启动时立即执行一次，之后周期执行），失败只记日志，不影响服务。
- 集合级可携带性由 `domain/portability.py` 提供：导出只包含存活记录并按记录 ID 排序（JSON 封装或 NDJSON 第一行元数据 + 逐行记录）；导入先完整解析/校验全部记录与集合元数据，再在目标集合（可选自动创建）上通过 `admin_put_record` 合并：新 ID 创建、不同载荷生成新版本、相同规范化载荷跳过、墓碑复活，写入者记为 `import`，不会删除导入文件中未出现的现有记录；不引入数据库迁移。
- 审计时间线由 `domain/audit.py` 只读查询 `change_log`（按 `seq` 倒序、`before_seq` 游标分页，支持集合/操作/操作者精确筛选），复用现有全局序号与保留期清理机制，不新增表或迁移。

## 3. 存储模型（schema v4：`0001_init.sql` + `0002_client_expiry.sql` + `0003_ai.sql` + `0004_ai_prompts.sql`）

术语约定：记录级 `rev` 的中文名为**版本号**，`seq` 的中文名为**全局序号**；集合的 `schema_version` 在页面显示为「schema 版本」，与版本号/全局序号不是同一概念。管理台页面与中文文案统一使用中文术语，API/JSON 字段与错误码保持 `rev`、`seq`。

| 表 | 关键字段 | 说明 |
| --- | --- | --- |
| `meta` | `key, value` | `last_seq`（head）、`tombstone_watermark`、`instance_id`、`initialized_at`、`last_backup_at` |
| `collections` | `name PK, mode(kv/doc), schema_version, created_at, updated_at` | 模式创建后不可修改 |
| `records` | `PK(collection,id)`，`payload`（规范化 JSON 文本或 NULL）、`rev`、`seq`、`deleted`、`updated_at`、`updated_by` | 索引 `(collection, seq)`、`(collection, deleted)` |
| `change_log` | `seq INTEGER PK AUTOINCREMENT`、`collection, record_id, rev, op(put/delete/restore), actor, created_at` | 全局 `seq` 唯一来源与审计；保留期后可清理，不影响 `seq` 递增 |
| `record_versions` | `PK(collection,record_id,rev)`，`payload, deleted, op, updated_at, updated_by` | 每次接受写入追加新状态；恢复旧版本生成新 `rev` 而非改写历史 |
| `clients` | `id PK, name, kind, token_hash UNIQUE, token_hint, collections_json, created_at, revoked_at, last_seen_at, expires_at` | 不存 Token 明文；`collections_json` 为 `"null"` 或 JSON 数组；`expires_at` 为可空 UTC 到期时间（`0002_client_expiry.sql`） |
| `mutations` | `PK(client_id, mutation_id)`，`status, result_json, created_at` | 幂等结果（含冲突/错误结果）；`client_id` 为客户端 ID 或 `admin` |
| `admin` | 单行 `id=1`，`password_hash, salt, params_json, updated_at` | scrypt 参数与盐/哈希 |
| `admin_sessions` | `session_hash PK, csrf_token, created_at, expires_at, last_seen_at` | 只存随机会话 Token 的 SHA-256 |
| `ai_settings` | 单行 `id=1`：`base_url, api_key, models_json, default_model, updated_at` | 单个 OpenAI 兼容渠道配置；支持多模型与默认模型；API Key 仅管理台脱敏返回 |
| `ai_conversations` / `ai_messages` | 对话标题/模型/时间；消息 `role(user/assistant), content, model, meta_json`（`pending_action_ids`、`tool_steps` 摘要/截断预览、`duration_ms`） | 管理台 AI 助手对话历史（级联删除；完整工具原始结果不持久化，一次性 Token 不落库） |
| `ai_pending_actions` | `id PK, conversation_id, tool_name, arguments_json, summary, status(pending/executed/cancelled/failed), result_json, error_json, created_at, resolved_at` | AI 写入类工具生成的待确认操作；确认后才执行，一次性 Token 不写入结果 |
| `ai_prompts` | `id PK, title, content, enabled(0/1), created_at, updated_at` | AI 管理页维护的常用提示词；启用的提示词标题展示在对话空状态页，点击填充内容 |

迁移：纯 SQL 文件按 `0001_...`、`0002_...` 连续编号；启动/`init`/`check` 时按 `PRAGMA user_version` 在显式事务中逐个应用（不使用 `executescript`，避免隐式提交）；已有非空数据库迁移前先生成 `pre-migrate-*` 备份；版本高于程序支持范围时报错拒绝启动。

## 4. 同步协议实现要点

- `seq` 由 `change_log` 插入时的 `AUTOINCREMENT` 行号产生，并在同一事务内更新 `meta.last_seq`；冲突、`noop`、校验失败不写 `change_log`，不消耗序号。
- 拉取基于 `records.seq` 范围查询（`seq > since AND seq <= until ORDER BY seq`），`limit + 1` 判断 `has_more`；`until` 在翻页期间固定，避免无界翻页与漏数据。
- 重同步条件：`since > 0` 且（`since < tombstone_watermark` 或 `since > head`）；`since=0` 始终是全量快照。`until < since` 在校验阶段直接 400。
- 批量接口逐条独立事务；幂等检查与写入在同一事务内；同一 `(client_id, mutation_id)` 重放返回保存结果并标记 `replayed: true`。
- 冲突矩阵严格按 `docs/protocol.md` 第 5 节实现，测试 `tests/test_conflict_matrix.py` 覆盖该节全表。
- 管理端写入采用严格乐观锁（`base_rev` 必须等于当前 `rev`，不存在时为 0），`kv` 与 `doc` 一致；不匹配返回 409 + `current`，事务回滚不保存幂等记录。

### 为什么清理水位线是全局的？

清理时把所有被清理墓碑的最大 `seq` 写入全局 `tombstone_watermark`，任何集合的游标满足 `0 < since < watermark` 都会触发 `resync_required`。这比按集合维护水位线更保守：某个集合的老客户端可能在其他集合清理墓碑后被要求做一次全量重同步，但绝不会漏掉被清理墓碑所代表的删除语义，实现与验证都更简单。个人级数据量下重同步成本可接受。

## 5. 首次接入、重同步与冲突副本

- **`doc` 合并规则优化**：初始方案对所有“两侧都有且本地有 pending”的 `doc` 记录一律生成冲突副本。实现中增加了一个精确判断：若 pending mutation 的 `base_rev` **恰好等于** 服务器当前 `rev`（说明本地修改本来就基于服务器最新版本，只是尚未推送），则保留 pending 并让推送正常 `applied`。只有真正基于旧版本/未知版本（`base_rev != rev`）的 `doc` 修改才生成冲突副本。这样既满足“不静默覆盖并发修改”，也避免把基于最新版本的正常离线编辑误判为冲突。
- **`doc` pending delete 冲突**：删除没有可保留的载荷，合并时采用服务器记录、清除本地待推送删除并发出冲突事件（不生成副本）。
- **`resync` 与首次接入的区别**：`initialize` 时“仅本地有的存活记录”会作为 `base_rev=0` 的新记录上传；`resync` 时快照中不存在的无 pending 本地记录会被移除（服务器已清理/不存在），仅在本地有 pending 的记录保留本地意图并按原 `base_rev` 推送（通常会得到 `conflict` / `deleted_conflict` 并由 SDK 保存为冲突副本）。
- **重试与失败处理**：传输层对网络错误/超时/429/5xx 做指数退避重试（默认 2 次）；`retryable=false` 的批量单条错误在本地标记 `failed`，后续同步跳过，直到用户编辑该记录（替换失败 mutation）或调用 `retryFailed()`。`retryable=true` 停止本轮推送并保留 outbox。
- **在途期间的新编辑**：同一记录同时最多一个在途 mutation；在途成功拿到新 `rev` 后，剩余待推送项的 `base_rev` 会更新为最新 `rev` 并保留本地意图；在途结果若为冲突，冲突副本保存的是在途 mutation 的载荷，剩余新编辑保留原 `base_rev`，下次推送会再次安全裁决（`doc` 再冲突/`kv` LWW），不会静默覆盖服务器变更。

### KV 门面键编码的扩展

初始方案示例为 `k_ + base64url(UTF-8 key)`。由于记录 ID 上限是 200 UTF-8 字节，而 base64url 会膨胀约 4/3，key 超过约 148 字节时该编码会超出 ID 上限。实现保留 `k_` 规则用于较短 key，并对超长 key 改用 `h_ + base64url(sha256(UTF-8 key))`（固定 45 字节）；原始 key 始终存放在载荷包装层 `{ "$dr_key", "value" }` 中，读写完全透明。同时把 `k_` 与 `h_` 前缀都视为保留前缀，避免直接使用这些前缀作为记录 ID 时与编码记录冲突。

## 6. 维护、清理与备份

- 版本清理同时受条数（`versions_per_record`）与天数（`version_retention_days`）约束；当前版本（`records.rev` 对应版本）**永不清理**；按条数裁剪使用窗口函数 `ROW_NUMBER()`。
- 墓碑清理删除过期墓碑记录及其全部版本行并推进水位线；`change_log` 清理不影响 `seq` 连续性（`sqlite_sequence` 保留）与增量拉取（拉取基于 `records.seq`）。
- 幂等记录与过期会话清理独立按各自保留期/过期时间执行。
- 管理端删除集合会清理该集合的记录、墓碑、版本历史、审计行、关联幂等结果并移除客户端白名单授权；已有历史序号时同时推进 `head` 与 `tombstone_watermark`，强制旧游标客户端全量重同步。
- 备份使用 `sqlite3.Connection.backup()`（在线备份 API）；`dataroost-*` 常规备份按 `backup_keep` 轮转；`pre-migrate-*`、`pre-restore-*` 安全副本不自动清理（更安全，代价是需人工归档）。恢复前校验完整性、schema 版本与必要表，自动生成 `pre-restore-*`，原子替换并清理 WAL/SHM。
- 自动备份通过 `meta.last_backup_at` 记录上次成功备份时间，服务启动时补检，24 小时间隔。
- SQLite 不开启 `auto_vacuum`，删除/清理释放的页留在空闲链表中，数据库文件不会自动缩小；需要回收时停服执行 `dataroost vacuum`（`VACUUM`），该操作重建数据库文件并清除空闲页，不改变 WAL 模式、schema 版本与现有数据。

## 7. 安全模型

- **客户端 Token**：`dr_` + 256 位随机熵；数据库只存 SHA-256；支持可选 `expires_at`（UTC 到期自动返回 401，过期 Token 不可轮换，可在管理台修改有效期/清除为永不过期）；吊销/轮换/删除即时生效；已吊销客户端可永久删除（未吊销 409）；白名单校验先于集合存在性检查，不泄露集合是否存在；`last_seen_at` 限频更新。
- **管理员密码**：`hashlib.scrypt`（N=16384、r=8、p=1、dklen=32、随机 16 字节盐），无默认密码，最少 8 字符；重设密码清除全部管理会话。
- **会话与 CSRF**：随机会话 Token 放在 `HttpOnly; SameSite=Strict; Path=/` Cookie（TLS 时 `Secure`），数据库只存会话 Token 的 SHA-256；CSRF Token 与会话绑定，前端只保存在内存，写请求通过 `X-CSRF-Token` 提交。
  - **与初始方案的差异**：初始方案写的是数据库只存 `csrf_hash`，但又要求 `GET /api/admin/session` 在页面刷新后返回 `csrf_token`。仅存哈希无法反推出 Token，因此实现改为在 `admin_sessions` 保存随机 `csrf_token` 原文（它不是认证凭据；认证仍依赖 HttpOnly Cookie 对应的会话哈希）。这样刷新页面后管理台可以通过已认证的同源 `GET /session` 取回 CSRF Token，同时保持“不持久化在浏览器存储、只放内存”的设计。
- **登录退避**：单进程内存态，连续失败 5 次锁定 30 秒，返回 429 与 `Retry-After`；成功登录清零。
- **网络边界**：默认仅回环监听 + Host 白名单；CORS 默认关闭且仅作用于同步 API；管理台与 API 带安全头，管理台额外 CSP（脚本仅同源、样式允许构建所需内联样式、`frame-ancestors 'none'`）。
- **AI 助手（配置与数据边界）**：管理台 `/api/admin/ai/*` 全部需要管理员会话，写操作需 CSRF；模型渠道在管理台配置（`ai_settings` 保存单个渠道、多模型、默认模型），API Key 不返回明文，仅返回脱敏掩码；上游 OpenAI 兼容请求只使用标准库 `urllib.request` / `ssl`，不引入新依赖；HTTPS 证书校验由 `[ai]` 配置控制（`tls_verify` 默认 `false` 以兼容自签内网模型，设为 `true` 使用系统 CA，配置 `ca_file` 使用私有 CA 并启用校验），设置页显示当前校验状态与数据外发提示；启用 AI 后对话内容与工具结果会发送到配置的模型服务，未配置/未使用时完全离线；对话与待确认操作保存在 SQLite，随备份一起保存，运行期不加密存储。
- **AI 助手（写入确认、知识问答与流式过程）**：写入类工具绝不直接执行，而是写入 `ai_pending_actions`，经管理员在界面确认后才调用领域写入函数（记录写入使用 `base_rev` 乐观锁，`updated_by`/`change_log.actor` 为 `ai`，一次性 Token 仅确认响应返回）。平台知识问答通过只读工具 `search_platform_docs` 在内存中检索随程序发布的平台文档（中文二元组 + ASCII 分词 BM25），返回章节片段并要求引用来源，不新增数据库表或迁移。对话过程通过 `POST /api/admin/ai/chat/stream` 以 NDJSON 推送模型轮次与工具调用事件（独立工作线程执行领域逻辑、约每 10 秒心跳），助手消息完成后把 `tool_steps` / `duration_ms` 写入现有 `ai_messages.meta_json`（无新表/迁移，完整原始结果不落库）；前端 `AiProcessTrace.vue` 实时展示并支持历史回看。AI 能力与工具边界见 `docs/ai-capabilities.md`。
- **静态托管与来源隔离**：`/admin/*` 与 `/apps/*` 均做路径解析与根目录约束校验（拒绝 `..`、反斜杠、NUL、符号链接逃逸）。管理台、管理 API 与 AI API 只挂载在主端口（`server.port`，默认 8654）；`/apps/*`、`/sdk/*`、`/api/v1/*` 与公开 `/api/branding` 还单独挂载在专属托管应用端口（`server.apps_port`，默认 8655），该来源不挂载任何管理/管理 API/AI 路由，托管页面 JS 与管理台不同源，无法读取管理台 Cookie、CSRF 或调用管理 API；主端口旧 `/apps/...` 地址 302 跳转到托管应用来源。仍需为每个应用分配受限 Token，并建议只放置可信页面。
  - **创建与更新**：`POST /api/admin/apps`（管理员会话 + CSRF）上传单页面 HTML 或 ZIP：HTML 校验 UTF-8/非空并写入 `index.html`；ZIP 在临时目录校验路径、隐藏项、符号链接、加密与压缩方式后按白名单扩展名流式解压，并限制文件数（1000）、单文件（64 MiB）与总计（128 MiB）解压大小，校验 `index.html`/`app.json` 后原子重命名为 `apps/<name>/`。临时目录位于 `apps_dir` 下（前缀 `.upload-`，隐藏且不参与应用扫描，目录权限 `0700`、文件权限 `0600`），正常与失败路径都在 `finally` 中清理，服务启动时还会兜底清理异常退出遗留的 `.upload-*` 目录；已存在应用返回 409 `app_exists`。更新通过 `PUT /api/admin/apps/{name}` 执行同样校验后，先备份旧目录再整体替换（失败恢复旧目录，遗留 `.replace-*` 备份在启动时清理/恢复），并由 `overwrite_metadata` 决定保留现有 `app.json` 或使用上传包元数据。
  - **元数据、重命名与删除**：`app.json` 在线编辑（`PUT /api/admin/apps/{name}/metadata`）需管理员会话 + CSRF，仅写入合法应用目录内文件（拒绝符号链接/越界路径），校验通过后原子替换并保留已有未知字段，不修改应用 HTML。重命名（`POST /api/admin/apps/{name}/rename`）在同级目录内原子移动并校验目标不存在；删除（`DELETE /api/admin/apps/{name}`）移除合法应用目录；两者均需 CSRF，拒绝符号链接、非法名称与越界路径。
- **不加密存储**：门禁排除了 `cryptography` 等二进制依赖；依赖主机账户权限、磁盘加密与备份访问控制。
- **日志与错误**：控制台与 `logs/dataroost.log`（UTC 毫秒时间戳，5 MiB × 5 份轮转，文件权限 `0600`）；请求日志记录方法/路径/状态码/耗时/request_id/client_id/remote/error_code，5xx `DomainError`/HTTP 异常记录错误码、消息与截断详情，未处理异常记录完整 traceback 且 500 响应保留 `X-Request-ID` 与安全响应头；AI 对话完成摘要/工具失败/流式失败、同步批量数据库异常、维护与自动备份、托管应用与知识文档读取异常均记录上下文与 traceback；不记录 Token 明文、密码、Cookie、API Key、请求体、对话内容与工具参数/结果原文；错误响应不泄露堆栈。

## 8. 前端管理台

- **技术栈**：Vue 3 + TypeScript + Vite + Element Plus + Pinia（UI/会话/主题偏好/平台标识）+ Vue Router（history 模式，基路径 `/admin/`）+ `@tanstack/vue-query`（主要业务查询缓存）+ CodeMirror 6（JSON 编辑与 `@codemirror/merge` diff，按路由/异步组件懒加载）；审计日志页采用组件内游标增量加载。
- **与初始方案的差异**：初始方案建议基于 `pure-admin-thin` 模板删改。实现选择按相同页面清单与交互规格构建一个干净、自包含的管理台（保留参考模板的“深色侧边栏 + 顶栏 + 卡片式内容区”布局风格），原因是模板包含大量本项目不需要的示例/国际化/权限/在线资源与较重依赖，从零实现更易通过纯文本/无外链门禁、更小更可控，同时完整使用方案指定的技术栈与页面能力。
- **数据流**：`src/api/` 按资源拆分（`http.ts`、`admin.ts`、`apps.ts`、`collections.ts`、`records.ts`、`clients.ts`、`backups.ts`、`ai.ts`、`audit.ts`），统一 `ApiError` 归一化、401 跳登录、CSRF 头注入、409 携带 `current`；AI 对话通过 `apiFetchStreaming` 读取 NDJSON 事件流并实时更新过程卡片。Query key 约定 `['overview']`、`['hostedApps']`、`['collections']`、`['records', name, {q,deleted,offset,limit}]`、`['record', name, id]`、`['versions', name, id]`、`['clients']`、`['backups']`、`['settings']`；写操作成功后只失效相关 key。
- **托管应用页**：与概览快捷入口通过 `GET /api/admin/apps` 扫描 `apps_dir`（`domain/hosted_apps.py`，仅列出合法名称且包含 `index.html` 的直接子目录；支持可选 `app.json` 覆盖标题/描述并扩展分类、标签、图标、强调色、徽标、精选与排序，校验失败时回退 HTML 元数据并返回 `metadata_error`），不提供免登录入口；提供分类与标签筛选、20 色（2×10）预设强调色选择器、创建应用（上传单页 HTML / 合规 ZIP）、更新应用（`PUT /api/admin/apps/{name}`，上传新包并选择是否覆盖元数据）、重命名/删除应用与按应用在线编辑元数据（`PUT /api/admin/apps/{name}/metadata`）。
- **集合与审计**：集合管理页支持按集合导出 JSON/NDJSON 与选择文件合并导入（自动识别格式与目标集合名）；「审计日志」页（`/admin/audit`）读取 `GET /api/admin/audit` 展示操作时间线并支持集合/操作/操作者筛选与游标加载更早记录。
- **平台标识**：启动时在挂载路由前请求公开 `GET /api/branding`（`stores/branding.ts`），动态应用到登录页、侧边栏、浏览器标题与只读设置页；请求失败时回退默认 `DataRoost / 本地数据中枢`。配置修改通过 `[branding]` 并重启服务生效。
- **表单与幂等**：保存/删除/恢复前本地校验 JSON 语法；同一逻辑提交使用稳定 `mutation_id` 防重复提交，成功后重置；网络错误保留 id 供重试重放。保存/删除/恢复遇到 409 显示「记录已被其他客户端修改」并提供加载最新、diff 对比、基于最新 `rev` 重新保存（或恢复）的明确入口。
- **主题与资源**：提供三种主题模式——**浅色 / 深色 / 跟随系统**，通过顶栏主题下拉菜单切换并持久化到 `localStorage`（`dataroost.ui.theme`）；“跟随系统”监听 `prefers-color-scheme` 变化自动切换，主题实际通过 CSS 变量与 `html.dark` 生效；系统字体栈、内联 SVG 图标（`@element-plus/icons-vue`）、无在线字体/CDN/远程 source map；Vite `build.target = 'es2018'`，无 legacy 插件（如目标浏览器内核过旧可在开发期添加 `@vitejs/plugin-legacy` 重新构建，产物仍为纯文本）。
- 构建输出到 `server/dataroost/web/admin/`；`/admin/` 同源托管，后端对非文件路径做 SPA fallback 并设置 CSP；`assets/*` 带内容哈希长缓存，`index.html` 不缓存。

## 9. 同步 SDK

- 无框架 TypeScript（不依赖 Vue/Pinia/Element Plus），产物 `dataroost-sync.esm.js` 与 `dataroost-sync.iife.js`（全局 `Dataroost`，命名导出），单文件、无动态 chunk、无 source map、ES2018。
- 分层：`transport.ts`（fetch、超时、Bearer、`X-Dataroost-SDK`、幂等重试/退避、协议检查）/ `adapters/*`（原子状态读写）/ `state.ts`（状态模型、校验、键编码、canonical JSON、SHA-256）/ `engine.ts`（同步状态机、冲突副本、首次接入/重同步）/ `kv.ts`（KV 门面）/ `extension.ts`（扩展触发封装）。
- 状态修改通过客户端内两级串行队列（状态队列 + 同步队列）协调；本地编辑与同步结果处理均以“读取当前状态 → 克隆草稿 → 修改 → 原子写入适配器 → 替换内存缓存”的方式提交，适配器写入失败不会污染内存状态。
- `client.sync()` 同步全部已初始化集合（跳过未初始化集合）；`collection.sync()` 要求集合已初始化（否则 `not_initialized`）；`collection.initialize()` 幂等（已初始化时仅做一轮普通同步并返回 `alreadyInitialized: true`）。
- `createSyncedStorage`（KV 门面；`initial` 仅当本地集合为空且未初始化时写入）与 `createExtensionSync`（启动/安装/唤醒、`storage.onChanged` 防抖、`alarms`、手动 `syncNow`、并发去重、`initialSync` 可关闭）均导出供示例与真实应用使用。

## 10. 运行环境门禁落地

| 门禁 | 工具 | 实现要点 |
| --- | --- | --- |
| 源码导入白名单 | `dataroost check` 内置 `gatecheck.py` + `tools/scan_release.py` | AST 扫描所有 `.py`：仅允许 `sys.stdlib_module_names` + `starlette` + `uvicorn` + 相对导入/自身模块；禁止 `subprocess/ctypes/cffi/pty/multiprocessing`、`os.system/exec*/spawn*/popen/fork/posix_spawn*`、`from os import *`、`__import__`、`importlib.import_module`、`create_subprocess_*` |
| 发布包内容扫描 | `tools/scan_release.py` | 白名单扩展名；拒绝二进制扩展名与 magic 字节（ELF/Mach-O/PE/WASM/图片/字体/归档/PDF）、NUL 字节、非法 UTF-8、可执行权限位、符号链接、隐藏项、`node_modules`/`__pycache__`/`.venv` 等 |
| 前端产物扫描 | `tools/scan_release.py` | 扫描 `.html/.css/.js/.mjs/.cjs`：拒绝外部脚本/样式/URL 资源、`@font-face`、字体文件引用、内嵌字体、`WebAssembly`、`sourceMappingURL`、远程 `import`/`importScripts`、已知 CDN 域名；`.svg` 拒绝脚本与 CDN 域名 |
| 运行期模块追踪 | `tools/runtime_gate.py` | 启动最小 Starlette + Uvicorn 锁定配置服务并通过真实 HTTP 验证 JSON GET/POST 与静态文件；随后检查 `sys.modules`：非标准库模块必须来自 `.py` 源文件，且不得加载 `subprocess/ctypes/cffi/uvloop/httptools/websockets/wsproto/watchfiles` |
| 核心能力验证 | `tools/runtime_gate.py` | `sqlite3` WAL + `Connection.backup()`、`hashlib.scrypt`、`ssl` 可用性 |
| 发布组装 | `tools/build_release.py`（仅开发期） | 只复制白名单文本文件、统一权限 `0644/0755`、调用扫描器、生成可复现 `tar.gz` 与 `SHA256SUMS` 并解包复检 |

## 11. 已知边界与待实测项

- **环境验收**：开发环境（macOS + Python 3.12.14 + 同版本 Starlette/Uvicorn）已通过全部自动化测试、发布扫描与 `runtime_gate.py`；目标零安装 Python 3.12 环境（已预装固定版本 Starlette/Uvicorn）中的浏览器内核版本、MV3/MV2 扩展 API 与实机验收需按 `docs/runbook.md` 执行并留存报告。
- **Starlette/Uvicorn 依赖版本**：运行环境固定为 `starlette==1.10.0`、`uvicorn==0.58.0`；开发期测试与门禁均基于此版本。若在目标环境发现异常原生依赖，按门禁降级路径将 HTTP 层替换为纯标准库服务器，领域层/存储/协议/管理 API 语义/前端/SDK 不变。
- **单进程约束**：登录退避计数与同步互斥为单进程内存态；管理员会话与 CSRF Token 持久化在 SQLite（`admin_sessions`）。整体按单 worker 部署设计，不支持多 worker 横向扩展。
- **托管应用来源隔离与剩余边界**：`/apps/` 与 `/sdk/`、`/api/v1/` 及公开 `/api/branding` 托管在独立端口 `server.apps_port`（默认 8655），与主端口管理台/管理 API 不同源，且该来源不挂载 `/admin`、`/api/admin` 或 AI 路由；主端口旧 `/apps/...` 链接自动跳转。Cookie 不按端口隔离，但跨来源请求受浏览器同源策略与 CORS/CSRF 限制，托管页面无法读取管理 API 响应或携带 CSRF 执行写操作。反代/端口映射场景可配置 `server.apps_public_url` 供管理台生成正确访问地址；仍需为每个应用/扩展分配受限 Token。
- **SSE 实时通知**：当前通过主动/定时/变更触发同步，不提供 SSE（保留为后续增强，不引入 WebSocket 库）。
- **托管应用管理范围**：`/apps/` 只把一层直接子目录识别为应用（入口 `apps/<name>/index.html`，内部静态资源可任意嵌套）；除管理台「创建应用」/「更新应用」上传单页 HTML 或合规 ZIP 外，也仍可手工放入数据目录。管理台支持创建、更新、重命名与删除应用，不提供在线编辑 HTML 内容。
- **第三方扩展数据**：无法自动读取其他扩展的 `chrome.storage`，只能通过导出/导入或自行改代码接入。
