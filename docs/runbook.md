# DataRoost 运维手册（Runbook）

本手册覆盖安装、初始化、启动、零安装 Python 3.12 环境验收、配置、局域网/TLS、备份恢复与排障。发布包中的 `RUNBOOK.md` 即本文件。

## 1. 运行环境前提

- Linux / macOS，零安装 Python 3.12 环境。
- 已安装且**仅允许使用**的第三方纯 Python 包：`starlette 1.10.0`、`uvicorn 0.58.0` 及其纯 Python 传递依赖（`anyio`、`h11`、`click`、`idna`、`sniffio`、`typing_extensions` 等）。
- **不能**安装任何新包，**不能**加载第三方二进制扩展，**没有权限**运行第三方二进制程序；不要调用 `sqlite3` CLI、`openssl`、`curl`、`pip` 处理运行期事务。
- 不需要 Node.js / pnpm（仅开发期构建管理台与 SDK 时需要）。

## 2. 发布包安装与首次启动（需目标环境预装 Starlette/Uvicorn）

> **术语约定**：记录级 `rev` 的中文名为**版本号**，`seq` 的中文名为**全局序号**；集合的 `schema_version` 在页面显示为「schema 版本」。管理台页面与中文文案统一显示「版本号」「全局序号」，API/JSON 字段与错误码仍为 `rev`、`seq`（如 `base_rev`、`rev_mismatch`、`before_seq`）。

发布包命名 `dataroost-<version>.tar.gz`，只包含白名单文本文件，**不包含** `starlette`/`uvicorn` 依赖包；目标 Python 3.12 环境必须已预装 `starlette==1.10.0` 与 `uvicorn==0.58.0`（及其纯 Python 依赖）。发布归档旁提供 `SHA256SUMS` 校验文件。解压后的目录结构：

```text
dataroost-0.6.1/
├── dataroost/            # Python 包（含 web/admin 与 web/sdk 静态文本产物）
├── tools/
│   ├── runtime_gate.py
│   └── scan_release.py
├── deploy/
│   └── systemd/          # dataroost.service 与 config.example.toml
├── config.example.toml
├── README.md
├── RUNBOOK.md
├── DEPLOYMENT.md
├── PROTOCOL.md
├── ARCHITECTURE.md
├── AI_CAPABILITIES.md
├── DEVELOPMENT.md
├── INTEGRATION_EXTENSION.md
├── INTEGRATION_HTML.md
├── CHANGELOG.md
└── LICENSE.txt
```

```bash
# 可选：校验发布归档（与 tar.gz、SHA256SUMS 位于同一目录）
sha256sum -c SHA256SUMS

# 前提检查：目标环境已预装固定版本依赖
python3.12 -c "import starlette, uvicorn; print(starlette.__version__, uvicorn.__version__)"

tar -xzf dataroost-0.6.1.tar.gz
cd dataroost-0.6.1

# 1) 运行环境门禁（必须通过；报告可留存）
python3.12 -B tools/runtime_gate.py --root . --report runtime-gate-report-$(date +%Y%m%d).txt

# 2) 初始化：创建数据目录、数据库、管理员密码（交互输入两次；至少 8 个字符；没有默认密码）
python3.12 -B -m dataroost init

# 3) 自检
python3.12 -B -m dataroost check

# 4) 启动（管理台/同步 API 默认 127.0.0.1:8654；托管应用默认 127.0.0.1:8655）
python3.12 -B -m dataroost serve
```

- `-B` 必须保留：禁止写入 `.pyc`，保持发布目录干净；门禁会拒绝 `.pyc`。
- 默认目录：
  - 数据目录：`$XDG_DATA_HOME/dataroost` 或 `~/.local/share/dataroost`（SQLite `dataroost.db`、`backups/`、`apps/`、`logs/`），权限 `0700`。
  - 配置文件：`$XDG_CONFIG_HOME/dataroost/config.toml` 或 `~/.config/dataroost/config.toml`（默认不存在时使用内置默认值）。
  - 数据库与备份文件权限 `0600`。
- 打开 `http://127.0.0.1:8654/admin/`，使用 `init` 设置的管理员密码登录。
- 修改密码：登录管理台后点击右上角管理员菜单 →「修改密码」，输入当前密码与新密码（至少 8 个字符，两次确认）；修改成功后当前会话保持登录，其他管理会话立即失效。
- 忘记密码：登录页点击「忘记密码？」查看提示，或在服务所在机器执行 `python3.12 -B -m dataroost init --reset-password`（会使全部管理会话失效）。

### 自动化/脚本场景

```bash
printf '%s\n' "$ADMIN_PASSWORD" | python3.12 -B -m dataroost init --password-stdin
python3.12 -B -m dataroost create-token --name demo --kind app --collection todo.tasks
# 可选设置有效期（天）：--expires-in-days 30
```

`--password-stdin` 与 `create-token` 便于初始化脚本；注意不要在命令行参数、日志或 shell 历史中明文保存密码/Token（上面仅作示例，建议使用受控环境变量或交互输入）。

## 3. 零安装 Python 3.12 环境验收步骤（每个里程碑 / 发布必做）

> 开发环境（macOS / Linux 开发机）已通过全部自动化测试、发布扫描与 `runtime_gate.py`。**目标零安装 Python 3.12 环境上的验收需要按下列步骤执行并留存报告**。

1. 将 `dataroost-<version>.tar.gz` 拷贝到目标机器，解压；**不执行任何安装命令**。
2. 运行：
   ```bash
   python3.12 -B tools/runtime_gate.py --root . --report runtime-gate-report.txt
   ```
   确认所有项 `PASS`、退出码 0，尤其：
   - 发布目录文本/导入/资源扫描通过；
   - `sqlite3 WAL + Connection.backup()`、`hashlib.scrypt`、`ssl` 可用；
   - 最小 Starlette + Uvicorn 服务（`loop=asyncio, http=h11, ws=none, workers=1, reload=False`）通过；
   - 运行期模块追踪中所有非标准库模块来自 `.py` 源文件，未加载 `uvloop/httptools/websockets/watchfiles/ctypes/subprocess` 等。
3. `python3.12 -B -m dataroost init` → `python3.12 -B -m dataroost check`（预期退出码 0）。
4. `python3.12 -B -m dataroost serve`，在浏览器中完成：
   - 管理台登录、概览、新建集合、详情编辑、版本对比/恢复、集合导出与导入、审计日志筛选、创建带有效期的 Token / 修改有效期 / 轮换 / 吊销后删除、创建/下载备份；只读设置页应显示当前平台名称/描述、托管应用来源与 AI TLS 状态；
   - 把 `frontend/examples/single-html/` 的 `index.html` 与 `app.json`（后者为可选展示元数据）放到 `~/.local/share/dataroost/apps/todo/`，访问 `http://127.0.0.1:8655/apps/todo/`，验证离线编辑、恢复同步、首次接入策略选择、冲突副本；
   - 打开管理台「托管应用」页与概览快捷入口，确认自动识别 `todo`（标题/分类/标签/图标等元数据），测试搜索、分类/标签筛选、编辑元数据、重命名与删除；
   - 如目标浏览器支持 MV3 扩展，加载扩展示例并验证 `chromeStorage` 适配器同步（见 §9）。
5. 验收后检查：发布目录中**没有新增 `.pyc`**、没有 `__pycache__`、没有非白名单文件（可再次运行 `python3.12 -B tools/scan_release.py --root .`；若存在本地新增文件请先移出）。
6. 留存 `runtime-gate-report.txt` 与 `dataroost check` 输出。
7. 若门禁失败（例如 Starlette/Uvicorn 在目标环境加载了非标准库原生扩展），**停止后续验收**，不要尝试绕过门禁或复制/安装新库；按照 [docs/architecture.md](architecture.md) 中的降级路径评估把 HTTP 层降级为纯标准库服务器（领域层、存储、协议、管理 API 语义、前端与 SDK 不变）。

### 浏览器兼容提示

- 管理台构建目标为 `ES2018`，使用系统字体与内联 SVG 图标，无任何外部请求。目标浏览器内核若过旧（不支持 ES2018 / ES modules），属于已知风险：可在开发期加入 `@vitejs/plugin-legacy` 重新构建（产物仍为纯文本 JS，满足门禁），并按需记录浏览器版本与扩展 API（MV3/MV2）情况。

## 4. 启动与停止

```bash
# 前台启动（默认读取配置；host/port 可被命令行覆盖，但 allowed_hosts 仍以配置为准）
python3.12 -B -m dataroost serve
python3.12 -B -m dataroost serve --port 9000

# 指定配置与数据目录（全局选项可放在子命令前或子命令后）
python3.12 -B -m dataroost --config /etc/dataroost/config.toml --data-dir /var/lib/dataroost serve
```

- `--host`/`--port` 覆盖主服务监听；`server.apps_port` 未显式配置时默认跟随为 `port + 1`，若配置文件中显式写了 `apps_port` 则不会随 `--port` 改变（需自行确保二者不同）。
- 启动前会检查数据库是否存在且 schema 可迁移、管理员是否初始化；未初始化时以退出码 2 结束并提示运行 `init`。
- 启动时如数据库非空且需要迁移，会先在 `backups/` 生成 `pre-migrate-YYYYMMDDTHHMMSSZ.db` 再迁移。
- 服务单进程运行；`Ctrl+C` / `SIGTERM` 优雅退出。
- 需要开机自启时，使用发布包内的 `deploy/systemd/dataroost.service`（系统级 systemd 单元，专用 `dataroost` 用户、`/etc/dataroost/config.toml`、`/var/lib/dataroost`）：
  ```bash
  sudo install -m 0644 deploy/systemd/dataroost.service /etc/systemd/system/dataroost.service
  sudo systemctl daemon-reload && sudo systemctl enable --now dataroost
  ```
  完整安装、权限、升级与排障步骤见 `DEPLOYMENT.md`（仓库内 `docs/deployment.md`）。DataRoost 进程内维护循环已覆盖清理与自动备份，不依赖 systemd timer / cron；也不要让 systemd 与 Docker 同时指向同一数据目录。

## 5. 配置

### 平台名称与描述（`[branding]`）

在配置文件 `~/.config/dataroost/config.toml`（或 `--config` 指定文件）中增加：

```toml
[branding]
name = "DataRoost"
description = "本地数据中枢"
```

- `name` ≤ 32 字符、`description` ≤ 80 字符，非空单行文本；未配置时使用默认值；
- 修改后重启服务生效，管理台登录页、侧边栏、浏览器标题与「设置」页的平台标识会同步更新；
- 管理台可通过公开只读接口 `GET /api/branding` 获取当前名称与描述；完整生效配置仍可在「设置」页查看。

将 `config.example.toml` 复制到 `~/.config/dataroost/config.toml` 后按需修改。所有项校验严格，修改后先执行：

```bash
python3.12 -B -m dataroost check
```

### 5.1 局域网访问与 TLS（显式可选）

默认只监听 `127.0.0.1` 且只信任 `127.0.0.1` / `localhost` 的 Host 头。需要局域网访问时**显式**配置：

```toml
[server]
host = "0.0.0.0"
port = 8654
allowed_hosts = ["127.0.0.1", "localhost", "192.168.1.50", "dataroost.lan"]
tls_certfile = "/home/user/.config/dataroost/tls/cert.pem"
tls_keyfile = "/home/user/.config/dataroost/tls/key.pem"
```

- `allowed_hosts` 必须包含局域网设备实际访问使用的 IP / 主机名，否则 Host 校验返回 400。
- TLS 证书与私钥由用户自行提供（例如自签或内网 CA），服务只通过标准库 `ssl` 加载文件，不调用 `openssl`、不自动生成证书。
- 启用 TLS 后管理台 Cookie 自动带 `Secure`，浏览器需使用 `https://` 访问。
- 如外部来源的单 HTML 页面需要直接跨域调用同步 API，配置：
  ```toml
  cors_allowed_origins = ["http://192.168.1.20:8080"]
  ```
  只影响 `/api/v1/*`，**管理 API 永不跨域**；不支持 `*`。最推荐的方式仍是把页面放到数据目录 `apps/<name>/` 下，经独立托管应用来源（默认 `http://<host>:8655/apps/<name>/`）同源访问（无需 CORS）。
- 局域网多设备访问仍为单用户共享管理员密码模式；请评估网络边界并仅授权可信设备。

### 5.2 托管应用独立来源与 AI 上游 TLS

托管应用（`/apps/*`、`/sdk/*`、同源 `/api/v1/*` 与公开 `/api/branding`）运行在独立端口，避免与管理台共享来源导致托管页面读取管理台会话/调用管理 API：

```toml
[server]
port = 8654
apps_port = 8655                    # 必须与 port 不同；未配置时默认为 port + 1
# apps_public_url = "http://192.168.1.50:8655"  # 反向代理或外部端口映射时用于生成/跳转托管应用地址
```

- 主端口 `/apps/...` 旧地址会自动 302 跳转到托管应用来源；管理台「托管应用」页与概览快捷入口会生成正确的托管应用来源地址。
- 局域网访问时需同时开放两个端口并确保 `allowed_hosts` 包含访问使用的主机名/IP；TLS 证书对两个端口同时生效。
- 如果使用反向代理或 Docker 端口映射导致外部可见地址与请求 host/`apps_port` 不一致，设置 `server.apps_public_url` 为实际外部来源（仅 `http(s)://host[:port]`，不含路径）。
- `apps_port` 与 `port` 相同、端口越界或 `apps_public_url` 格式非法时，`check`/`serve` 会报配置错误。

AI 上游 HTTPS 证书校验可配置（默认关闭以兼容内网自签模型，但存在中间人风险）：

```toml
[ai]
tls_verify = false                  # 设为 true 时使用系统 CA 严格校验上游 HTTPS 证书
# ca_file = "/etc/dataroost/private-ca.pem"  # 指定私有 CA 证书（配置后即启用校验）
```

- 配置 `ca_file` 时即启用基于该 CA 的校验（即使 `tls_verify = false`）；`ca_file` 不存在时 `serve` 启动检查失败，运行期加载失败返回 `ai_tls_config_error`。
- 启用 AI 后，对话消息、上下文与工具结果（可能包含集合记录）会发送到配置的模型服务；AI 管理页显示数据外发提示与当前 TLS 校验状态，`logs/dataroost.log` 启动日志会记录 `ai_tls_verify` / `ai_ca_file_configured`，若已配置 HTTPS 上游但未开启校验还会输出 WARNING 风险提示。
- 未配置 AI 或未使用对话时不会向模型服务发送数据。

## 6. 备份与恢复

### 6.1 备份

- 自动备份：启动时及之后每次维护循环检查 `last_backup_at`，距上次成功备份 ≥24 小时则执行一次（与 `maintenance_interval_hours` 的循环间隔独立）；服务未运行时在下次启动补做。
- 手动备份：
  ```bash
  python3.12 -B -m dataroost backup
  ```
  或管理台「备份」页「立即备份」。均使用 `sqlite3.Connection.backup()` 生成一致性快照，不直接复制运行中的数据库文件。
- 文件命名 `dataroost-YYYYMMDDTHHMMSSZ.db`（同秒追加 `-1`…）；`backup_keep`（默认 14）只清理最旧的常规备份，`pre-migrate-*` 与 `pre-restore-*` 安全副本不自动清理，请按磁盘情况人工归档/清理。
- 管理台可下载白名单内的备份文件（严格文件名校验，忽略并拒绝符号链接）。

### 6.2 恢复（必须停止服务）

管理台不提供在线恢复。恢复步骤：

```bash
# 1) 停止正在运行的 DataRoost 服务（serve）
# 2) 恢复（交互确认；或追加 --yes 跳过确认）
python3.12 -B -m dataroost restore ~/.local/share/dataroost/backups/dataroost-20261225T080000Z.db

# 3) 重新启动
python3.12 -B -m dataroost serve
```

`restore` 行为：

1. 以只读方式校验备份：SQLite 完整性检查 `ok`、`PRAGMA user_version` 与当前程序要求一致、必要数据表齐全；不通过则拒绝恢复（退出码 1），不会改动当前数据库。
2. 若当前数据库存在且非空，先自动另存为 `backups/pre-restore-YYYYMMDDTHHMMSSZ.db`。
3. 复制备份到临时文件并原子替换数据库文件，删除残留的 `-wal`/`-shm`，权限收紧为 `0600`。
4. 提示重新启动服务。

恢复后的客户端同步：

- 客户端本地游标可能领先或落后于恢复后的服务端：下次同步若 `since > head`（或 `since < tombstone_watermark`）会收到 `resync_required`，自动走完整重同步流程，不会静默覆盖；本地有未推送修改的记录按合并规则保留为冲突副本。
- 数据库 schema 版本不一致的备份不能用于恢复（请使用相同版本或按升级流程处理）。

### 6.3 数据库体积与压缩（VACUUM）

- 概览页「数据库大小」统计的是 `dataroost.db` 主文件与 `-wal` 文件的实际磁盘大小；集合列表「数据大小」只统计该集合存活记录与历史版本的规范化 JSON 载荷 UTF-8 字节数，不含 SQLite 页开销、索引、`change_log`、`mutations`、AI 对话、管理会话与数据库元数据，因此集合数据之和通常远小于数据库文件。
- SQLite 默认不开启 `auto_vacuum`：删除记录、清理过期墓碑/版本历史、删除集合或 AI 对话后，只会把页面标记为空闲，数据库文件不会自动缩小。大量删除后空闲页（`PRAGMA freelist_count`）可能占文件的大部分；常规备份是完整文件副本，也会复制相同大小。
- 需要回收空间时，停止服务后执行内置 `vacuum` 命令。它执行 SQLite `VACUUM` 重建数据库文件并清除空闲页，保持 WAL 模式、schema 版本与全部现有数据；执行期间独占数据库并需要额外临时磁盘空间，建议先备份：

```bash
# 1) 停止 DataRoost 服务
# 2) 建议先创建一份备份
python3.12 -B -m dataroost backup
# 3) 压缩数据库（输出压缩前后文件大小、页数与空闲页）
python3.12 -B -m dataroost vacuum
# 4) 重新启动服务
python3.12 -B -m dataroost serve
```

- systemd 部署：先 `sudo systemctl stop dataroost`，用与部署文档相同的 `$CLI` 执行 `backup` 与 `vacuum`，再 `sudo systemctl start dataroost`。
- Docker Compose 部署：先 `docker compose stop dataroost`，执行 `docker compose run --rm dataroost vacuum`，再 `docker compose start dataroost`。
- 不建议在维护任务中无条件自动执行 `VACUUM`（整库重建、锁库与 I/O 成本较高）；在删除大集合或大量对话、或确认空闲页占比很高后手动执行即可。

### 6.4 集合级导出与导入（数据迁移/合并）

管理台「集合管理」页每行提供「导出 JSON / 导出 NDJSON」，页面右上角提供「导入集合」；也可直接使用管理 API（详见 `PROTOCOL.md` §7）：

- **导出**：`GET /api/admin/collections/{name}/export?format=json|ndjson`，只包含该集合的**存活记录**（不含墓碑，按记录 ID 排序）；JSON 为带 `format: "dataroost.collection.v1"`、`exported_at`、集合元数据与 `records` 的文档，NDJSON 第一行为集合元数据、之后每行一条记录。响应用 `Content-Disposition: attachment` 下载。
- **导入**：`POST /api/admin/collections/{name}/import?format=json|ndjson&create=true|false`（需管理员会话 + CSRF，请求体为文件原始字节）。目标集合已存在时校验模式一致；`create=true` 且目标不存在时按文件元数据中的 `mode`/`schema_version` 自动创建（`create=false` 时目标不存在返回 404）。
- **合并语义**：按记录 ID 合并——新 ID 创建、已存在不同载荷生成新版本、相同规范化载荷跳过、墓碑通过导入载荷复活；不会删除目标集合中未出现在导入文件里的记录；导入写入者记为 `import`。写入前会完整解析并校验全部记录（拒绝重复 ID、非法载荷与墓碑记录），避免部分校验失败后残留半批数据。
- **限制**：请求体受 `limits.max_import_bytes`（默认 50 MiB）限制（同时受 `Content-Length` 与实际读取字节校验）；导出的墓碑不会进入导入文件，恢复删除请使用版本历史或重新导入存活记录。导出/导入不会自动创建备份，操作前可按需先手动执行 `backup`。

## 7. 维护任务与日志

- 维护任务在服务进程内执行：启动时一次，之后每 `retention.maintenance_interval_hours`（默认 24h）一次：
  - 清理旧版本、过期墓碑（推进 `tombstone_watermark`）、`change_log`、过期幂等结果、过期管理会话；
  - 检查并执行自动备份、清理超出保留份数的常规备份。
- 失败只记日志，不终止服务，下个周期或下次启动重试。服务未运行期间不会执行维护任务，可手动 `backup` 或在长时间停机后启动让服务补做清理。
- 日志输出到控制台与 `数据目录/logs/dataroost.log`（UTC 毫秒时间戳，轮转：单文件 5 MiB × 5 份，文件权限 `0600`）。排查问题时请提供响应头 `X-Request-ID` 或日志中的 `request_id` 与对应时间段的日志。
- **请求日志**：每条 HTTP 请求记录 `方法 路径 status duration_ms request_id client remote`，错误请求额外带 `error_code`（如 `not_found`、`ai_upstream_error`、`internal_error`）；5xx 请求以 `ERROR` 级别记录。流式 AI 接口即使 HTTP 状态为 200，只要流内返回 `error` 事件也会在请求日志带 `error_code`。
- **错误日志**：
  - 5xx `DomainError` / HTTP 异常记录 `request domain error` / `request http error`，包含 `request_id`、状态码、错误码、消息与截断后的详情；
  - 未处理异常记录 `unhandled error` 与完整 traceback（含 `request_id`、方法、路径、客户端与来源 IP）；500 响应也返回 `X-Request-ID` 与安全响应头；
  - 管理台登录失败/限流、登录成功、登出、修改密码以及 AI 待确认操作执行/取消记录 `WARNING` / `INFO`。
- **AI 日志**：`dataroost.ai` 记录对话完成摘要（`conversation_id`、模型、轮次、工具数、工具失败数、待确认数、耗时）、工具调用失败（工具名/错误码/消息）与达到最大工具轮次；流式接口的后台失败记录 `AI chat stream failed`（含 `request_id`、`conversation_id`、模型、错误码与详情）；不记录用户对话内容、工具参数或结果原文。
- **同步与后台日志**：同步批量写入中单条 mutation 遇到任意 `sqlite3.Error` 时，HTTP 仍返回 200 与逐条 `internal_error`，但会记录 `sync batch database error`（含 `request_id`、`client_id`、`mutation_id`、集合/记录 ID、`error_type` 与 traceback）；其中 `OperationalError` 标记 `retryable=true`（数据库暂时不可用/锁冲突），其他数据库错误标记 `retryable=false`（数据库操作失败）。维护清理/自动备份、托管应用扫描与临时目录清理、知识文档读取失败、启动迁移与关闭也会记录摘要或警告（自动备份失败带 traceback）。
- **脱敏约定**：**不记录** Token 明文、密码、Cookie、API Key、请求体/上传内容、对话消息以及工具参数/结果原文；只记录必要的元数据、错误码与截断后的错误详情。
- **审计日志**：管理台「审计日志」页（`/admin/audit`）读取 `change_log` 展示全局操作时间线（时间、全局序号 `seq`、操作、集合、记录 ID、版本号 `rev`、操作者），支持按集合、操作与操作者精确筛选与游标加载更早记录；审计行按 `retention.change_log_retention_days`（默认 30 天）清理，清理不影响全局序号 `seq` 递增与客户端增量拉取。
- 健康检查：`GET /api/v1/health`（无需鉴权）→ `{"status":"ok","version":"0.6.1"}`。
- `python3.12 -B -m dataroost check` 检查：Python 版本、配置加载（含监听端口 `port` / `apps_port` 与 AI 上游 TLS 校验状态/CA 文件）、数据目录存在且可写、备份目录与应用目录存在、数据库存在/可打开/完整性/WAL/schema 版本、管理员初始化、源码导入白名单扫描、管理台与 SDK 静态资源；任一失败退出码 1。

## 8. 升级

1. 停止服务。
2. 解压新版本发布包（保留原数据目录与配置）。
3. 运行 `python3.12 -B tools/runtime_gate.py --root . --report ...`。
4. 先执行 `python3.12 -B -m dataroost backup` 手动留一份备份（启动时若需要迁移也会自动生成 `pre-migrate-*` 备份）。
5. 运行 `python3.12 -B -m dataroost check`（若 schema 需迁移，可先启动 `serve` 触发迁移，或检查会提示版本不一致；建议升级前备份）。
6. 启动服务并验证 `/api/v1/health` 与管理台。
   - systemd 部署：停止服务 → 解压新版本到 `/opt/dataroost-<version>` → 更新 `/opt/dataroost` 符号链接 → 启动 `dataroost.service`。
   - Docker Compose 部署：`git pull` → `docker compose build --pull` → `docker compose up -d --force-recreate`（数据卷与配置保留）。
   - 两种方式的完整步骤与备份恢复命令见 `DEPLOYMENT.md`（仓库内 `docs/deployment.md`）。

## 9. 接入应用与扩展

- 管理台「客户端」为每个扩展/应用创建独立 Token，建议按需设置集合白名单与有效期；过期或吊销的 Token 无法调用同步 API，已吊销客户端可在列表中永久删除。
- **对接文档**：浏览器扩展见 `INTEGRATION_EXTENSION.md`（仓库内 `docs/integration-extension.md`），单 HTML 应用见 `INTEGRATION_HTML.md`（仓库内 `docs/integration-html.md`）。
- **单 HTML 应用**：
  - 推荐放入 `数据目录/apps/<name>/index.html`，通过 `http://127.0.0.1:8655/apps/<name>/` 访问（旧主端口 `http://127.0.0.1:8654/apps/<name>/` 会自动 302 跳转）；
  - 合法且包含 `index.html` 的应用会自动出现在管理台「托管应用」菜单与概览快捷入口中。管理台可上传创建/更新（单页面 `.html`/`.htm` 或合规 `.zip`，更新时可选择是否覆盖现有元数据）、重命名（原子修改目录名与访问地址）或删除应用；ZIP 需根目录或唯一顶层目录含 UTF-8 `index.html`，仅允许常见静态资源扩展名，禁止路径穿越、隐藏项、符号链接、加密与可执行脚本，最多 1000 文件 / 单文件 64 MiB / 解压总计 128 MiB，受 `limits.max_app_upload_bytes` 限制（默认 50 MiB）；可在应用目录放置可选 `app.json` 定义标题、描述、分类、标签、图标、强调色、徽标、精选与排序（缺省回退 `<title>` / `<meta name="description">`）；
  - 使用 `<script src="/sdk/dataroost-sync.iife.js"></script>` 或 `import { createClient, adapters } from '/sdk/dataroost-sync.esm.js'`；
  - 示例：仓库内 `frontend/examples/single-html/index.html` 与 `app.json`（Roost Todo）复制为 `apps/todo/index.html` 与 `apps/todo/app.json`。
  - 自有来源部署（非 `/apps/`）需在 `server.cors_allowed_origins` 配置确切来源，且不要用 `file://` 直接调用同步 API。
- **自有浏览器扩展**：
  - 将 `frontend/sync-sdk` 构建出的 `dataroost-sync.esm.js` 打包进扩展（示例目录 `frontend/examples/single-extension/`，构建脚本会复制到 `vendor/`）；
  - 使用 `adapters.chromeStorage` + `createSyncedStorage`（KV 门面）+ `createExtensionSync` 或顶层注册的 `chrome.alarms` 监听；
  - `host_permissions` 只申请实际 DataRoost 地址（默认 `http://127.0.0.1:8654/*`），不申请无关站点权限；
  - Token 由用户在扩展选项页填写并保存在 `chrome.storage.local`；
  - 首次接入如本地与服务器都有数据，选项页必须让用户显式选择「合并」或「以服务器为准」，不静默覆盖。
- **第三方扩展**：浏览器安全模型不允许读取其它扩展的 `chrome.storage`；请使用扩展自带导出/导入，或将数据整理为集合后经 SDK/API 导入。本项目不假设能自动接管第三方扩展存储。
- `/apps/` 下的页面运行在与管理台不同的独立来源端口（默认 `8655`），不共享管理台登录态也无法调用管理 API；但仍建议只放置可信自有页面，且每个客户端使用独立 Token 并限制集合范围。

## 10. 常见故障排查

| 现象 | 原因与处理 |
| --- | --- |
| `serve` 退出码 2，提示尚未初始化 | 先运行 `python3.12 -B -m dataroost init`（或检查 `--data-dir`/`XDG_DATA_HOME` 是否指向同一数据目录） |
| 管理 API 返回 503 `not_initialized` | 管理员尚未初始化；在服务所在机器执行 `init` 后重试（服务无需重启，中间件每次查询数据库） |
| 启动报端口占用 / 数据库不可写 | 换端口（配置 `server.port` / `--port`；`server.apps_port` 未显式配置时默认跟随 `port + 1`）；检查数据目录属主与 `0700`/`0600` 权限；确认没有另一个 `serve` 在运行；托管应用端口被占用时启动会失败并提示 `托管应用端口 ... 启动失败` |
| 旧 `/apps/...` 地址跳转失败或托管应用打不开 | 确认已开放 `server.apps_port`（默认 8655）；反向代理/端口映射与外部地址不一致时配置 `server.apps_public_url`；确认浏览器访问的 Host 在 `allowed_hosts` 中；管理台「托管应用」页生成的链接应指向托管应用来源 |
| `check` 报 `apps_port` 与 `port` 相同或越界 | 修改配置使 `server.apps_port` 为 1-65535 且不等于 `server.port`（显式写 8655 或删除该项使用默认 `port + 1`）；`port=65535` 时无法自动推导，必须显式配置 `apps_port` |
| 集合导入返回 404 / 409 / 413 / 400 | 404：目标集合不存在且未勾选自动创建（`create=true`）；409 `collection_mode_mismatch`：导入文件模式与目标集合模式不一致；413：超过 `limits.max_import_bytes`（默认 50 MiB）或单条 payload 超过 `limits.max_payload_bytes`；400：文件格式非法、重复记录 ID、包含墓碑记录或载荷校验失败 |
| 托管应用重命名返回 409 `app_exists` / 删除返回 404 | 目标目录名已被占用（重新选择目标名称）；应用不存在或目录非法（含符号链接/缺少 `index.html`），检查 `apps/` 目录内容 |
| 审计日志看不到旧操作 | 审计行按 `retention.change_log_retention_days`（默认 30 天）由维护任务清理；另外删除集合会同步删除该集合的审计行，可用集合/操作/操作者筛选确认 |
| 管理台提示「无法连接本地服务」 | 确认 `serve` 在运行、访问的是正确地址与端口、浏览器未阻止本地请求；查看 `logs/dataroost.log` |
| 浏览器 400 `Invalid host header` | 访问使用的 Host 不在 `server.allowed_hosts`；把实际 IP/主机名加入配置并重启 |
| 登录 429 | 连续失败 5 次被锁定 30 秒；等待后重试；成功登录会清零计数 |
| 管理台写操作 403 | 缺少/错误的 `X-CSRF-Token`（刷新页面重新登录）或会话过期；集合白名单外的同步请求也返回 403（不泄露集合是否存在） |
| 管理端保存/删除/恢复 409 `rev_mismatch` | 记录已被其他客户端或另一个标签页修改；界面会显示服务器当前版本，加载最新/对比后再提交 |
| 客户端同步收到 `resync_required` | 墓碑已过保留期被清理或服务端从备份恢复导致游标失效；SDK 会自动全量重同步，本地未推送修改会保留为冲突副本，无需手工干预。检查 `tombstone_retention_days` 是否过短 |
| 推送结果 `payload_too_large` | 单条 payload 规范化后超过 `max_payload_bytes`（默认 512 KiB）；SDK 会将其标记为失败并停止自动重试，拆分/压缩数据后重新编辑该记录即可替换失败项 |
| 客户端 `strategy_required` | 本地与服务器都已有数据；必须在接入 UI 中显式选择 `merge` 或 `server-wins` |
| 同步 API 返回 401 且提示“访问令牌已过期” | 客户端 Token 已超过 `expires_at`；在管理台「客户端」点击「有效期」延长或改为永不过期，或吊销后删除并新建客户端 |
| 管理台 409 `client_expired` / `client_not_revoked` | 过期客户端不能轮换 Token，需先修改有效期；未吊销客户端不能删除，请先吊销再删除 |
| 数据库文件明显大于集合数据 | SQLite 删除后保留空闲页；停服后执行 `python3.12 -B -m dataroost vacuum` 回收空间，说明见 §6.3 |
| 配置文件报 `branding.name` / `branding.description` 错误 | `name` ≤ 32 字符、`description` ≤ 80 字符，须为非空单行文本且不能包含控制字符 |
| 首次接入后出现 `~conflict~` 记录 | `doc` 集合两侧都有不同修改时按协议生成冲突副本，属预期行为；核对内容后可在管理台删除不需要的副本 |
| 管理台 `/admin/` 返回 503 文本提示 | 静态资源未构建（仅开发仓库可能出现）；运行 `./scripts/build_frontend.sh` 后重启或刷新 |
| `restore` 报 schema 版本不一致 | 备份来自不同程序版本；使用对应版本恢复或按升级流程处理 |
| `check` 报数据库 WAL 非 wal | 数据库可能被其他进程以非 WAL 方式打开，或文件损坏；先停服并检查备份 |
| 目标环境 `runtime_gate.py` 失败 | 停止验收；保留完整报告；按架构文档的门禁降级路径评估（纯标准库 HTTP 降级），切勿安装或复制第三方包绕过门禁 |
| 日志出现 `无法写入日志文件` | 日志目录不可写；服务仍以控制台日志运行，修正数据目录权限后重启 |
| systemd 启动失败并提示尚未初始化 | 使用 `dataroost` 用户与 `--config /etc/dataroost/config.toml` 先执行 `init`；查看 `journalctl -u dataroost`；确认 `/var/lib/dataroost` 属主为 `dataroost` |
| Docker 容器反复重启 / unhealthy | `docker compose logs dataroost`：确认已执行 `docker compose run --rm dataroost init`、`deploy/docker/config/config.toml` 对 UID 10001 可读、端口映射（8654 与 8655）与 `allowed_hosts` 一致；`docker compose exec -T dataroost python3 -B -m dataroost check` 自检 |
| Docker 构建拉取基础镜像或 pip 失败 | 检查宿主机到镜像仓库/PyPI 的网络；可用 `PIP_INDEX_URL=<可用 PyPI 镜像> docker compose build`，或配置 Docker registry mirror 后重试 |
| AI 助手提示 `ai_not_configured` | 在管理台「AI 管理 → 模型配置」填写 OpenAI 兼容 `API Base URL`、模型列表和默认模型；保存后重试对话 |
| AI 助手返回 `502 ai_upstream_error` | 检查模型服务地址/端口、模型名是否正确，以及上游是否支持 OpenAI Chat Completions 的 `tools`/`tool_calls`；HTTPS 证书校验由 `[ai] tls_verify` / `ca_file` 控制，默认不校验，若开启校验或指定 CA 请确保证书链/主机名正确。详细错误消息会显示上游状态与返回信息 |
| AI 助手返回 `500 ai_tls_config_error` | `[ai] ca_file` 指向的 CA 文件不存在/不可读或不是合法 PEM；检查路径、文件权限（systemd 服务用户 `dataroost` 需可读）与配置后重启 |
| AI 助手长时间显示「处理中 / 分析中」 | 管理台会通过流式过程卡片实时显示模型分析轮次与工具调用状态、耗时，并约每 10 秒接收服务端心跳；单次上游模型请求超时为 120 秒（多轮工具调用可能依次超过该时长），超时或错误会显示失败提示并保留用户消息。请检查模型服务响应速度、网络连通性，以及日志中对应请求的错误 |
| AI 写入操作未生效 | 写入类工具只生成待确认操作，需在对话中点击「确认执行」；若 `base_rev` 已变化会返回 `409 rev_mismatch` 并标记操作失败，重新让 AI 读取最新记录后再操作 |

## 11. 安全提示

- 数据默认不加密：保护依赖主机账户权限（数据目录 `0700`、数据库/备份 `0600`）、磁盘加密与备份访问控制。
- 不要将管理台或 `/apps/` 暴露给不可信网络/用户；管理员密码请使用强口令并定期轮换 Token；不再使用的客户端先吊销再删除，临时接入可使用有效期限制暴露时间。托管应用虽运行在独立来源端口，仍建议只放置可信页面并限制 Token 集合白名单。
- 启用 AI 前请评估模型服务的数据外发范围（对话与工具结果可能包含记录数据）及 HTTPS 证书校验配置；默认 `ai.tls_verify=false` 不校验上游证书，生产或跨网络场景建议启用校验或配置私有 CA。
- 默认不开启 CORS；确需跨域时只列出确切来源，且管理 API 永不跨域。
- 备份文件包含完整数据（含明文 Token 哈希、客户端配置与有效期等，但不含 Token 明文与管理员密码明文），请妥善保管下载后的备份文件。
