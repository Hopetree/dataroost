# DataRoost AI 助手能力清单

管理台「AI 助手」页面（`/admin/ai`）通过 OpenAI 兼容模型接口读取和操作 DataRoost 平台资源，并支持基于随包发布文档的平台知识问答；对话过程会实时展示模型分析与工具调用状态。本文按资源列出 AI 工具能力、确认规则与边界。

> **术语约定**：文档与页面中 `rev` 统一称**版本号**（记录级版本号，每次被接受的写入 +1，不是集合的 `schema_version`），`seq` 统一称**全局序号**（全局单调递增，用于同步游标、增量拉取与审计时间线）。AI 助手回答时应使用「版本号」「全局序号」，需要指代 API 字段时写作「版本号（`rev`）」「全局序号（`seq`）」；API/JSON 字段、协议参数与错误码仍保留英文名（如 `base_rev`、`rev_mismatch`、`before_seq`）。

## 1. 模型配置

- 在管理台「AI 管理 → 模型配置」页面（`/admin/ai`）配置**一个渠道**：`API Base URL`、`API Key`（可留空）、**多个模型**与**默认模型**；AI 对话抽屉内不提供模型配置入口。
- 请求地址为 `<base_url>/chat/completions`（也支持直接填写完整的 `/chat/completions` 地址）；上游需要支持 OpenAI Chat Completions 的 `tools` / `tool_calls` 工具调用格式，使用非流式 JSON 响应（管理台看到的过程由 DataRoost 根据模型轮次与工具编排实时推送，不要求上游支持流式输出）。
- 对话未指定模型时使用默认模型；也可以在对话顶部切换已配置的其他模型。
- API Key 只保存在服务端数据库 `ai_settings` 中，读取接口只返回脱敏值（如 `••••1234`）；配置文件与数据库依赖主机权限/磁盘加密保护。API Key 与对话记录明文保存在本地 SQLite 数据库及备份中，不写入日志。
- **数据外发提示**：启用并配置模型后，对话消息、对话上下文与工具返回结果（可能包含集合记录数据）会发送到你配置的 OpenAI 兼容模型服务；未配置或未使用 AI 时完全离线。AI 设置页会持续显示该提示。
- **HTTPS 证书校验**：由配置文件 `[ai]` 控制，默认 `tls_verify = false`（兼容自签内网模型，但存在中间人风险，设置页与启动日志会提示）；设为 `tls_verify = true` 使用系统 CA 严格校验，或配置 `ca_file = "/path/to/ca.pem"` 使用私有 CA（配置 `ca_file` 即启用校验）。`ca_file` 不存在/无法加载时请求返回 `ai_tls_config_error`。
- AI 模型配置本身不提供 AI 工具（不会被模型自行修改），只能通过管理台管理员会话 + CSRF 修改；`GET/PUT /api/admin/ai/settings` 额外返回 `tls:{verify,tls_verify,ca_file}` 供设置页展示。

## 2. 执行与确认机制

- **只读工具**在对话请求中直接执行，结果返回给模型用于生成回复；平台概念、配置、机制、部署、排障、接入与安全规则等问题通过只读工具 `search_platform_docs` 检索平台文档后回答，并在回复中引用文档来源与章节。
- 平台知识问答使用纯标准库内存 BM25 索引（中文二元组 + ASCII 分词），文档来自随程序发布的 `README`、`RUNBOOK`、`PROTOCOL`、`ARCHITECTURE`、`DEPLOYMENT`、`INTEGRATION_*`、`AI_CAPABILITIES`、`DEVELOPMENT` 与 `config.example.toml`；不新增数据库表或迁移，不调用外部 Embedding 服务，不访问任意用户文件。
- **写入类工具**不会立即修改平台数据：模型调用时只创建一个「待确认操作」（`ai_pending_actions`，状态 `pending`），并在回复中告知用户操作摘要；用户必须在聊天界面点击「确认执行」才会真正调用对应领域逻辑。
- 写入工具使用平台现有领域写入流程与乐观锁：记录修改/删除/恢复必须提供 `base_rev`；`base_rev` 不匹配返回 `409 rev_mismatch` 且不修改数据，待确认操作标记为 `failed`。
- 通过 AI 助手执行的写入记录 `updated_by` / `change_log.actor` 记为 `ai`，正常生成新的版本号（`rev`）/ 全局序号（`seq`）/ 版本历史，可像其他变更一样追溯与恢复。
- 待确认操作只能确认或取消一次；已处理的操作再次确认返回 `409 ai_action_not_pending`。
- **过程展示与持久化**：管理台默认调用流式接口 `/api/admin/ai/chat/stream`（NDJSON）。服务端实时推送模型分析轮次（`model_start` / `model_end`）和每个工具调用（`tool_start` / `tool_end`），包含运行中/成功/失败/待确认状态、耗时、截断后的参数与结果预览及错误信息；长耗时请求约每 10 秒发送 `heartbeat`，前端同时显示实时用时。完成后工具过程以 `tool_steps`（以及总 `duration_ms`）保存在助手消息现有 `meta_json` 中，刷新或回看历史对话仍可展开查看；不新增表结构或迁移，完整工具原始结果不落库。客户端断开连接不会中止已开始的后端执行，完成后的助手消息仍会保存。
- **一次性 Token**：`create_client` / `rotate_client` 的明文 Token 只在确认执行的 HTTP 响应中返回一次并在界面弹窗展示，不写入对话消息、不写入待确认操作结果/过程预览或日志。

## 3. 按资源划分的能力清单

| 资源 | 读取能力（只读工具） | 增删改能力（写入工具，确认后执行） | 说明与边界 |
| --- | --- | --- | --- |
| 平台概览 | `get_overview` | — | 版本、数据库/WAL 大小、集合/记录/墓碑/客户端数量、`head`、墓碑水位线、备份数量、最近备份、实例信息 |
| 平台设置 | `get_settings` | — | 只读生效配置（网络/托管应用端口/目录/限制/保留期/平台标识/AI TLS 状态）；配置修改需编辑 `config.toml` 并重启 |
| 平台知识文档 | `search_platform_docs`（`query` 最长 500 字符，`limit` 默认 5、范围 1-8） | — | 只读检索随程序发布的文档章节，返回 `{source, section, content, score}`；用于平台概念/配置/机制/部署/排障/接入/安全规则问答并引用来源；当前实时状态与生效配置需配合 `get_overview` / `get_settings` 等工具；检索不到时说明文档未覆盖 |
| 集合 | `list_collections`（含记录数、墓碑数与数据大小）、`get_collection` | `create_collection`（增）、`update_collection`（改 `schema_version`）、`delete_collection`（删除集合及其全部记录/历史/审计/关联幂等结果） | 集合名须匹配 `^[a-z0-9][a-z0-9._-]{0,63}$`；模式 `kv`/`doc` 创建后不可修改；创建已存在集合同样返回冲突；删除集合不可恢复且需管理员确认 |
| 记录 | `list_records`、`get_record`、`list_record_versions`、`get_record_version` | `put_record`（新增/修改/复活墓碑）、`delete_record`（生成墓碑）、`restore_record_version`（恢复历史版本） | 列表按最近更新倒序返回，只支持记录 ID 前缀 `q` 与墓碑筛选，**不支持按 payload 全文搜索**；`put/delete/restore` 必须携带正确 `base_rev`；payload 遵循平台 `limits.max_payload_bytes` 等 JSON 校验；删除为墓碑而非物理删除；恢复历史版本生成新 `rev` 且不能选择删除态版本 |
| 托管应用 | `list_hosted_apps`、`get_hosted_app` | `update_hosted_app_metadata` | 读取 `apps/` 下的应用展示信息；写入仅更新 `apps/<name>/app.json` 元数据（`title`/`description`/`category`/`tags`/`icon`/`accent`/`badge`/`featured`/`order`），应先读取并提交完整字段，保留已有未知字段；AI 工具不提供 HTML/ZIP 上传、HTML 编辑、重命名或删除能力（上传/更新/重命名/删除通过管理台「托管应用」页相应入口 / 管理 API） |
| 客户端 | `list_clients` | `create_client`（新增）、`update_client_expiry`（改有效期）、`rotate_client`（轮换 Token）、`revoke_client`（吊销）、`delete_client`（删除） | 只返回列表元数据，不返回 Token 明文/哈希；`create_client`/`rotate_client` 的明文 Token 仅在确认响应中一次性返回；`delete_client` 只能删除已吊销客户端（未吊销返回 `client_not_revoked`）；过期/已吊销客户端不能轮换 |
| 备份 | `list_backups` | `create_backup` | 读取备份文件名/类型/大小/时间；创建使用 SQLite 在线备份 API 并更新保留策略；备份下载通过管理台备份页/API，恢复必须停服后通过 CLI 执行，AI 不提供恢复能力 |
| 常用提示词 | `list_prompts`（可按启用状态过滤）、`get_prompt` | `create_prompt`（新增）、`update_prompt`（标题/内容/启用状态）、`delete_prompt`（删除） | 标题必填（≤80 字符、单行）、内容必填（≤32000 字符）、启用状态默认 true；写入类工具和其他资源一样先生成待确认操作，确认后执行；标题/内容校验与 AI 管理页的「常用提示词」一致 |
| AI 模型配置 | —（无 AI 工具） | —（仅管理台「模型配置」） | 单渠道、多模型、默认模型；API Key 仅返回脱敏值 |
| 对话记录 | 管理台自动加载当前对话历史（含助手过程卡片） | 管理台新建/删除对话（`POST /api/admin/ai/chat` / `/api/admin/ai/chat/stream` 自动创建、`DELETE /api/admin/ai/conversations/{id}` 级联删除） | 对话历史保存用户/助手消息文本、待确认操作与助手消息 `meta` 中的工具过程摘要 `tool_steps`（名称/摘要/状态/耗时/错误及截断参数与结果预览，单项预览约 900–1200 字符）和总 `duration_ms`；完整工具原始结果不落库，一次性 Token 不写入；删除对话会级联删除消息与待确认操作 |

## 4. 对话控制与保护限制

- 单轮工具调用最多 `6` 轮；单轮最多生成 `10` 个待确认操作。
- 单条工具结果超过 `64,000` 字符时截断后返回给模型；过程记录中的参数/结果预览进一步截断到约 900–1200 字符。
- 对话历史仅带最近 `20` 条消息、最多约 `24,000` 字符；单条用户消息上限 `32,000` 字符。
- 上游模型接口超时 `120` 秒；超时/连接失败/非 2xx/非法响应返回 `502 ai_upstream_error`（流式接口以 `error` 事件返回同样错误信息，并保留用户消息）。
- 模型配置限制：最多 `100` 个模型，模型名 1–200 字符；`default_model` 必须在模型列表中。
- 待确认操作与对话数据保存在 SQLite（schema v3 的 `ai_conversations` / `ai_messages` / `ai_pending_actions` / `ai_settings` 表），常用提示词保存在 schema v4 的 `ai_prompts` 表，备份会包含这些表；运行期不提供字段级加密，请依赖主机账户与备份访问控制。
- 平台知识问答的检索索引只存在内存中（进程启动或首次检索时构建），不修改数据库 schema，也不持久化用户提问或文档索引。

## 5. 前端展示与入口

- **全局侧边栏对话**：任意管理台页面可点击顶栏「AI 助手」按钮打开右侧抽屉进行对话，无需离开当前页面；抽屉仅保留模型选择、对话、过程展示与待确认操作，不提供模型配置入口。
- **AI 管理页面**（左侧导航「AI 管理」，`/admin/ai`）：
  - **模型配置**：单渠道、API Base URL、API Key（脱敏展示/可清除）、多模型列表与默认模型配置；页面顶部提示数据外发/存储注意事项与 HTTPS 证书校验状态；
  - **会话管理**：列表分页；支持按标题关键词（`q`）、模型、日期字段（创建/更新）、日期范围与「仅看有待确认操作」过滤；日期范围选择器提供今天/昨天/最近 7 天/最近 30 天/本月/上月快捷选项；支持表格勾选后批量删除会话以及逐条删除（级联删除消息与待确认操作）；
  - **常用提示词**：每个提示词包含必填标题、必填内容与启用状态，支持新建、编辑、删除与直接切换启用状态；AI 助手对话空状态页用分割线区分内置常用语句与常用提示词，提示词标签使用独立背景色，点击标题将提示词内容填入输入框；停用的提示词不显示在对话页。
- **执行过程卡片**：AI 回复上方通过 `AiProcessTrace.vue` 展示可折叠的模型分析与工具调用时间线；流式响应期间默认展开并实时更新（运行中旋转指示、成功/失败/待确认状态、单步与总耗时、参数/结果/错误详情），完成后保留在助手消息中可展开回看；历史消息中过程卡片默认折叠并显示工具数量、失败/待确认数量与总耗时。
- AI 助手消息气泡使用前端安全 Markdown 渲染（`frontend/admin/src/utils/markdown.ts` + `AiMarkdown.vue`），仅解析为受控 Vue 节点，不使用 `v-html`：

- 支持标题、段落/换行、有序/无序与嵌套列表、引用、代码块、行内代码、表格、粗体/斜体/删除线、`http(s)` 安全链接；
- 原始 HTML（如 `<script>`）按纯文本显示，不执行；图片 Markdown 语法不渲染为图片/外链，避免触发远程请求；
- 链接只允许绝对 `http://` / `https://` 地址，新窗口打开并带 `noopener noreferrer`；
- 不引入额外前端/后端依赖，不改变发布门禁与 CSP。

## 6. 管理 API 摘要

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/admin/ai/settings` | 读取脱敏后的模型配置与 TLS 状态（`settings` + `tls:{verify,tls_verify,ca_file}`） |
| `PUT` | `/api/admin/ai/settings` | 保存模型配置（需 CSRF）：`{base_url, models, default_model, api_key?}`；`api_key` 缺省保持原值、空字符串清除；返回脱敏配置与 `tls` 状态 |
| `GET` | `/api/admin/ai/conversations` | 对话列表与分页：`page`(默认 1) / `page_size`(默认 20，最大 100) / `q`(标题关键词) / `model` / `date_field=created\|updated` / `date_from` / `date_to`(日期或 ISO 时间，含边界) / `pending=true\|false`；返回 `{conversations, total, page, page_size, pages, models}`，每条含 `message_count`、`pending_count` |
| `GET` | `/api/admin/ai/conversations/{id}` | 对话详情：消息与待确认操作列表 |
| `DELETE` | `/api/admin/ai/conversations/{id}` | 删除对话及级联数据（需 CSRF） |
| `POST` | `/api/admin/ai/conversations/batch-delete` | 批量删除会话（需 CSRF）：`{ids:[...]}`（非空、最多 200 个、自动去重），返回 `{ok:true, deleted}`；级联删除消息与待确认操作 |
| `POST` | `/api/admin/ai/chat` | 发送消息：`{message, conversation_id?, model?}`（需 CSRF），返回对话/用户消息/助手消息/新建待确认操作；非流式兼容接口 |
| `POST` | `/api/admin/ai/chat/stream` | 流式发送消息（需 CSRF，管理台默认使用）：返回 `application/x-ndjson` 事件流（`started`、`model_start`/`model_end`、`tool_start`/`tool_end`、`heartbeat`、`done`、`error`），最终 `done.result` 与 `/chat` 返回一致 |
| `POST` | `/api/admin/ai/actions/{id}/confirm` | 确认执行待确认操作（需 CSRF），返回操作结果；创建/轮换客户端时额外返回一次性 `token` |
| `POST` | `/api/admin/ai/actions/{id}/cancel` | 取消待确认操作（需 CSRF） |
| `GET` | `/api/admin/ai/prompts` | 常用提示词列表（`enabled=true\|false` 可选过滤），按创建时间升序 |
| `POST` | `/api/admin/ai/prompts` | 新建常用提示词（需 CSRF）：`{title, content, enabled?}`；返回 201 `{prompt}` |
| `PATCH` | `/api/admin/ai/prompts/{id}` | 更新提示词部分字段（需 CSRF）：`title`/`content`/`enabled` |
| `DELETE` | `/api/admin/ai/prompts/{id}` | 删除常用提示词（需 CSRF） |

详细请求/响应字段与错误码见 `docs/protocol.md`（发布包内为 `PROTOCOL.md`）。
