# Changelog

本项目的所有重要变更都会记录在此文件中。

格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.6.1] - 2027-01-01

### Changed

- 明确并统一核心术语：记录级 `rev` 的中文名为「版本号」，全局递增的 `seq` 的中文名为「全局序号」，集合 `schema_version` 保持页面显示「schema 版本」。README、协议、架构、运维、AI 能力文档与 AI 系统提示均写明术语约定；管理台记录列表、记录详情、版本历史、审计日志、冲突提示与操作反馈统一显示中文术语，API/JSON 字段与错误码保持不变。
- 全面核对并修正文档与实际实现的一致性：补充托管应用来源公开 `/api/branding`、修正超长 KV 键 `h_` 记录 ID 长度说明（45 字节）、冲突矩阵章节引用、审计日志页数据加载方式、发布包文档清单、`check` 检查项、应用生命周期与单 HTML 示例路径/端口；精简重复表述并拆分过长段落以便 AI 检索。
- `tools/build_release.py` 构建成功后自动清理 `dist/` 中的历史版本，只保留当前版本与紧邻的上一个版本（目录与 `.tar.gz`）；`SHA256SUMS` 仅对应当前版本归档，后续发布统一沿用该保留策略。

### Fixed

- 修复「新建记录」弹窗中 JSON 编辑器在 Element Plus 弹性表单项内宽度塌缩的问题，编辑区现占满弹窗宽度。
- 修复审计日志筛选栏缺少内边距与分隔线、操作者输入框占位文案被截断的问题，并优化小屏换行布局。

## [0.6.0] - 2026-12-31

### Added

- 集合级数据导出与合并导入：新增 `GET /api/admin/collections/{name}/export?format=json|ndjson`（下载包含集合元数据与存活记录的文件，按记录 ID 排序，不含墓碑）与 `POST /api/admin/collections/{name}/import?format=json|ndjson&create=true|false`（管理员会话 + CSRF，合并导入：新 ID 创建、已存在不同载荷生成新版本、相同规范化载荷跳过、墓碑复活，写入者记为 `import`，不删除导入文件中未出现的记录；写入前完整解析与校验，支持自动创建集合并校验模式一致）；新增 `limits.max_import_bytes`（默认 50 MiB，同时校验 `Content-Length` 与实际读取字节）。管理台集合管理页新增「导出 JSON / 导出 NDJSON」与「导入集合」弹窗（自动识别格式与目标集合名、选择是否自动创建集合、展示新增/更新/未变统计）。
- 托管应用重命名与删除：新增 `POST /api/admin/apps/{name}/rename`（同目录原子重命名，保留全部文件与元数据，校验目标目录不存在与名称合法）与 `DELETE /api/admin/apps/{name}`（永久删除合法应用目录），均需管理员会话 + CSRF；管理台应用卡片新增「重命名」「删除」按钮、重命名弹窗与删除确认。
- 审计日志时间线：新增只读接口 `GET /api/admin/audit`（支持 `limit`、`before_seq` 游标分页与 `collection`/`op`/`actor` 精确筛选，按 `seq` 倒序返回 `change_log` 记录）；管理台新增「审计日志」导航页（`/admin/audit`），展示时间、seq、操作、集合、记录 ID、rev 与操作者，支持筛选和加载更早记录，并可跳转到记录详情。
- 只读设置页补充托管应用来源端口、AI 上游 HTTPS 校验状态与集合导入上限展示。

### Changed

- 更新协议、架构、运维、开发与安全文档：补充集合导出/导入格式与合并语义、托管应用删除/重命名、审计日志接口与页面、`limits.max_import_bytes` 配置及新增测试覆盖；AI 能力文档同步托管应用管理入口范围说明。
- 集合管理表在新增「导出」操作后重新调整列宽，保持整表无横向滚动且不截断列内容。

## [0.5.0] - 2026-12-31

### Added

- 托管应用改为独立来源端口托管，消除同源管理员凭据暴露风险：新增配置 `server.apps_port`（默认 `server.port + 1`，即 8655）与可选 `server.apps_public_url`；独立来源只挂载 `/apps/*`、`/sdk/*` 与同源 `/api/v1/*`，不挂载管理台、管理 API 或 AI API；主端口旧 `/apps/...` 链接自动 302 跳转到托管应用来源。管理台「托管应用」接口返回 `apps_origin`，托管应用卡片与概览快捷入口/复制链接均指向独立来源；Docker Compose 同步映射 8654/8655 两个端口。
- 新增 AI 上游 HTTPS 证书校验配置 `[ai] tls_verify`（默认 `false`，兼容自签内网模型）与 `ai.ca_file`（指定私有 CA 时自动启用校验）；`GET/PUT /api/admin/ai/settings` 返回 `tls` 状态，管理台 AI 设置页展示 HTTPS 校验状态、风险提示与 AI 数据外发/明文存储提示，启动日志记录 TLS 状态并在已配置 HTTPS 上游但未开启校验时输出 WARNING。
- 发布归档同步生成 `SHA256SUMS` 校验文件并在 GitHub Release 中上传；新增 `.github/dependabot.yml`（GitHub Actions、pip、前端 npm 与 Docker 生态）；GitHub Actions 全部固定到 commit SHA。
- 同步 SDK SHA-256 测试新增 FIPS 180-4 / NIST 固定测试向量（空串、`abc`、448/896 位消息与 1,000,000 个 `a`）。

### Changed

- 修正“零安装”文档口径：README、架构与运维文档明确目标 Python 3.12 环境需预装 `starlette==1.10.0` 与 `uvicorn==0.58.0`（发布包不包含依赖包，无需安装 DataRoost 自身）；文档补充 `SHA256SUMS` 校验与两个端口的配置/部署/排障说明。
- 管理台托管应用页说明来源隔离；README 与 AI 功能文档新增 AI 数据外发提示（对话内容与工具结果会发送到配置的模型服务，未配置/未使用时不外发）；`SECURITY.md` 支持版本更新为 `0.5.x` 并补充来源隔离、AI TLS 与发布校验和说明。

### Fixed

- 同步批量 `process_batch` 改为捕获全部 `sqlite3.Error`：`OperationalError` 仍按数据库暂时不可用返回 `internal_error, retryable=true`，其他数据库错误返回 `internal_error, retryable=false`（不再冒泡为整批 500），日志补充 `error_type`。
- AI 流式接口不再从工作线程直接修改 ASGI `request.state`：错误码通过 NDJSON `error` 事件回到事件循环后统一写入请求状态与请求日志。
- 托管应用测试、SDK 集成测试与 Playwright E2E 适配独立来源端口，补充主端口跳转、独立来源不挂载管理/AI 路由、AI TLS 配置模式与 CA 错误、非 Operational 数据库错误等回归测试。

## [0.4.0] - 2026-12-29

### Added

- 托管应用支持更新已存在应用：新增 `PUT /api/admin/apps/{name}`（管理员会话 + CSRF，查询参数 `filename` 与 `overwrite_metadata`，文件原始字节请求体沿用 `limits.max_app_upload_bytes` 独立上限），与管理台应用卡片「更新应用」入口；支持重新上传单页面 HTML（`.html`/`.htm`）或合规 ZIP 包，复用与创建应用一致的校验规则和原子替换流程（先校验 `.upload-*` 临时目录，再备份旧目录并整体替换 `apps/<name>/`，失败自动恢复旧目录，启动时清理或恢复遗留 `.replace-*` 备份）；更新时可通过「覆盖现有元数据」复选框选择保留现有 `app.json` 或使用上传包中的元数据（上传包不含 `app.json` 时移除旧元数据并回退到新 HTML 标题/描述）。

### Fixed

- 修复管理台「客户端」列表「集合范围」列长集合名被截断的问题：加宽该列至 200px，允许集合标签在列内换行完整显示（`white-space: normal` + `overflow-wrap: anywhere`），并保留完整名称 title 提示；同时将「名称」列最小宽度由 140px 加宽到 240px，减少客户端名称折行并支持超长名称换行。
- 提升 AI 助手历史对话侧栏跨浏览器兼容性：为对话标题、模型与时间等字段补充 `min-width: 0`、`max-width: 100%`、块级宽度、按钮 `appearance` 重置与侧栏横向溢出隐藏，确保在 Chrome / Firefox / Safari 等浏览器中长标题、长模型名和时间都能稳定省略而不撑破侧栏。
- 修复「概览 → 运行时长」在系统睡眠/挂起后小于「当前时间 - 启动时间」的问题：运行时长改为按 `started_at` 与当前 UTC 时间的墙钟差计算（与界面显示的启动时间一致，包含系统睡眠时间），不再使用在 macOS 睡眠期间会暂停的 `time.monotonic()`。

## [0.3.1] - 2026-12-27

### Changed

- 文档：`docs/integration-extension.md` 与 `docs/integration-html.md` 新增「同步状态信息展示参考」章节，统一服务地址/站点权限或访问方式、集合、同步状态与初始化、最近同步、定时同步、本地队列、最近同步结果、本地记录/墓碑及更新时间等字段的概念、意义、数据来源与展示原则。

## [0.3.0] - 2026-12-27

### Added

- 日志与可观测性增强：请求日志新增 `remote`（来源 IP）与 `error_code` 字段，5xx 统一以 `ERROR` 级别记录并输出错误码/消息/截断详情；未处理异常保留完整 traceback，500 响应补齐 `X-Request-ID` 与安全响应头；新增 AI 对话完成摘要、工具调用失败、流式接口失败、AI 待确认操作执行/取消日志；同步批量写入数据库异常、维护自动备份失败、托管应用/知识文档/备份清理异常、启动迁移与关闭、管理台登录限流/成功/登出均记录可排查上下文（日志仍不包含 Token、密码、Cookie、API Key、请求体、对话内容与工具参数/结果原文）。
- AI 助手新增执行过程实时展示与流式对话：新增 `POST /api/admin/ai/chat/stream`（管理员会话 + CSRF，`application/x-ndjson` 流，支持 `started`、`model_start`/`model_end`、`tool_start`/`tool_end`、`heartbeat`、`done`、`error` 事件，开流前完成参数/配置/模型/对话校验）；管理台通过新增 `AiProcessTrace.vue` 实时展示模型分析轮次与每次工具调用（运行中/成功/失败/待确认、单步与总耗时、截断参数与结果/错误详情），长耗时显示实时用时与服务端约 10 秒心跳；助手消息完成后将 `tool_steps` 与 `duration_ms` 写入现有 `ai_messages.meta_json`，刷新/回看历史仍可展开查看；不新增数据库表或迁移，完整工具原始结果与一次性 Token 不落库，原 `POST /api/admin/ai/chat` 非流式接口保持兼容。
- AI 助手新增平台知识问答能力：新增只读工具 `search_platform_docs`，对随程序发布的平台文档进行章节切分与纯标准库内存 BM25 检索（中文二元组 + ASCII 分词，标题加权），回答平台概念、配置、机制、部署、排障、接入与安全规则问题并引用来源；与现有实时工具（`get_settings` / `get_overview` 等）协同；不新增数据库表/迁移、不引入第三方依赖或外部 Embedding；发布包同步附带 `ARCHITECTURE.md` 与 `DEVELOPMENT.md`，Docker 镜像同步复制文档目录。
- 管理台新增修改管理员密码功能：顶部管理员菜单提供「修改密码」弹窗（当前密码 + 新密码 + 确认，8-1024 字符、不得与当前密码相同）；新增 `POST /api/admin/password`（管理员会话 + CSRF），修改成功后保留当前会话并使其全部其他管理会话失效；登录页新增「忘记密码？」CLI 重置命令提示与复制按钮。
- 托管应用新增创建/上传能力：管理台「托管应用」页提供「创建应用」，并通过 `POST /api/admin/apps` 上传单页面 HTML（保存为 `index.html`）或合规 ZIP 包（根目录/唯一顶层目录 `index.html`、静态资源扩展名白名单、路径穿越/隐藏项/符号链接/加密/压缩方式/大小与数量限制、`app.json` 校验、应用目录内隐藏临时目录 `.upload-*` 原子落盘与异常退出遗留目录启动清理；已存在返回 409 `app_exists`）。
- 新增 `dataroost vacuum` 压缩命令：停止服务后执行 SQLite `VACUUM` 回收删除/清理产生的空闲页，输出压缩前后文件大小、页数与空闲页；RUNBOOK/部署文档补充数据库体积构成说明与 systemd / Docker Compose 压缩操作示例。
- 集合列表新增「数据大小」展示：管理接口返回 `data_bytes`（存活记录 JSON 字节数）、`history_bytes`（版本历史 JSON 字节数）与 `size_bytes`（两者之和），列表悬停可查看当前数据与历史版本的大小拆分。
- 浏览器扩展示例（`single-extension`）新增 DOC 集合同步与文档数据管理：可配置 KV / DOC 两个集合，管理页支持 JSON 文档的写入、查看与删除，每次同步自动更新 DOC 状态文档 `extension-status`（含触发方式、同步次数、定时时间与最近同步时间），显示页同时展示 KV 与 DOC 数据。
- 集合管理支持删除集合：管理台集合列表与 `DELETE /api/admin/collections/{name}` 可永久删除集合及其记录、墓碑、版本历史、审计日志与关联幂等记录，清理客户端白名单授权，并使已有客户端的旧游标触发全量重同步；AI 助手新增需确认的 `delete_collection` 工具。

### Changed

- 新增独立配置 `limits.max_app_upload_bytes`（默认 50 MiB）用于托管应用上传，不再受 `limits.max_request_bytes`（4 MiB）限制；ZIP 合规上限放宽为最多 1000 个文件、单文件 64 MiB、解压总计 128 MiB，支持上传 22.5 MiB 等较大单页应用或 ZIP 包。
- 优化托管应用卡片内部排版：固定标题/地址、两行描述、单行分类标签与底部操作区高度；超长标题、地址、徽标与标签省略显示并支持悬停查看，标签最多展示 5 个并折叠剩余数量（分类标签区固定单行展示），操作按钮固定三等分不再换行。
- 移除托管应用页顶部的「生成元数据」弹窗与下载功能，仅保留每个应用卡片内的「编辑元数据」直接保存 `app.json`。
- 管理台记录列表与 AI `list_records` 改为按最近更新倒序展示（`updated_at DESC, seq DESC, id ASC`）。
- 恢复数据保留默认值为初始配置：`versions_per_record` 100、`version_retention_days` 180、`tombstone_retention_days` 90、`mutation_retention_days` 180、`change_log_retention_days` 30、`backup_keep` 14；维护任务间隔保持 24 小时。

## [0.2.0] - 2026-12-26

### Added

- **AI 助手**：管理台新增「AI 助手」页面（`/admin/ai`），支持在管理台配置单个 OpenAI 兼容模型渠道、多个模型与默认模型（API Key 仅返回脱敏值，HTTPS 上游不校验证书）；对话通过工具调用读取和操作平台资源，支持概览、只读设置、集合（查询/创建/更新 schema_version）、记录（查询/写入/墓碑删除/版本历史恢复）、托管应用元数据、客户端 Token（列表/创建/有效期/轮换/吊销/删除，一次性 Token 仅在确认响应返回）与备份（列表/创建）。
- **待确认写入机制**：AI 的写入类工具不直接执行，生成 `ai_pending_actions` 待确认操作，需管理员在界面确认后执行；记录类写入携带 `base_rev` 乐观锁校验，失败返回冲突并标记操作失败；写入者记为 `ai`。
- **AI 数据表与接口**：schema v3 新增 `0003_ai.sql`（`ai_settings`、`ai_conversations`、`ai_messages`、`ai_pending_actions`）；管理 API 新增 `/api/admin/ai/settings`、`/api/admin/ai/conversations`、`/api/admin/ai/chat`、`/api/admin/ai/actions/{id}/confirm|cancel`。
- **文档**：新增 `docs/ai-capabilities.md`（发布包内 `AI_CAPABILITIES.md`），按资源列出 AI 的读写能力、确认规则与边界。
- **AI 消息安全 Markdown 渲染**：管理台 AI 助手消息气泡支持标题、列表、代码块、行内代码、引用、表格、粗体/斜体/删除线与安全链接；解析为 Vue 节点而非 `v-html`，原始 HTML 与图片语法按纯文本展示，链接仅允许绝对 `http(s)` 地址。

### Changed

- 默认限制翻倍：`limits.max_payload_bytes` 由 256 KiB 调整为 512 KiB（524288），`limits.max_request_bytes` 由 2 MiB 调整为 4 MiB（4194304）。
- 数据保留默认值调小：`versions_per_record` 100→10、`version_retention_days` 180→30、`tombstone_retention_days` 90→15、`mutation_retention_days` 180→30、`change_log_retention_days` 30→14、`backup_keep` 14→7；维护任务间隔保持 24 小时。
- AI 助手输入框快捷键调整为 `Enter` 直接发送、`Shift + Enter` 换行（兼容输入法组合输入状态）。
- 新增「AI 管理」页面（`/admin/ai`）：集中配置模型渠道，并提供会话管理（标题关键词、模型、创建/更新日期范围含快捷今天/昨天/最近 7 天/最近 30 天/本月/上月、仅看有待确认操作、分页与批量/单条删除）；AI 对话抽屉不再提供模型配置按钮。
- 新增「常用提示词」管理（schema v4 `0004_ai_prompts.sql`，`/api/admin/ai/prompts` 增删改查）：提示词必填标题、内容并支持启用状态；AI 助手空状态页使用分割线区分内置常用语句与常用提示词，提示词标签使用独立背景色，点击标题将内容填充到输入框；AI 工具也支持常用提示词的查询与增删改（写入类需确认）。
- AI 助手用户消息不再显示模型名称（仅助手回复展示所用模型）。
- AI 助手回复消息下方新增一键复制按钮，点击复制回复原文并给出成功提示。
- AI 助手新增全局入口：顶栏「AI 助手」按钮可在任意管理台页面打开右侧对话抽屉（复用模型配置、会话、待确认操作与 Token 弹窗），独立页面 `/admin/ai` 保留；左侧导航不显示 AI 助手菜单。

## [0.1.1] - 2026-12-26

### Added

- **部署模板**：新增 `Dockerfile`、`.dockerignore`、`docker-compose.yml`、`deploy/docker/config/config.toml.example`（Python 3.12 slim、非 root 用户 UID 10001、配置只读挂载、数据卷 `dataroost-data`、内置 `/api/v1/health` 健康检查与容器加固项）；新增 systemd 系统服务单元 `deploy/systemd/dataroost.service` 与配置模板 `deploy/systemd/config.example.toml`（专用 `dataroost` 用户、`StateDirectory`/`ConfigurationDirectory`、`ProtectSystem=strict` 等加固）；新增 `docs/deployment.md`（发布包内 `DEPLOYMENT.md`），发布包同步附带 `deploy/systemd/`。

### Changed

- 管理台侧边栏、页面标题与文档中的「客户端与 Token」统一更名为「客户端」。
- GitHub Actions 新增 `release` job：仅在推送 `v*` tag 时运行（需全部测试通过），重新构建管理台与 SDK、执行发布包构建与扫描，将整个 `dist/` 上传为 `dataroost-release-<tag>` artifact，并创建/更新 GitHub Release、上传 `dataroost-<version>.tar.gz` 资产。
- 文档统一使用「零安装 Python 3.12 环境」表述，不再限定特定操作系统发行版。

## [0.1.0] - 2026-12-25

首个公开版本：本地 JSON 数据同步服务 + 管理台 + 无框架同步 SDK + 运行环境门禁。

### Added

- **品牌名称**：平台展示名称统一为 **DataRoost**（内部命令 `dataroost`、Python 包名、路径、storage key、Token 前缀与备份文件名保持小写兼容）。
- **客户端 Token 有效期与删除**：`clients.expires_at`（schema `0002_client_expiry.sql`）；创建/CLI 支持设置有效期（`expires_at` / `--expires-in-days`），管理台支持预设或自定义到期时间并在列表中修改；过期 Token 返回 401、不可轮换、可在调整有效期后恢复使用；已吊销客户端支持永久删除（`DELETE /api/admin/clients/{id}`，未吊销 409）；概览活跃数排除过期客户端；客户端列表展示状态（正常/已过期/已吊销）与有效期。
- **可配置平台标识**：新增 `[branding]` 配置段（`name` ≤ 32 字符、`description` ≤ 80 字符，默认 `DataRoost` / `本地数据中枢`），管理台登录页、侧边栏、浏览器标题与只读设置页同步展示；新增公开只读接口 `GET /api/branding`，`/api/admin/settings` 增加 `branding` 字段。
- **后端服务（纯 Python：标准库 + starlette 1.10 + uvicorn 0.58）**
  - CLI：`init`（`--password-stdin` / `--reset-password`）、`serve`（`--host` / `--port`）、`backup`、`restore`（`--yes`）、`check`、`create-token`（支持 `--expires-in-days`）、`version`；全局 `--config` / `--data-dir`。
  - 严格 TOML 配置校验（未知配置项拒绝、CORS 拒绝 `*`、TLS 证书/私钥成对校验、保留期约束、`[branding]` 名称/描述长度与控制字符校验等）。
  - SQLite WAL 单文件存储、`PRAGMA user_version` 迁移（`0001_init.sql` + `0002_client_expiry.sql`）、迁移前自动 `pre-migrate-*` 备份、`Connection.backup()` 一致性备份、`pre-restore-*` 安全副本、WAL/SHM 清理。
  - 集合（`kv` / `doc`，模式不可变）、记录、版本历史、墓碑、全局 `seq`、`record_versions`、幂等 `mutations`、客户端 Token（SHA-256 存储、`expires_at` 可选有效期）、scrypt 管理员密码、管理会话。
  - 同步协议 `/api/v1`：`health`、`meta`、`collections`、`PUT collections/{name}`、`changes`（固定 `until` 分页、`resync_required` 水位线）、`batch`（逐条独立事务、六种状态、冲突矩阵、幂等重放、校验错误逐条返回）。
  - 公开与托管接口：`GET /api/branding`；`GET /api/admin/apps` 与 `PUT /api/admin/apps/{name}/metadata`（元数据校验、原子写入 `app.json`、保留未知字段）。
  - 管理 API `/api/admin`：未初始化 503 拦截、登录失败退避（5 次 / 30 秒）、会话 Cookie + CSRF、概览、集合、记录列表/详情/编辑/删除/版本/恢复、客户端 Token 创建/有效期修改/轮换/吊销/删除、备份列表/创建/下载、只读设置（含 `branding`）。
  - 安全中间件：TrustedHost、可选同步 API CORS、安全响应头、管理台 CSP、请求体大小双重检查（Content-Length + 实际读取）、请求 ID 与日志、静态资源与 `/apps/` 托管（路径穿越防护）。
  - 进程内维护任务：版本/墓碑/审计/幂等/会话清理（墓碑水位线）、24h 自动备份检查与备份轮转；RotatingFileHandler 日志（5 MiB × 5）。
  - 领域读请求/写请求全部通过 `run_in_threadpool` 执行；Uvicorn 纯运行时锁定（`asyncio` + `h11` + `ws=none` + 单 worker）。
- **管理台（`frontend/admin/`，Vue 3 + TypeScript + Vite + Element Plus + Pinia + Vue Router + TanStack Query + CodeMirror 6）**
  - 登录/未初始化提示（平台标识来自 `/api/branding`）、概览（含托管应用快捷入口）、集合管理、记录列表（URL query 同步筛选/分页）、记录详情（JSON 编辑、本地校验、稳定 `mutation_id`、409 冲突面板、diff、删除确认、墓碑恢复）、版本历史（分页、并排 diff、单版本查看、恢复）、客户端与 Token（一次性明文展示/复制、有效期预设/自定义与修改、过期状态展示、轮换/吊销/删除已吊销客户端、集合白名单）、备份（列表/创建/下载/恢复 CLI 提示）、只读设置（平台标识表格与网络/目录/限制/保留期配置）。
  - 三种主题模式（浅色 / 深色 / 跟随系统，监听 `prefers-color-scheme` 并持久化偏好）、系统字体、内联 SVG 图标、无外部资源；构建产物输出到 `server/dataroost/web/admin/`。
  - 托管应用导航：侧边栏「托管应用」页与概览快捷入口自动列出 `apps/` 下包含 `index.html` 的合法应用（解析 `<title>` 与 `<meta name="description">`），支持搜索、复制地址与新标签页打开；对应 `GET /api/admin/apps`，仅管理台登录可见。
  - 托管应用元数据 `app.json`：支持 `title` / `description` / `category` / `tags` / `icon` / `accent` / `badge` / `featured` / `order`；前后端展示相应增强（分类与标签筛选、彩色图标与强调色卡片、精选标记、徽标、自定义排序），非法或部分非法字段回退并展示 `metadata_error` 提示；概览快捷入口同步展示图标、分类、精选与徽标；「托管应用」页提供「生成元数据」弹窗表单（含 JSON 实时预览、标签/排序校验、强调色颜色选择器：20 个预设颜色 2×10 排列、自定义取色与恢复自动），可一键下载 `app.json`；每个应用卡片支持「编辑元数据」预填并保存（`PUT /api/admin/apps/{name}/metadata`，原子写入 `apps/<name>/app.json`，保留已有未知字段）。
- **同步 SDK（`frontend/sync-sdk/`，无框架 TypeScript，ESM + IIFE）**
  - `createClient`、`collection`（`initialize` / `sync` / `put` / `delete` / `get` / `list` / `stats` / `subscribe`）、`sync()` 多集合同步、冲突副本、首次接入策略（`merge` / `server-wins` / `strategy_required`）、`resync_required` 完整重同步、幂等传输重试与退避、协议版本检查、`X-Dataroost-SDK` 头。
  - 适配器：IndexedDB（单事务四对象仓库）、localStorage（单 key）、`chrome.storage.local`（单保留 key，callback/promise 双兼容）、memory；`createSyncedStorage` KV 门面（短 key `k_+base64url`、超长 key `h_+sha256` 透明编码）；`createExtensionSync` 扩展触发封装（安装/启动、`storage.onChanged` 防抖、`alarms`、手动同步、并发去重）。
- **对接文档**
  - `docs/integration-extension.md`（发布包 `INTEGRATION_EXTENSION.md`）：浏览器扩展对接指南（服务端准备、manifest/权限、SDK 打包、Service Worker 接入、KV/doc 用法、定时同步、首次接入策略、错误处理与验证清单）。
  - `docs/integration-html.md`（发布包 `INTEGRATION_HTML.md`）：单 HTML 应用对接指南（`/apps/` 同源托管与自有来源 CORS、SDK 引入、IndexedDB 适配器、KV/doc 用法、首次接入策略、本地优先同步、验证清单与安全边界）。
- **示例**
  - `frontend/examples/single-html/index.html`：Roost Todo 单 HTML 待办应用（IndexedDB、离线队列、首次接入策略选择、冲突提示、自动/手动同步）。
  - `frontend/examples/single-extension/`：唯一的 MV3 浏览器扩展示例（弹出显示页 + 管理页：全部配置、初始化策略、定时同步间隔、KV 数据管理；`chrome.alarms` 定时同步并维护 `syncCount` / `lastTimerTick` 心跳，用于验证定时同步）。
- **门禁与发布工具**
  - `tools/scan_release.py`：发布目录白名单文本扩展名、二进制 magic/NUL/UTF-8、可执行位/符号链接/隐藏项、Python AST 导入与禁用调用扫描、前端外部资源/字体/WASM/source map 扫描。
  - `tools/runtime_gate.py`：Python 版本、发布树扫描、SQLite WAL + backup、scrypt、ssl、最小 Starlette + Uvicorn 锁定服务 HTTP 实测、运行期模块追踪（非标准库模块必须来自 `.py`，禁止加速器/原生模块）、可写报告。
  - `tools/build_release.py`：组装纯文本发布目录、权限归一、自动扫描、生成可复现 `.tar.gz` 并解包复检。
- **测试与工程化**
  - pytest：配置（含 branding）、JSON 校验、冲突矩阵全表、同步 API（含过期 Token）、管理 API（含托管应用扫描/元数据编辑、Token 有效期/修改/删除、品牌接口与设置）、存储/备份/迁移（0001→0002）、维护清理、随机多客户端模型收敛、CLI（含 `create-token --expires-in-days`）、门禁与发布扫描。
  - Vitest：管理台工具/HTTP 层/资源 API（含 apps/clients 新接口）/会话、平台标识与 UI store；SDK 适配器、状态与 SHA-256、扩展封装、真实后端集成测试（冲突、首次接入、幂等丢响应、离线、失败 mutation、重同步、IndexedDB/localStorage 持久化）。
  - Playwright E2E：真实后端 + 构建后管理台 + 托管单 HTML 示例，覆盖登录/主题、概览、托管应用菜单与搜索、元数据生成器（20 色 2×10 色板与 JSON 下载）与在线编辑保存、集合/记录/冲突/版本恢复/墓碑、Token 有效期/修改/轮换/吊销/删除、备份下载、只读设置与示例应用的离线队列与冲突副本。
  - 开源工程文件：README、CONTRIBUTING、SECURITY、CODE_OF_CONDUCT、CHANGELOG、MIT LICENSE、Issue/PR 模板、GitHub Actions CI、示例配置。

### Known limitations

- 目标零安装 Python 3.12 环境验收与浏览器/扩展 API 实测需按 `docs/runbook.md` 执行并留存报告（开发环境已通过全部自动化测试、发布扫描与 `runtime_gate.py`）。
- 单进程单用户模型；不提供在线恢复、多租户/RBAC、大文件、CRDT、全文检索、运行期加密。
- 管理台与 `/apps/` 同源，`/apps/` 仅应放置可信自有 HTML 应用。
- 托管应用仅识别 `apps/` 下一层目录（入口 `apps/<name>/index.html`，内部静态资源可多层）；HTML 文件仍需手工放入数据目录，管理台只提供元数据查看/生成/在线编辑，不提供 HTML 上传或文件删除。
- 未提供 SSE 实时推送（第一版使用主动/定时/变更触发同步）；备份恢复仅支持停服后 CLI 执行。

[Unreleased]: https://github.com/Hopetree/dataroost/compare/v0.6.1...HEAD
[0.6.1]: https://github.com/Hopetree/dataroost/releases/tag/v0.6.1
[0.6.0]: https://github.com/Hopetree/dataroost/releases/tag/v0.6.0
[0.5.0]: https://github.com/Hopetree/dataroost/releases/tag/v0.5.0
[0.4.0]: https://github.com/Hopetree/dataroost/releases/tag/v0.4.0
[0.3.1]: https://github.com/Hopetree/dataroost/releases/tag/v0.3.1
[0.3.0]: https://github.com/Hopetree/dataroost/releases/tag/v0.3.0
[0.2.0]: https://github.com/Hopetree/dataroost/releases/tag/v0.2.0
[0.1.1]: https://github.com/Hopetree/dataroost/releases/tag/v0.1.1
[0.1.0]: https://github.com/Hopetree/dataroost/releases/tag/v0.1.0
