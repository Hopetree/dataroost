# DataRoost

[![CI](https://github.com/Hopetree/dataroost/actions/workflows/ci.yml/badge.svg)](https://github.com/Hopetree/dataroost/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![GitHub](https://img.shields.io/badge/GitHub-Hopetree%2Fdataroost-181717?logo=github)](https://github.com/Hopetree/dataroost)
[![Python 3.12](https://img.shields.io/badge/python-3.12-3776ab.svg)](https://www.python.org/)
[![Protocol v1](https://img.shields.io/badge/sync%20protocol-v1-2f5bea.svg)](docs/protocol.md)

**DataRoost** 是一个纯内网、本地自用的个人 JSON 数据中枢：为浏览器扩展和单 HTML 应用提供**本地持久化 + 双向同步**，同时自带一个数据管理后台。

- **纯文本发布包**：仅使用 Python 3.12 标准库 + 目标环境预装的 `starlette==1.10.0` + `uvicorn==0.58.0`（发布包不包含依赖包，无需安装 DataRoost 自身），无第三方二进制、无外部进程、无 CDN / 在线字体 / 在线图标。
- **记录级同步协议**：`kv` / `doc` 两种集合模式、记录版本号（`rev`）、全局序号（`seq`）、拉取游标、批量幂等推送、冲突副本、版本历史、墓碑删除与过期游标重同步。
- **完整的管理台**：登录（scrypt + 会话 + CSRF）、修改管理员密码、概览、集合（含 JSON/NDJSON 导出与合并式导入）、记录与版本历史、审计日志时间线、客户端 Token 生命周期、备份、只读配置、可配置平台标识、托管应用创建/更新/重命名/删除与 `app.json` 元数据在线编辑。
- **AI 助手**：可配置单个 OpenAI 兼容模型渠道、多个模型与默认模型；通过工具调用读写平台资源并可检索随包平台文档回答使用问题（带来源引用，不依赖向量库或数据库迁移）；过程实时展示并随消息保存；写入类操作需管理员确认后执行；详见 [docs/ai-capabilities.md](docs/ai-capabilities.md)。
- **无框架同步 SDK**：ESM + IIFE 纯文本产物，内置 IndexedDB / localStorage / `chrome.storage.local` / memory 适配器、KV 门面与浏览器扩展触发封装。
- **可验证的门禁**：源码 AST 导入扫描、发布包文本/二进制/资源扫描、`runtime_gate.py` 运行期模块追踪。
- **单机部署模板**：systemd 系统服务单元与 Dockerfile / Docker Compose（非 root 容器、健康检查、只读配置挂载与数据卷），详见 [docs/deployment.md](docs/deployment.md)。

> **术语约定（页面 / 文档 / API 对照）**：`rev` 的中文名统一为**版本号**（记录级版本号，从 1 开始，每次被接受的写入 +1，不要与集合的 `schema_version`（页面显示为「schema 版本」）混淆）；`seq` 的中文名统一为**全局序号**（全局单调递增，用于同步游标、增量拉取与审计时间线）。管理台页面与中文回复统一使用「版本号」「全局序号」，API、JSON 字段、协议参数与错误码保留英文名（如 `rev`、`seq`、`base_rev`、`rev_mismatch`、`before_seq`）；需要同时说明时写作「版本号（`rev`）」「全局序号（`seq`）」。

> **AI 数据外发提示**：启用并配置模型后，对话消息、上下文与工具返回结果（可能包含集合记录数据）会发送到配置的 OpenAI 兼容模型服务；未配置或未使用 AI 时完全离线。API Key 与对话记录明文保存在本地 SQLite 数据库及备份中，请保护数据目录与备份文件。

> **托管应用隔离**：`/apps/` 运行在独立端口来源（默认 `8655`），与管理台（默认 `8654`）不同源，不能读取管理台登录态或调用管理 API；仍建议只放置可信自有页面。

> 面向“单个本机、单用户、单进程”的个人场景：万级以内记录、KB 级 JSON、最终一致。不做大文件、CRDT、多人协作、多租户、全文检索。代码仓库：<https://github.com/Hopetree/dataroost>

## 界面预览

| 概览 | 托管应用 |
| --- | --- |
| ![概览](docs/screenshots/overview.png) | ![托管应用](docs/screenshots/hosted-apps.png) |
| **记录详情** | **编辑元数据** |
| ![记录详情](docs/screenshots/record-detail.png) | ![编辑元数据](docs/screenshots/metadata-editor.png) |

## 目录

- [架构一览](#架构一览)
- [界面预览](#界面预览)
- [快速开始](#快速开始)
- [部署](#部署)
- [配置](#配置)
- [管理台](#管理台)
- [同步 SDK](#同步-sdk)
- [单 HTML 应用与浏览器扩展](#单-html-应用与浏览器扩展)
- [运行环境二进制门禁](#运行环境二进制门禁)
- [仓库结构](#仓库结构)
- [开发与测试](#开发与测试)
- [文档](#文档)
- [非目标](#非目标)
- [License](#license)

## 架构一览

```text
浏览器扩展（内嵌 DataRoost sync SDK） ─┐
单 HTML 应用（DataRoost Web SDK）     ─┼─ HTTP JSON API /api/v1/* ─→ Starlette (Uvicorn + h11)
用户自有 HTML 应用（/apps/，独立来源） ─┘  /apps/* + /sdk/* + /api/v1/* + /api/branding（默认 :8655）│
管理台（Vue 静态 SPA，/admin/） ───── 同源 Cookie + CSRF（默认 :8654）───────────────┤
                                                                        ▼
                                                    领域层：同步 / 冲突 / 历史 / 令牌 / 备份
                                                                        │
                                                                        ▼
                                          SQLite（WAL 单文件）+ backups/ + apps/ + logs/
```

| 层面 | 选型 |
| --- | --- |
| 运行时 | Python 3.12（纯 Python 源码），需目标环境预装 Starlette/Uvicorn；发布包本身为纯文本 |
| HTTP | Starlette 1.10 + Uvicorn 0.58（`loop=asyncio`、`http=h11`、`ws=none`、单 worker、无 reload） |
| 存储 | 标准库 `sqlite3`，WAL，显式 SQL，`PRAGMA user_version` 迁移 |
| 鉴权 | 客户端 Bearer Token（SHA-256 存储）；管理员 scrypt + 随机会话 Cookie + CSRF |
| 管理台 | Vue 3 + TypeScript + Vite + Element Plus + Pinia + Vue Router + TanStack Query + CodeMirror 6 |
| 同步 SDK | 无框架 TypeScript；ESM + IIFE；ES2018 目标 |
| 测试 | pytest、Vitest、fake-indexeddb、真实服务集成测试、Playwright E2E |

详细设计、门禁说明与设计取舍见 [docs/architecture.md](docs/architecture.md)。

## 快速开始

### 方式一：发布包（需目标 Python 3.12 环境预装 Starlette/Uvicorn）

发布包内只有白名单文本文件（`.py/.html/.css/.js/.json/.svg/.toml/.md/.txt/.sql/.service`），不需要 `pip install dataroost`、Node、虚拟环境或任何编译步骤；**运行前目标 Python 3.12 环境必须已提供 `starlette==1.10.0` 与 `uvicorn==0.58.0`（及其纯 Python 依赖），发布包不包含这两个依赖**。可先执行 `python3.12 -c "import starlette, uvicorn"` 确认：

```bash
# 可选：校验发布归档
sha256sum -c SHA256SUMS

tar -xzf dataroost-0.6.1.tar.gz
cd dataroost-0.6.1

# 1) 运行环境门禁（必须通过；报告可留存）
python3.12 -B tools/runtime_gate.py --root . --report runtime-gate-report.txt

# 2) 初始化数据目录与管理员密码（无默认密码，交互输入；至少 8 个字符）
python3.12 -B -m dataroost init

# 3) 检查配置、目录、数据库、管理员与源码导入白名单
python3.12 -B -m dataroost check

# 4) 启动服务（默认 http://127.0.0.1:8654）
python3.12 -B -m dataroost serve
```

浏览器打开 `http://127.0.0.1:8654/admin/` 登录管理台；托管应用独立来源默认 `http://127.0.0.1:8655`。首次启动会在数据目录下创建：

```text
~/.local/share/dataroost/
├── dataroost.db          # SQLite（WAL），0600
├── backups/              # 一致性备份（dataroost-*.db / pre-migrate-*.db / pre-restore-*.db）
├── apps/                 # 托管的用户自有 HTML 应用，例如 apps/todo/index.html → http://host:8655/apps/todo/
└── logs/dataroost.log    # 轮转日志（5 MiB × 5）
```

CLI 命令：`init` / `serve` / `backup` / `restore` / `vacuum`（停服后压缩数据库、回收删除产生的空闲页）/ `check` / `create-token`（支持 `--expires-in-days N` 设置有效期）/ `version`。全局选项 `--config PATH`、`--data-dir PATH` 可放在子命令前后。

### 方式二：开发环境

```bash
# 后端开发环境（示例使用 .venv；开发环境无约束，但运行期代码仍只允许白名单导入）
python3.12 -m venv .venv
.venv/bin/python -m pip install "starlette==1.10.0" "uvicorn==0.58.0" pytest httpx

# 构建管理台与 SDK（需要 Node.js 与 pnpm）
./scripts/build_frontend.sh

# 初始化并启动
PYTHONPATH=server .venv/bin/python -B -m dataroost --data-dir ./data init
PYTHONPATH=server .venv/bin/python -B -m dataroost --data-dir ./data serve
```

也可以直接使用 `pip install -e ".[dev]"`，然后运行 `pytest`。

## 部署

生产/长期运行推荐使用 systemd 系统服务或 Docker Compose。两者的完整安装、权限、局域网/TLS、备份恢复、升级与排障步骤见 [docs/deployment.md](docs/deployment.md)。

### 方式三：systemd 系统服务（Linux）

发布包内置 `deploy/systemd/dataroost.service` 与 `deploy/systemd/config.example.toml`（服务以专用 `dataroost` 用户运行，配置位于 `/etc/dataroost/config.toml`，数据位于 `/var/lib/dataroost`）：

```bash
sudo useradd --system --user-group --home-dir /var/lib/dataroost \
  --no-create-home --shell /usr/sbin/nologin dataroost
sudo tar -xzf dataroost-0.6.1.tar.gz -C /opt
sudo ln -sfn /opt/dataroost-0.6.1 /opt/dataroost
sudo install -d -o dataroost -g dataroost -m 0700 /var/lib/dataroost
sudo install -d -o root -g root -m 0755 /etc/dataroost
sudo install -o root -g dataroost -m 0640 \
  /opt/dataroost/deploy/systemd/config.example.toml /etc/dataroost/config.toml
sudo install -m 0644 /opt/dataroost/deploy/systemd/dataroost.service \
  /etc/systemd/system/dataroost.service
sudo systemctl daemon-reload
sudo -u dataroost env PYTHONPATH=/opt/dataroost \
  python3.12 -B -m dataroost --config /etc/dataroost/config.toml init
sudo systemctl enable --now dataroost
curl http://127.0.0.1:8654/api/v1/health
```

> 请按实际环境确认 `python3.12` 路径与单元中的 `ExecStart=/usr/bin/python3.12` 一致；脚本/容器等非交互环境可用 `init --password-stdin`。

### 方式四：Docker Compose

仓库根目录提供 `Dockerfile`、`docker-compose.yml`、`.dockerignore` 与 `deploy/docker/config/config.toml.example`。镜像仅包含 Python 3.12 运行环境、固定依赖与构建好的 DataRoost 包/静态资源，以非 root 用户 `dataroost`（UID 10001）运行；配置目录只读挂载，数据保存在命名卷 `dataroost-data`：

```bash
cp deploy/docker/config/config.toml.example deploy/docker/config/config.toml
# 按需编辑 deploy/docker/config/config.toml

docker compose build
docker compose run --rm dataroost init   # 首次初始化管理员密码（交互输入）
docker compose up -d
docker compose ps                        # 等待状态变为 healthy
curl http://127.0.0.1:8654/api/v1/health
```

- 构建期可用 `PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ docker compose build` 指定 PyPI 镜像。
- 默认映射宿主机回环的 `127.0.0.1:8654`（管理台/同步 API）与 `127.0.0.1:8655`（托管应用来源）；局域网访问需调整 `docker-compose.yml` 端口映射并把实际访问地址加入配置 `server.allowed_hosts`（建议配置 TLS）。
- 可用环境变量：`DATAROOST_PORT`、`DATAROOST_APPS_PORT`、`DATAROOST_VERSION`、`DATAROOST_CONFIG_DIR`、`DATAROOST_VOLUME_NAME`、`PIP_INDEX_URL`。
- 常用运维：`docker compose logs -f dataroost`、`docker compose exec -T dataroost python3 -B -m dataroost backup`、`docker compose stop` / `down`（`down -v` 会删除数据卷，谨慎使用）。

## 配置

默认配置文件 `~/.config/dataroost/config.toml`（可用 `--config` 指定，缺失时使用默认值）。完整示例与注释见 [config.example.toml](config.example.toml)。

```toml
[server]
host = "127.0.0.1"
port = 8654                         # 管理台 / 管理 API / 同步 API
apps_port = 8655                    # 托管应用独立来源（/apps/*、/sdk/*、/api/v1/*、/api/branding），不得与 port 相同
# apps_public_url = "http://192.168.1.50:8655"  # 可选：反代/端口映射时对外公布的托管应用来源
allowed_hosts = ["127.0.0.1", "localhost"]
# cors_allowed_origins = []          # 仅同步 API 的外部来源白名单；默认关闭；管理 API 永不跨域
# tls_certfile = "/path/cert.pem"    # 可选，同时配置证书与私钥后启用 HTTPS（两个端口同时生效）
# tls_keyfile = "/path/key.pem"

[limits]
max_payload_bytes = 524288          # 单条 payload 规范化后上限（512 KiB）
max_request_bytes = 4194304         # 单请求体上限（4 MiB）
max_app_upload_bytes = 52428800     # 应用上传包上限（50 MiB）
max_import_bytes = 52428800         # 集合导出文件导入上限（50 MiB）
max_batch_items = 100
pull_page_size = 500
pull_page_size_max = 1000
admin_page_size = 50
admin_page_size_max = 200
json_max_depth = 64

[retention]
versions_per_record = 100
version_retention_days = 180
tombstone_retention_days = 90
mutation_retention_days = 180       # 不得小于 tombstone_retention_days
change_log_retention_days = 30
backup_keep = 14
maintenance_interval_hours = 24

[auth]
admin_session_ttl_hours = 24

[branding]
name = "DataRoost"                  # 管理台显示的平台名称（≤ 32 字符）
description = "本地数据中枢"         # 管理台显示的平台描述（≤ 80 字符）

[ai]
tls_verify = false                  # 默认兼容自签内网模型；设为 true 严格校验上游 HTTPS 证书
# ca_file = "/path/private-ca.pem"  # 指定私有 CA（配置后即启用校验）
```

- 配置校验严格：未知配置项、非法类型/范围、`apps_port` 与 `port` 冲突、`cors_allowed_origins = ["*"]`、只配置 TLS 证书或私钥之一等都会直接报错。
- 托管应用运行在 `server.apps_port`（未显式配置时默认为 `port + 1`，默认即 8655）：该来源只挂载 `/apps/*`、`/sdk/*`、`/api/v1/*` 与公开 `/api/branding`，不挂载管理台、管理 API 或 AI API；旧主端口 `/apps/...` 链接会自动 302 跳转到托管应用来源。
- `[ai]` 控制 AI 上游 HTTPS 证书校验：默认 `tls_verify = false` 保持对自签内网模型的兼容，但存在中间人风险；设置 `tls_verify = true` 使用系统 CA，或配置 `ca_file` 使用私有 CA（配置 `ca_file` 会启用校验）。AI 设置页会显示当前状态与风险提示。
- `[branding]` 控制管理台登录页、侧边栏、浏览器标题与设置页显示的平台名称和描述；修改后需重启服务生效。未配置时默认 `DataRoost` / `本地数据中枢`。
- 默认仅监听 `127.0.0.1`。局域网访问需要显式修改 `host` 与 `allowed_hosts`，同时开放两个端口，建议配置 TLS；详见 [docs/runbook.md](docs/runbook.md)。
- 数据目录默认为 `$XDG_DATA_HOME/dataroost` 或 `~/.local/share/dataroost`。

## 管理台

管理台位于 `/admin/`，由后端同源托管（静态产物在 `server/dataroost/web/admin/`），无需 CORS。页面清单：

- **登录 / 未初始化提示**：表单登录；后端返回 `not_initialized` 时提示执行 `python3.12 -B -m dataroost init`；登录页提供「忘记密码？」提示，可在服务所在机器执行 `init --reset-password` 重置。登录后可通过顶部管理员菜单「修改密码」修改管理员密码（保留当前会话、其他会话失效）。
- **概览**：服务版本、数据库大小、集合/记录/墓碑/客户端数量、`head`、运行时长、最近备份、托管应用快捷入口。
- **托管应用**：自动扫描数据目录 `apps/` 下包含 `index.html` 的合法应用目录；支持「创建应用」上传单页面 HTML（`.html`/`.htm`）或合规 ZIP 包，也支持在已有应用卡片点击「更新应用」重新上传新包（同样支持单 HTML/ZIP，整体替换应用目录，并通过「覆盖现有元数据」复选框决定保留或替换现有 `app.json` 元数据）、「重命名」（原子修改目录名与访问地址，文件与元数据保持不变）和「删除」（确认后永久移除应用目录）（根目录/唯一顶层目录含 `index.html`，仅允许常见静态资源、无路径穿越/符号链接/加密/隐藏项，最多 1000 文件、单文件 ≤64 MiB、解压总计 ≤128 MiB，受 `limits.max_app_upload_bytes` 限制（默认 50 MiB），原子写入 `apps/<name>/` 并可包含图片、字体等静态资产；可通过目录内可选 `app.json` 定义标题、描述、分类、标签、图标、强调色、徽标、精选与排序（缺失时回退到 HTML `<title>` / `<meta name="description">`）；支持分类与标签筛选、搜索、复制访问地址、新标签页打开，概览页展示精选/分类统计与快捷入口；每个应用卡片支持「编辑元数据」（预填当前值、实时预览、直接保存到 `apps/<name>/app.json`）；编辑弹窗内强调色使用颜色选择器（20 个预设颜色分 2 行展示、支持自定义取色与「恢复自动」）并支持颜色代码校验。
- **集合管理**：列表（含存活记录、墓碑与数据大小，数据大小为当前数据与历史版本 JSON 字节数之和）、新建集合（名称 / 模式 / schema_version）、修改 schema_version（模式不可改）、导出集合（JSON / NDJSON，仅存活记录，按记录 ID 排序）、导入集合（选择 JSON/NDJSON 文件并合并到目标集合：按 ID 新增/更新/跳过相同载荷/复活墓碑，目标集合不存在时可按文件元数据自动创建，请求体受 `limits.max_import_bytes` 限制，默认 50 MiB）、删除集合（级联删除该集合的记录、版本历史、审计行与关联幂等结果，移除客户端白名单授权并触发旧游标客户端重同步）。
- **记录列表**：按最近更新倒序展示，支持 ID 前缀搜索、墓碑筛选（隐藏 / 包含 / 仅看）、分页；筛选与分页同步到 URL query。
- **记录详情**：CodeMirror 6 JSON 编辑与本地校验；稳定 `mutation_id` 防重复提交；409 时显示「已变更」并提供加载最新、并排 diff、基于最新版本重新保存；删除二次确认；墓碑可显式恢复为存活记录。
- **版本历史与对比**：分页加载历史版本、勾选两个版本并排 diff、查看单版本 JSON、从历史版本恢复（生成新的版本号，不改写历史）。
- **审计日志**：展示 `change_log` 全局操作时间线（时间、全局序号 `seq`、操作、集合、记录 ID、版本号 `rev`、操作者），支持按集合、操作（put/delete/restore）与操作者（admin/ai/import/客户端 ID）筛选和分页加载更早记录，可直接跳转到对应记录详情。
- **客户端**：创建（一次性显示明文 Token + 复制）、按集合白名单授权、设置有效期（永不过期 / 1·7·30·90 天 / 自定义时间，可在列表中修改）、到期自动失效、轮换（旧 Token 立即失效）、吊销、删除已吊销客户端。
- **AI 管理 / AI 助手**：左侧「AI 管理」页面用于模型配置（单渠道、多模型、默认模型、API Key 脱敏）、会话管理（标题/模型/日期范围/快捷日期/待确认过滤、分页、批量删除）与常用提示词管理（标题/内容/启用状态，启用后显示在对话页提示词区域）；任意页面可通过顶栏「AI 助手」打开右侧对话抽屉，支持安全 Markdown 渲染、一键复制、流式执行过程展示（模型分析轮次、工具调用状态/耗时/参数与结果详情，随消息保存可回看）、工具调用（含常用提示词增删改查，写入类操作待确认）、记录写入乐观锁与一次性 Token 展示；能力边界见 [docs/ai-capabilities.md](docs/ai-capabilities.md)。
- **备份**：列表、立即备份、下载；恢复需停服后通过 CLI 执行。
- **设置（只读）**：生效的平台标识、监听端口/托管应用来源、AI 上游 TLS 校验状态、目录、限制、保留期与会话配置。

## 同步 SDK

源码在 `frontend/sync-sdk/`，构建产物由后端在 `/sdk/` 提供（主端口与托管应用独立来源均可用）：

- `/sdk/dataroost-sync.iife.js` → 全局变量 `window.Dataroost`
- `/sdk/dataroost-sync.esm.js` → ESM 导入

### 文档集合（doc）

```js
const client = await Dataroost.createClient({
  baseUrl: '', // 同源默认；跨域时填写 http://127.0.0.1:8654 并配置 cors_allowed_origins
  token: 'dr_xxx',
  storage: Dataroost.adapters.indexedDB({ name: 'todo-app' }),
  collections: { 'todo.tasks': 'doc' },
})

const tasks = client.collection('todo.tasks')
tasks.subscribe((event) => {
  if (event.type === 'conflict') console.warn('冲突副本已生成', event.conflictId)
})

// 首次接入：本地与服务器都有数据时必须显式选择 'merge' 或 'server-wins'
await tasks.initialize({ strategy: 'merge' })

await tasks.put('task-001', { title: '写方案', done: false }) // 先落盘（值 + outbox + base_rev）
await tasks.sync() // 拉取 → 推送（自动生成冲突副本） → 再拉取
```

### KV 门面（localStorage 风格）

```js
const store = await Dataroost.createSyncedStorage({
  collection: 'ext.page-scroll.settings',
  storage: Dataroost.adapters.chromeStorage({ name: 'page-scroll' }),
  initial: { theme: 'auto' }, // 仅本地集合为空且未初始化时应用
  baseUrl: 'http://127.0.0.1:8654',
  token: 'dr_xxx',
})

await store.initialize({ strategy: 'merge' })
await store.setItem('theme', 'dark')
await store.sync()
console.log(await store.getItem('theme'), await store.keys())
```

- `getItem / setItem / removeItem / keys / entries / clear / sync / initialize / subscribe / stats`。
- 应用 key 满足记录 ID 规则且不以 `k_` / `h_` 开头时直接作为记录 ID；否则透明包装为 `{ $dr_key, value }`：较短 key 用 `k_ + base64url(UTF-8 key)`，超过 200 字节限制的超长 key 用 `h_ + base64url(sha256(UTF-8 key))`。
- 本地适配器保证一次原子状态替换（IndexedDB 单事务 / localStorage 单 key / chrome.storage.local 单 key 单次 `set`）。

### 适配器

| 适配器 | 适用场景 | 原子性 |
| --- | --- | --- |
| `adapters.indexedDB({ name })` | 单 HTML 应用、较大 KV 集合 | 单读写事务覆盖 `records` / `outbox` / `cursors` / `meta` 四个对象仓库 |
| `adapters.localStorage({ name, storage? })` | 极简 / 小型页面 | 单个带前缀 key 一次 `setItem` |
| `adapters.chromeStorage({ name, area?, chrome? })` | 浏览器扩展（MV3/MV2） | 保留 key `dataroost:<name>:state` 一次 `set`，与业务 key 隔离 |
| `adapters.memory({ name, initial? })` | 测试 / 演示 | 仅内存 |

### 浏览器扩展触发封装

```js
import { createClient, createExtensionSync, adapters } from './vendor/dataroost-sync.esm.js'

const client = await createClient({
  baseUrl: 'http://127.0.0.1:8654',
  token,
  storage: adapters.chromeStorage({ name: 'my-extension' }),
  collections: { 'ext.my.settings': 'kv' },
})

const controller = createExtensionSync({
  client,
  chrome,
  alarmName: 'dataroost-sync',
  periodInMinutes: 5,
  debounceMs: 1500,
})
controller.start()
```

接入启动/唤醒、`chrome.storage.onChanged`（防抖，忽略 `dataroost:` 保留前缀）、`chrome.alarms` 与手动 `syncNow()`；状态全部持久化，Service Worker 被回收后可从 outbox 继续。

## 单 HTML 应用与浏览器扩展

- **对接文档**：[浏览器扩展对接指南](docs/integration-extension.md) · [单 HTML 应用对接指南](docs/integration-html.md)
- **单 HTML 示例**：`frontend/examples/single-html/index.html`（Roost Todo，doc 模式 `demo.todo`，离线队列、手动同步、首次接入策略选择、冲突提示）。复制到数据目录后经托管应用独立来源访问：

  ```bash
  mkdir -p ~/.local/share/dataroost/apps/todo
  cp frontend/examples/single-html/index.html ~/.local/share/dataroost/apps/todo/index.html
  cp frontend/examples/single-html/app.json ~/.local/share/dataroost/apps/todo/app.json  # 可选：分类/标签等元数据
  # 打开 http://127.0.0.1:8655/apps/todo/ ，粘贴管理台创建的 Token
  ```

- **浏览器扩展示例（single-extension）**：`frontend/examples/single-extension/`（MV3，唯一扩展示例：点击图标的**显示页**展示同步状态与数据，**管理页**集中所有配置、初始化与数据管理；通过 `chrome.alarms` 按配置间隔定时同步，并更新 `syncCount` / `lastTimerTick` 便于验证定时同步）。构建前端后运行 `./scripts/build_frontend.sh` 会更新 `vendor/dataroost-sync.esm.js`；在 Chromium 系浏览器“加载已解压的扩展程序”选择该目录，首次安装会自动打开管理页填写服务地址、Token、集合与同步间隔。示例同时同步一个 KV 集合（默认 `ext.timer.demo`）与一个 DOC 集合（默认 `ext.timer.doc`）：每次同步自动更新 DOC 文档 `extension-status`，也可在管理页写入/删除自定义文档；`manifest.json` 只申请 `http://127.0.0.1:8654/*` 主机权限与 `storage` / `alarms` 权限。
- `/apps/` 运行在独立端口/来源（默认 `http://127.0.0.1:8655`），不共享管理台登录态，也不挂载管理 API；但仍建议只放置可信自有页面，并为每个扩展/应用使用独立 Token 并按需限制集合白名单。

## 运行环境二进制门禁

最高优先级约束：**发布物在已预装 `starlette==1.10.0` / `uvicorn==0.58.0` 的零安装 Python 3.12 环境中直接运行，无第三方二进制、不启动第三方二进制程序**。

| 门禁项 | 实现 |
| --- | --- |
| 源码导入白名单 | `tools/scan_release.py` AST 扫描：只允许标准库（含 stdlib 扩展）+ `starlette` + `uvicorn` + 自身模块 |
| 禁止外部进程 / 原生加载 | 禁止导入 `subprocess`、`ctypes`、`cffi`、`pty`、`multiprocessing`，禁止调用 `os.system` / `os.exec*` / `os.spawn*` / `os.fork` / `importlib.import_module` / `__import__` |
| 运行期模块追踪 | `tools/runtime_gate.py` 启动最小 Starlette + Uvicorn 服务后检查 `sys.modules`：所有非标准库模块必须来自 `.py` 源文件；`uvloop`/`httptools`/`websockets`/`watchfiles`/`ctypes`/`subprocess` 等不得加载 |
| Uvicorn 纯运行时锁定 | `loop="asyncio"`、`http="h11"`、`ws="none"`、`workers=1`、`reload=False` |
| 发布包内容扫描 | 白名单文本扩展名；拒绝二进制 magic、NUL、非法 UTF-8、可执行权限位、符号链接、隐藏文件、`node_modules`、`__pycache__`、`.pyc` |
| 前端产物扫描 | 禁止 WASM、`@font-face` / 字体文件、CDN 与远程资源引用、source map 引用；无在线字体 / 图标 API |
| 零安装验收 | 解压后只执行 `python3.12 -B ...`；`-B` 禁止写入 `.pyc` |

```bash
# 在仓库根目录构建发布目录 + tar.gz（自动执行发布扫描并校验归档）
python3.12 -B tools/build_release.py

# 仅扫描任意目录
python3.12 -B tools/scan_release.py --root dist/dataroost-0.6.1

# 在目标机器上执行完整运行期门禁
python3.12 -B tools/runtime_gate.py --root . --report runtime-gate-report.txt
```

> `runtime_gate.py` 与 `scan_release.py` 本身只使用标准库（`runtime_gate.py` 在函数内部导入运行期允许的 `starlette`/`uvicorn` 做最小服务验证）。目标环境验收步骤见 [docs/runbook.md](docs/runbook.md)。

## 仓库结构

```text
dataroost/
├── server/dataroost/            # 纯 Python 后端包（仅 stdlib + starlette + uvicorn）
│   ├── __main__.py cli.py config.py app.py logging_setup.py maintenance.py gatecheck.py
│   ├── domain/                  # 领域逻辑：集合/导入导出、记录/冲突矩阵、托管应用、令牌、管理员会话、审计、AI 助手、JSON 校验
│   ├── storage/                 # SQLite 连接/迁移（0001_init.sql ~ 0004_ai_prompts.sql）、备份
│   ├── http/                    # 同步 API、管理 API、安全中间件、静态托管
│   └── web/                     # 构建产物：admin/（Vue SPA）与 sdk/（ESM + IIFE）
├── frontend/
│   ├── admin/                   # Vue 3 + TS + Vite + Element Plus 管理台
│   ├── sync-sdk/                # 无框架 TS 同步 SDK
│   └── examples/
│       ├── single-html/         # Roost Todo 单 HTML 示例
│       └── single-extension/    # MV3 浏览器扩展示例（显示页 + 管理页 + 定时同步）
├── tools/                       # runtime_gate.py / scan_release.py / build_release.py
├── tests/                       # pytest 单元、集成、模型收敛、CLI、门禁测试
├── docs/                        # protocol.md / runbook.md / deployment.md / architecture.md / integration-*.md / screenshots/ 等
├── deploy/
│   ├── systemd/                 # dataroost.service 与 config.example.toml
│   └── docker/config/           # Docker Compose 配置模板
├── scripts/                     # build_frontend.sh / test_all.sh
├── Dockerfile  docker-compose.yml  .dockerignore
├── pyproject.toml               # 开发期元数据（运行环境不依赖安装）
├── config.example.toml
├── LICENSE  README.md  CHANGELOG.md  CONTRIBUTING.md  SECURITY.md  CODE_OF_CONDUCT.md
└── .github/                     # CI 工作流、Issue/PR 模板
```

## 开发与测试

```bash
# 后端测试（含冲突矩阵、管理 API、维护清理、备份恢复、CLI、随机模型收敛、门禁/发布）
PYTHONPATH=server .venv/bin/python -m pytest -q

# 管理台类型检查、单元测试、构建
cd frontend/admin && pnpm run typecheck && pnpm test && pnpm build

# 管理台 + 单 HTML 示例 Playwright E2E（真实后端；使用已安装 Chrome 或先 pnpm exec playwright install chromium）
cd frontend/admin && PLAYWRIGHT_CHANNEL=chrome pnpm run test:e2e

# 同步 SDK 类型检查、单元测试（含真实后端集成测试）
cd frontend/sync-sdk && pnpm run typecheck && pnpm test && pnpm build

# 一键运行全部测试（需要 .venv 与依赖已安装；RUN_E2E=1 时包含 Playwright E2E）
./scripts/test_all.sh
RUN_E2E=1 PLAYWRIGHT_CHANNEL=chrome ./scripts/test_all.sh

# 构建发布目录并扫描
python3.12 -B tools/build_release.py
```

SDK 集成测试会启动真实后端（`python3.12 -B -m dataroost serve`）并验证冲突副本、首次接入、幂等重放、离线恢复、`resync_required`、IndexedDB/localStorage 持久化等场景。开发约定与贡献流程见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [docs/development.md](docs/development.md)。

## 文档

- [docs/architecture.md](docs/architecture.md) — 架构、数据模型、门禁、安全模型与设计取舍
- [docs/protocol.md](docs/protocol.md) — 同步协议、冲突矩阵、管理 API 契约、错误码
- [docs/integration-extension.md](docs/integration-extension.md) — 浏览器扩展对接指南（Service Worker、SDK、定时同步、初始化策略、错误处理）
- [docs/integration-html.md](docs/integration-html.md) — 单 HTML 应用对接指南（`/apps/` 托管、CORS、SDK、本地优先同步、初始化策略）
- [docs/runbook.md](docs/runbook.md) — 安装、启动、环境验收、备份恢复、局域网/TLS、排障
- [docs/deployment.md](docs/deployment.md) — systemd 系统服务与 Docker Compose 部署、初始化、升级与运维
- [docs/ai-capabilities.md](docs/ai-capabilities.md) — AI 助手模型配置、工具调用、过程展示与按资源划分的读写能力清单
- [docs/development.md](docs/development.md) — 开发环境、测试、构建、发布流程
- [CHANGELOG.md](CHANGELOG.md) — 版本变更记录
- [SECURITY.md](SECURITY.md) — 安全模型与漏洞报告方式
- 发布包内附带：`README.md`、`RUNBOOK.md`、`DEPLOYMENT.md`、`AI_CAPABILITIES.md`、`PROTOCOL.md`、`ARCHITECTURE.md`、`DEVELOPMENT.md`、`INTEGRATION_EXTENSION.md`、`INTEGRATION_HTML.md`、`CHANGELOG.md`、`LICENSE.txt`、`config.example.toml`、`deploy/systemd/`

## 非目标

大文件 / 附件 / 对象存储；CRDT、多人实时协同、字段级自动合并；全文检索、复杂查询、报表图表；多租户、多用户、RBAC；自动读取第三方浏览器扩展的 `chrome.storage`；公网多租户/多实例部署、云同步、Redis/PostgreSQL 集群（单机 systemd 与 Docker Compose 部署已提供模板）；平台内本地大模型推理（AI 助手需对接外部 OpenAI 兼容模型接口）；运行期加密存储（门禁排除 `cryptography` 等二进制依赖，数据保护依赖主机账户权限、磁盘加密与备份访问控制）。

## License

本项目基于 [MIT License](LICENSE) 开源，© 2026 DataRoost contributors。

MIT 许可证允许任何人免费使用、复制、修改、合并、发布、分发、再许可和/或销售本软件的副本，仅需保留版权声明与许可声明。
