# 开发指南

## 1. 环境准备

- Python 3.12（与目标运行环境一致；需预装 `starlette==1.10.0`、`uvicorn==0.58.0`；`.venv` 推荐）
- Node.js 20+ 与 pnpm（仅用于构建/测试管理台与 SDK）

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install "starlette==1.10.0" "uvicorn==0.58.0" pytest httpx
# 或者（与运行环境完全一致的固定版本 + dev extra）：
# .venv/bin/python -m pip install -e ".[dev]"

# 前端与 SDK 依赖
cd frontend/admin && pnpm install --frozen-lockfile && cd ../..
cd frontend/sync-sdk && pnpm install --frozen-lockfile && cd ../..
```

> pnpm 10+ 默认阻止依赖构建脚本；本仓库两个前端的 `pnpm-workspace.yaml` 已显式允许 `esbuild`（以及管理台的 `vue-demi`）构建脚本。首次安装如提示 `ERR_PNPM_IGNORED_BUILDS`，执行一次 `pnpm approve-builds --all` 即可。

## 2. 常用命令

```bash
# 后端测试（PYTHONPATH 让 tests 导入 server/dataroost）
PYTHONPATH=server .venv/bin/python -m pytest -q

# 只跑门禁/发布相关测试
PYTHONPATH=server .venv/bin/python -m pytest tests/test_gates.py tests/test_cli.py -q

# 本地开发服务器
PYTHONPATH=server .venv/bin/python -B -m dataroost --data-dir ./data init
PYTHONPATH=server .venv/bin/python -B -m dataroost --data-dir ./data check
PYTHONPATH=server .venv/bin/python -B -m dataroost --data-dir ./data serve

# 管理台
cd frontend/admin
pnpm run dev        # http://localhost:5173/admin/，/api 代理到 http://127.0.0.1:8654
pnpm run typecheck
pnpm test           # Vitest
pnpm run build      # 输出到 server/dataroost/web/admin
# Playwright E2E（真实后端 + 构建后管理台 + 单 HTML 示例；使用已安装 Chrome 或先 pnpm exec playwright install chromium）
PLAYWRIGHT_CHANNEL=chrome pnpm run test:e2e

# 同步 SDK
cd frontend/sync-sdk
pnpm run typecheck
pnpm test           # Vitest；tests/integration.spec.ts 会启动真实 Python 后端
pnpm run build      # 输出 server/dataroost/web/sdk/dataroost-sync.{esm,iife}.js

# 一键构建管理台 + SDK 并刷新扩展示例 vendor
./scripts/build_frontend.sh

# 一键运行全部测试（默认不含 E2E；RUN_E2E=1 时包含 Playwright E2E）
./scripts/test_all.sh
RUN_E2E=1 PLAYWRIGHT_CHANNEL=chrome ./scripts/test_all.sh

# 发布包组装 + 扫描（要求先构建前端产物）
python3.12 -B tools/build_release.py

# 单独扫描目录 / 运行期门禁
python3.12 -B tools/scan_release.py --root dist/dataroost-0.6.1
python3.12 -B tools/runtime_gate.py --root dist/dataroost-0.6.1 --report gate-report.txt
```

SDK 集成测试与 Playwright E2E 的 `global-setup.ts` 都会通过 `execFileSync`/`spawn` 启动真实后端：优先使用仓库根目录 `.venv/bin/python`，否则使用环境变量 `PYTHON_BIN` 或 `python3.12`。该 Python 环境必须能导入 `starlette` 与 `uvicorn`。E2E 使用随机临时数据目录并自动初始化管理员、托管 `examples/single-html/index.html` 到 `/apps/todo/`，退出时清理；默认主端口 `127.0.0.1:8899`（可用 `E2E_PORT` 覆盖），托管应用独立来源端口默认 `port + 1`（可用 `E2E_APPS_PORT` 覆盖），测试会验证主端口旧 `/apps/` 跳转与独立来源访问。若未设置 `PLAYWRIGHT_CHANNEL=chrome`，需要先运行 `pnpm exec playwright install chromium`。

## 3. 代码约定

### 3.1 Python（`server/dataroost/`、`tools/`）

- 运行期代码**只允许导入**：Python 标准库、`starlette`、`uvicorn`（以及包内相对导入）。禁止直接导入 `anyio`、`h11` 等传递依赖；需要线程池时使用 `starlette.concurrency.run_in_threadpool`。
- 禁止 `subprocess`、`ctypes`、`cffi`、`pty`、`multiprocessing` 与 `os.system`/`os.exec*`/`os.spawn*`/`os.popen`/`os.fork`；禁止动态导入绕过（`__import__`、`importlib.import_module`）。发布扫描会拒绝违规代码。
- 不调用外部命令行工具（`sqlite3` CLI、`openssl`、`curl` 等）；SQLite 全部经标准库 `sqlite3`，TLS 经标准库 `ssl`。
- 领域层（`domain/`）不依赖 Starlette；HTTP 层只做解析、鉴权、调用领域函数、错误映射。阻塞操作通过 `run_in_threadpool` 执行。
- 所有时间使用 `domain/timeutil.py` 的 UTC ISO 毫秒格式；排序/游标/并发控制只依赖整数 `seq`/`rev`。
- 错误统一抛出 `DomainError(code, message, status=..., details=..., extra=..., headers=...)`；路由/领域函数不要自己拼响应体。
- SQL 一律参数化；动态 WHERE 子句只拼接固定片段（参见 `domain/records.py`）。
- JSON 载荷解析/规范化统一走 `domain/jsonutil.py`（严格解析、拒绝重复键/NaN/代理项、深度与大小限制、规范化序列化）。
- 代码注释与 docstring 使用英文，用户可见消息/文档使用中文。
- 类型标注尽量完整；`tools/runtime_gate.py`、`tools/scan_release.py`、`tools/build_release.py` 只使用标准库。

### 3.2 前端管理台（`frontend/admin/`）

- Vue 3 `<script setup lang="ts">` + Composition API；主要业务查询使用 `@tanstack/vue-query` 缓存（审计日志页使用组件内游标增量加载），Pinia 只保存会话/CSRF、布局与主题偏好以及平台标识（`stores/branding.ts`，启动时从 `/api/branding` 加载名称/描述，失败回退默认 DataRoost / 本地数据中枢），不复制业务数据。
- API 请求全部经 `src/api/http.ts`（相对路径 `/api/admin/...` 与公开 `/api/branding`，不写死协议/主机/端口），自动注入 CSRF 头、归一化错误、401 清理会话并跳转登录。
- 表单/JSON 编辑保存前本地校验；写操作使用稳定 `mutation_id`；写成功后精准失效相关 query key（恢复/删除同时失效记录详情、列表、版本与概览）。
- 样式使用 `src/styles/main.css` 中的设计变量与自定义属性，主题通过 `html.dark` 切换；主题模式支持浅色 / 深色 / 跟随系统（`useUiStore` 管理并持久化，跟随系统时监听 `prefers-color-scheme`）；禁止在线字体、CDN、远程图片、远程 source map、`@font-face`。
- 所有图标来自 `@element-plus/icons-vue`（内联 SVG 组件）；新增页面按路由懒加载，CodeMirror 相关组件异步加载。

### 3.3 同步 SDK（`frontend/sync-sdk/`）

- 禁止导入 Vue/Pinia/Element Plus 或任何运行时第三方库；只使用标准 Web API（`fetch`、IndexedDB、`crypto` 等）并在 Node 测试中可运行。
- 修改状态必须通过引擎的串行队列与“草稿 → 适配器原子写入 → 替换缓存”流程，不要在队列之外直接改状态缓存。
- 新增/修改同步逻辑时同步更新 `docs/protocol.md` 并补充集成测试（真实后端场景优先）。
- 构建产物为单文件 ESM 与 IIFE（全局 `Dataroost`），不得产生额外 chunk、WASM、source map 或外部 imports。

## 4. 测试体系

| 层级 | 位置 | 说明 |
| --- | --- | --- |
| 配置与 JSON 校验 | `tests/test_config.py`、`tests/test_jsonutil.py` | 配置严格校验（含 `[branding]`、`server.apps_port`/`apps_public_url`、`[ai] tls_verify`/`ca_file` 与非法值）、重复键/NaN/深度/规范序列化 |
| 冲突矩阵 | `tests/test_conflict_matrix.py` | 协议第 5 节冲突矩阵全表、幂等重放、校验错误、payload 限制 |
| 同步 API | `tests/test_sync_api.py` | 鉴权、白名单、游标分页与并发写、重同步、批量、CORS、Host、静态托管、路径穿越、过期 Token 401 |
| 管理 API | `tests/test_admin_api.py` | 未初始化拦截、登录/退避/会话/CSRF、概览、集合、记录 CRUD/409、版本/恢复、客户端 Token 创建/有效期/修改/轮换/吊销/删除、`/api/branding` 与 `/api/admin/settings` 平台标识、备份 |
| 托管应用 | `tests/test_admin_api.py`、`tests/test_sync_api.py`、`tests/test_admin_features.py` | `apps/` 一层扫描、`<title>`/`<meta description>` 与 `app.json` 元数据解析/校验/回退、`metadata_error`、`apps_origin`、排序/筛选数据、`POST /api/admin/apps` 单 HTML 页面/合规 ZIP 上传（含路径穿越/符号链接/隐藏项/扩展名/大小/元数据校验与原子落盘）、`PUT /api/admin/apps/{name}` 更新应用（同样校验、原子替换、保留/覆盖元数据、失败回滚与 `.replace-*` 清理恢复）、`PUT …/metadata` 原子写入与未知字段保留、重命名/删除应用（原子重命名、目标冲突 409、目录移除、鉴权与 CSRF）、独立托管应用来源（只挂载 `/apps/*`、`/sdk/*`、`/api/v1/*` 与公开 `/api/branding`；主端口旧 `/apps/` 302 跳转；管理/AI 路由不挂载）、路径/符号链接边界、管理台鉴权与 CSRF |
| 数据可携带性与审计 | `tests/test_admin_features.py` | 集合 JSON/NDJSON 导出（只含存活记录、按 ID 排序、下载头）、合并导入（自动创建集合、新增/更新/跳过相同载荷/复活墓碑、`import` 操作者、预校验全部记录、重复 ID/墓碑/格式/模式冲突/大小限制拒绝）、审计日志 API（倒序、`before_seq` 游标分页、集合/操作/操作者筛选与参数校验） |
| AI 助手 | `tests/test_ai.py`、`tests/test_knowledge.py`、`frontend/admin/src/__tests__/ai.spec.ts` | 模型配置校验/脱敏、默认模型与多模型、工具调用循环与上下文历史、读取工具、平台文档检索与来源引用（BM25/CJK 分词、无迁移）、流式过程事件（NDJSON：`started`/`model_*`/`tool_*`/`done`/`error`）、工具步骤与耗时写入 `meta_json`（无迁移）、写入类待确认操作确认/取消/乐观锁冲突、各资源 CRUD（集合/记录/应用元数据/客户端/备份）、上游请求载荷与 HTTPS 证书校验配置（默认兼容关闭/严格校验/私有 CA/ca_file 缺失错误）、设置接口返回 TLS 状态、错误处理 |
| 日志与可观测性 | `tests/test_logging.py` | 日志轮转/权限/UTC 毫秒格式、请求字段（`request_id`/`client`/`remote`/`error_code`）、5xx DomainError 与未处理异常 traceback、同步批量数据库异常（OperationalError 可重试与其他 sqlite3.Error 不可重试）、AI 摘要/工具失败/流式上游错误、维护备份失败与知识文档读取警告、损坏密码记录、敏感信息不落日志 |
| 存储与备份 | `tests/test_storage.py` | WAL、连续 SQL 迁移（当前 schema v4：`0001`~`0004`）与 `pre-migrate` 备份、备份白名单/清理/校验/恢复 |
| 维护任务 | `tests/test_maintenance.py` | 版本/墓碑/审计/幂等/会话清理、水位线、自动备份 |
| 随机模型收敛 | `tests/test_model_sync.py` | 多客户端随机离线/重试/冲突序列，验证收敛、历史连续可恢复 |
| CLI 与门禁 | `tests/test_cli.py`、`tests/test_gates.py` | init/check/backup/restore/create-token（含 `--expires-in-days`）/serve 锁定参数；AST 扫描、发布扫描、build_release + runtime_gate |
| 管理台单元测试 | `frontend/admin/src/__tests__/*.spec.ts` | Vitest + jsdom：`apiFetch`/错误归一化/CSRF/401 处理、格式化与 JSON 工具、各资源 API 模块（含应用元数据/品牌/Token 有效期与删除）、Pinia 会话、平台标识与 UI 偏好 |
| 管理台 E2E | `frontend/admin/e2e/admin.spec.ts` | Playwright + 真实后端：登录/会话/主题、概览、托管应用菜单/搜索/概览入口、元数据编辑预填/保存持久化、创建应用上传单 HTML 页面、更新应用（HTML / 元数据保留与覆盖）、重命名与删除应用、集合与 schema、集合 JSON 导入与 NDJSON 导出下载、审计日志时间线与筛选、记录 CRUD、CodeMirror 编辑、409 冲突面板与 diff、版本对比与恢复、墓碑与复活、客户端 Token 创建/有效期修改/轮换/吊销/删除、备份创建与下载、只读设置、AI 管理/会话筛选/对话抽屉、AI 流式过程实时展示与历史回看、单 HTML 示例（初始化、离线队列、冲突副本、IndexedDB 持久化、错误 Token） |
| SDK | `frontend/sync-sdk/tests/` | 适配器（IndexedDB/localStorage/chromeStorage/memory）、状态工具与 SHA-256（FIPS 180-4/NIST 固定向量与 Node crypto 对照）、扩展触发封装、真实后端集成（冲突/合并/幂等/离线/重同步/持久化） |

## 5. 新增 SQL 迁移

当前迁移为 `0001_init.sql`、`0002_client_expiry.sql`、`0003_ai.sql` 与 `0004_ai_prompts.sql`（schema v4）；后续新增迁移：

1. 在 `server/dataroost/storage/migrations/` 新建下一个连续编号文件，例如 `0005_<name>.sql`（编号必须与现有最新版本连续，通过 `list_migrations()` 校验）。
2. 不要在迁移里使用 `executescript` 语义之外的不可回滚语句；迁移执行器会在单个 `BEGIN IMMEDIATE` 事务中逐条执行语句并更新 `PRAGMA user_version`。
3. 已有非空数据库迁移前会自动生成 `pre-migrate-*` 备份；在 `tests/test_storage.py` 中补充升级路径测试（参考现有测试中 monkeypatch `MIGRATIONS_DIR` 的方式）。
4. 更新 `docs/protocol.md` / `docs/architecture.md` / `docs/runbook.md` 与 `CHANGELOG.md`。

## 6. 发布流程

1. 更新版本号：`server/dataroost/__init__.py`、`frontend/admin/package.json`、`frontend/sync-sdk/package.json`、`pyproject.toml` 与构建 define 中的版本字符串（搜索 `0.6.1`）；更新 `CHANGELOG.md`。
2. 运行 `./scripts/test_all.sh` 与 `./scripts/build_frontend.sh`。
3. 运行 `python3.12 -B tools/build_release.py`；确认输出「发布目录扫描: 通过」并生成 `dist/dataroost-<version>/`、`dataroost-<version>.tar.gz` 与 `SHA256SUMS`（发布包内含 `DEPLOYMENT.md`、`ARCHITECTURE.md`、`DEVELOPMENT.md` 与 `deploy/systemd/`；Docker 部署使用仓库根目录的 `Dockerfile` / `docker-compose.yml`）。构建成功后脚本自动清理 `dist/` 中的历史版本，只保留**当前版本与紧邻的上一个版本**的目录和 `.tar.gz`（`SHA256SUMS` 仅对应当前版本归档）；后续发布都遵循这一保留策略。GitHub Actions 的 `release` job 仅在推送 `v*` tag 时运行（需全部测试通过）：重新构建前端与 SDK、执行同一命令，并将整个 `dist/` 作为 `dataroost-release-<tag>` artifact 上传，同时创建/更新同名 GitHub Release 并上传 `dataroost-<version>.tar.gz` 与 `SHA256SUMS`。GitHub Actions 均固定到 commit SHA，由 Dependabot 定期更新。
4. 在目标零安装 Python 3.12 环境（已预装 `starlette==1.10.0`、`uvicorn==0.58.0`）中按 `docs/runbook.md` §3 执行验收并留存 `runtime-gate-report.txt`。
5. 推送 `v<version>` tag 触发 CI 构建 artifact 并发布 GitHub Release（Releases 页面可直接下载 `dataroost-<version>.tar.gz`）。

## 7. 调试技巧

- 管理 API 调试可先 `POST /api/admin/login` 保存 Cookie 与 `csrf_token`，写请求带 `X-CSRF-Token`。CLI `dataroost create-token` 可快速生成同步 API Token（`--expires-in-days N` 可设置有效期）。
- 每个响应（含 500 错误）带 `X-Request-ID` 响应头，日志中按 `request_id` 关联请求行、5xx 错误详情、AI 流式/工具失败与同步批量数据库异常；调试时可用 `grep 'request_id=...' logs/dataroost.log` 查看完整链路。
- SDK 集成测试失败时打印的测试服务日志由 `startTestServer` 收集；可临时在测试中调用 `server.logs()`。
- 管理台构建产物异常时运行 `python3.12 -B tools/scan_release.py --root server/dataroost`（先确保没有 `__pycache__`，或直接用 `build_release.py` 检查完整发布目录）。
