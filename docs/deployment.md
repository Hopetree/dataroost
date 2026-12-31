# DataRoost 部署指南

本文档提供两种单机部署方式：

- **systemd 系统服务**：适合 Linux 主机直接运行发布包，进程由 systemd 托管并开机自启。
- **Docker / Docker Compose**：适合已有 Docker 的主机，使用非 root 容器与只读配置挂载。

两种方式都保持 DataRoost 的单进程、单用户模型：SQLite 数据库位于持久化数据目录，服务只依赖 Python 3.12 标准库 + `starlette==1.10.0` + `uvicorn==0.58.0`，不调用外部二进制程序。

> 发布包内对应文件：`DEPLOYMENT.md`、`deploy/systemd/dataroost.service`、`deploy/systemd/config.example.toml`。
> Docker 相关文件（`Dockerfile`、`docker-compose.yml`、`.dockerignore`、`deploy/docker/config/config.toml.example`）位于代码仓库中，Docker 部署请从仓库构建镜像。

## 1. systemd 系统服务部署

以下示例使用 `/opt/dataroost` 作为程序目录、`/etc/dataroost/config.toml` 作为配置、`/var/lib/dataroost` 作为数据目录，与 `deploy/systemd/dataroost.service` 中的路径一致。

### 1.1 前置条件

- Linux 主机，systemd 版本支持 `StateDirectory=` / `ConfigurationDirectory=`（systemd 235+）。
- `/usr/bin/python3.12` 可用，并已安装固定版本依赖 `starlette==1.10.0`、`uvicorn==0.58.0`。
  - 如 Python 路径不同（例如 `/usr/local/bin/python3.12`），编辑 `dataroost.service` 的 `ExecStart=` 后重新执行 `systemctl daemon-reload`。
- 执行以下命令需要 root 权限（`sudo`）。

### 1.2 安装步骤

```bash
# 1) 创建专用系统用户（已存在时跳过）
sudo useradd --system --user-group --home-dir /var/lib/dataroost \
  --no-create-home --shell /usr/sbin/nologin dataroost

# 2) 解压发布包并建立稳定入口 /opt/dataroost
sudo tar -xzf dataroost-0.6.0.tar.gz -C /opt
sudo ln -sfn /opt/dataroost-0.6.0 /opt/dataroost

# 3) 准备数据目录、配置目录与配置模板
sudo install -d -o dataroost -g dataroost -m 0700 /var/lib/dataroost
sudo install -d -o root -g root -m 0755 /etc/dataroost
sudo install -o root -g dataroost -m 0640 \
  /opt/dataroost/deploy/systemd/config.example.toml /etc/dataroost/config.toml
# 按需编辑 /etc/dataroost/config.toml（局域网/TLS/平台标识等）

# 4) 安装并启用 systemd 单元
sudo install -m 0644 /opt/dataroost/deploy/systemd/dataroost.service \
  /etc/systemd/system/dataroost.service
sudo systemctl daemon-reload

# 5) 以服务用户初始化管理员密码（交互输入；至少 8 个字符；无默认密码）
sudo -u dataroost env PYTHONPATH=/opt/dataroost \
  /usr/bin/python3.12 -B -m dataroost --config /etc/dataroost/config.toml init

# 6) 启动并设置开机自启
sudo systemctl enable --now dataroost
sudo systemctl status dataroost --no-pager

# 7) 验证（主端口与托管应用端口）
curl http://127.0.0.1:8654/api/v1/health
curl http://127.0.0.1:8655/api/v1/health
```

浏览器打开 `http://127.0.0.1:8654/admin/` 登录管理台；托管应用通过 `http://127.0.0.1:8655/apps/<name>/` 访问（旧主端口 `/apps/...` 地址会自动跳转）。

> 如果使用代码仓库而不是发布包，请把 `/opt/dataroost/deploy/systemd/...` 替换为仓库内的 `deploy/systemd/...` 路径。
> 自动初始化（例如脚本环境）可在上述 `init` 命令后追加 `--password-stdin` 并通过标准输入传入密码：
> `printf '%s\n' "$ADMIN_PASSWORD" | sudo -u dataroost env PYTHONPATH=/opt/dataroost /usr/bin/python3.12 -B -m dataroost --config /etc/dataroost/config.toml init --password-stdin`
> 注意不要把密码写入命令行参数、日志或 shell 历史。

### 1.3 权限与目录说明

- `dataroost` 系统用户运行服务，不直接以 root 运行。
- `/var/lib/dataroost`：数据目录（`0700 dataroost:dataroost`），包含 `dataroost.db`、`backups/`、`apps/`、`logs/`。systemd 的 `StateDirectory=dataroost` 会创建并维护该目录；即使 `ProtectSystem=strict`，该目录仍可写。
- `/etc/dataroost/config.toml`：配置由 root 持有、`dataroost` 组只读（`0640 root:dataroost`）。systemd 单元设置 `ConfigurationDirectory=dataroost` 并使用 `ConfigurationDirectoryMode=0755`，目录本身可遍历，文件内容仅 root 与 `dataroost` 组可读。
- 单元包含 `NoNewPrivileges=true`、`PrivateTmp=true`、`ProtectSystem=strict`、`ProtectHome=true`、`UMask=0077` 等加固项；服务只需要读取 `/opt/dataroost` 与 `/etc/dataroost`，写入 `/var/lib/dataroost`。
- 服务读取 `XDG_CONFIG_HOME=/etc`、`XDG_DATA_HOME=/var/lib`，默认配置路径为 `/etc/dataroost/config.toml`，默认数据目录为 `/var/lib/dataroost`；配置模板中显式写出了 `data_dir = "/var/lib/dataroost"`。

### 1.4 启停、日志与常用命令

```bash
sudo systemctl start dataroost
sudo systemctl stop dataroost
sudo systemctl restart dataroost
sudo systemctl status dataroost

# 实时日志（服务自身日志也写入 /var/lib/dataroost/logs/dataroost.log）
journalctl -u dataroost -f
```

使用服务用户的同一环境执行 CLI 子命令：

```bash
CLI='sudo -u dataroost env PYTHONPATH=/opt/dataroost /usr/bin/python3.12 -B -m dataroost --config /etc/dataroost/config.toml'

# 自检
$CLI check
# 手动备份
$CLI backup
# 创建客户端 Token（示例）
$CLI create-token --name demo-app --kind app --expires-in-days 30
# 重置管理员密码（会使现有管理会话失效）
$CLI init --reset-password
```

恢复备份前必须先停止服务：

```bash
sudo systemctl stop dataroost
sudo -u dataroost env PYTHONPATH=/opt/dataroost /usr/bin/python3.12 -B -m dataroost \
  --config /etc/dataroost/config.toml restore /var/lib/dataroost/backups/dataroost-YYYYMMDDTHHMMSSZ.db --yes
sudo systemctl start dataroost
```

需要压缩数据库回收删除产生的空闲页时（同样必须先停止服务，详见 RUNBOOK §6.3）：

```bash
sudo systemctl stop dataroost
sudo -u dataroost env PYTHONPATH=/opt/dataroost /usr/bin/python3.12 -B -m dataroost \
  --config /etc/dataroost/config.toml vacuum
sudo systemctl start dataroost
```

### 1.5 局域网访问与 TLS

systemd 配置模板默认只监听 `127.0.0.1` 的 8654（主端口）与 8655（托管应用端口），且只信任 `127.0.0.1` / `localhost`。需要局域网访问时编辑 `/etc/dataroost/config.toml`：

```toml
[server]
host = "0.0.0.0"
port = 8654
apps_port = 8655                    # 托管应用独立来源端口，需与 port 不同并同步放行/映射
# apps_public_url = "http://192.168.1.50:8655"  # 反代或外部端口映射时公布的实际托管应用来源
allowed_hosts = ["127.0.0.1", "localhost", "192.168.1.50", "dataroost.lan"]
tls_certfile = "/etc/dataroost/tls/cert.pem"
tls_keyfile = "/etc/dataroost/tls/key.pem"
```

- `allowed_hosts` 必须包含客户端实际访问使用的 IP / 域名，否则返回 400 `Invalid host header`。
- 需要同时开放 `port`（管理台/管理 API/同步 API）与 `apps_port`（`/apps/*`、`/sdk/*`、同源 `/api/v1/*` 与公开 `/api/branding`，默认 8655）两个端口；TLS 证书对两个端口同时生效。
- AI 上游证书校验可在 `[ai]` 配置：`tls_verify = true` 使用系统 CA，或 `ca_file = "/etc/dataroost/private-ca.pem"` 使用私有 CA（配置后即启用校验）；默认 `false` 兼容自签内网模型但存在中间人风险。
- 证书与私钥需自行准备；私钥建议 `0640 root:dataroost`，并确保所在目录可被 `dataroost` 用户遍历读取。
- 修改配置后执行 `sudo systemctl restart dataroost`。启用 TLS 后管理台使用 `https://` 访问。

### 1.6 升级与卸载

```bash
# 升级（保留 /etc/dataroost 与 /var/lib/dataroost）
sudo systemctl stop dataroost
sudo tar -xzf dataroost-0.6.0.tar.gz -C /opt
sudo ln -sfn /opt/dataroost-0.6.0 /opt/dataroost
# 可按需运行新版本门禁与 check；启动时若 schema 需要迁移会自动生成 pre-migrate-* 备份
sudo systemctl start dataroost
curl http://127.0.0.1:8654/api/v1/health
curl http://127.0.0.1:8655/api/v1/health
```

```bash
# 卸载服务（数据与配置是否删除请按需决定）
sudo systemctl disable --now dataroost
sudo rm -f /etc/systemd/system/dataroost.service
sudo systemctl daemon-reload
# 确认不再需要后，可再删除：
# sudo rm -rf /etc/dataroost /var/lib/dataroost /opt/dataroost-0.6.0 /opt/dataroost
# sudo userdel dataroost; sudo groupdel dataroost
```

## 2. Docker / Docker Compose 部署

### 2.1 前置条件

- 已安装 Docker Engine 与 Docker Compose v2（`docker compose version` 可用）。
- 主机可访问基础镜像仓库（`python:3.12-slim-bookworm`）与 PyPI（或通过 `PIP_INDEX_URL` 指定可用的 PyPI 镜像）。
- 从代码仓库构建镜像（仓库中已包含构建后的管理台与 SDK 静态产物，无需在宿主机安装 Node.js / pnpm）：

```bash
git clone https://github.com/Hopetree/dataroost.git
cd dataroost
```

### 2.2 配置

```bash
cp deploy/docker/config/config.toml.example deploy/docker/config/config.toml
# 按需编辑 deploy/docker/config/config.toml
```

- Compose 会把 `deploy/docker/config/` 目录**只读**挂载到容器内 `/config/dataroost/`，因此容器读取的配置路径是 `/config/dataroost/config.toml`。
- `deploy/docker/config/config.toml`、`*.pem`、`*.key` 与 `tls/` 已加入 `.gitignore`；请勿把真实配置或证书提交到仓库。
- 配置文件需对容器内 UID **10001** 可读（`cp` 默认权限通常为 `0644`）。
- 容器内数据目录固定为 `/data/dataroost`（挂载命名卷 `dataroost-data` 到 `/data`）；如修改 `[paths].data_dir`，也必须位于 `/data` 之下，否则容器重建后数据不会保留。

### 2.3 构建、初始化与启动

```bash
# 可选：使用 PyPI 镜像构建
# PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ docker compose build
docker compose build

# 首次初始化：创建数据库与管理员密码（交互输入；至少 8 个字符）
docker compose run --rm dataroost init

# 启动容器并设置自动重启（除手动停止外）
docker compose up -d

# 查看容器与健康检查状态（等待状态变为 healthy）
docker compose ps
docker compose logs --tail=50 dataroost

# 验证（主端口与托管应用端口）
curl http://127.0.0.1:8654/api/v1/health
curl http://127.0.0.1:8655/api/v1/health
```

浏览器打开 `http://127.0.0.1:8654/admin/` 登录管理台；托管应用通过 `http://127.0.0.1:8655/apps/<name>/` 访问。

- 自动化初始化：
  ```bash
  printf '%s\n' "$ADMIN_PASSWORD" | docker compose run --rm -T dataroost init --password-stdin
  ```
- 容器内进程以非 root 用户 `dataroost`（UID/GID 10001）运行；镜像只包含 Python 3.12、固定依赖、DataRoost 包与构建后的静态资源。
- 镜像内置 `HEALTHCHECK`，每 30 秒访问容器内 `http://127.0.0.1:8654/api/v1/health`。
- 默认端口映射只绑定宿主机回环地址 `127.0.0.1:8654` 与 `127.0.0.1:8655`，不会自动暴露到局域网。

### 2.4 配置变量（可选）

可在命令行前导出，或写入仓库根目录的 `.env`（Compose 会自动读取；`.env` 已忽略）：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATAROOST_VERSION` | `0.6.0` | 镜像标签 `dataroost:<version>` |
| `DATAROOST_PORT` | `8654` | 宿主机回环映射端口（容器内始终监听 8654） |
| `DATAROOST_APPS_PORT` | `8655` | 托管应用来源宿主机映射端口（容器内始终监听 8655；与主端口不同源） |
| `DATAROOST_CONFIG_DIR` | `./deploy/docker/config` | 宿主机配置目录，挂载到 `/config/dataroost:ro` |
| `DATAROOST_VOLUME_NAME` | `dataroost-data` | 持久化数据卷名 |
| `PIP_INDEX_URL` | `https://pypi.org/simple` | 构建镜像时传给 pip 的索引地址 |

### 2.5 日常运维

```bash
# 自检（exec 直接执行命令，不经过镜像 ENTRYPOINT，因此需写完整的 python3 -B -m dataroost 前缀）
docker compose exec -T dataroost python3 -B -m dataroost check
# 手动备份（写入 /data/dataroost/backups/，同时也可在管理台下载）
docker compose exec -T dataroost python3 -B -m dataroost backup
# 创建客户端 Token
docker compose exec -T dataroost python3 -B -m dataroost create-token --name demo-app --kind app --expires-in-days 30
# 重置管理员密码（使现有管理会话失效）
docker compose run --rm dataroost init --reset-password
```

> `create-token` 与 `init --password-stdin` 的敏感输出/输入请遵守与 systemd 方式相同的安全要求，不要写入 shell 历史或公开日志。

恢复备份前先停止服务，再使用一次性容器执行 `restore`：

```bash
docker compose stop dataroost
docker compose run --rm dataroost restore /data/dataroost/backups/dataroost-YYYYMMDDTHHMMSSZ.db --yes
docker compose start dataroost
```

回收数据库空闲页（需先停止服务，详见 RUNBOOK §6.3）：

```bash
docker compose stop dataroost
docker compose run --rm dataroost vacuum
docker compose start dataroost
```

从宿主机拷贝备份文件（可选，容器需正在运行）：

```bash
# 备份文件位于数据卷 dataroost-data 的 /data/dataroost/backups/ 下
docker compose cp dataroost:/data/dataroost/backups ./backup-copy
```

> 也可以直接在管理台「备份」页下载备份；长期归档建议定期把 `./backup-copy` 转存到受控备份位置。

### 2.6 局域网访问与 TLS

默认仅发布到宿主 `127.0.0.1`。需要局域网访问时：

1. 修改 `docker-compose.yml` 的端口映射为 `"8654:8654"` 与 `"8655:8655"`（或绑定明确的内网 IP，例如 `"192.168.1.50:8654:8654"`、`"192.168.1.50:8655:8655"`）。
2. 在 `deploy/docker/config/config.toml` 的 `allowed_hosts` 加入客户端实际使用的 IP / 域名。
3. 按需配置 TLS：推荐由宿主机反向代理终止 TLS 后转发到 `127.0.0.1:8654`（管理台/同步 API）与 `127.0.0.1:8655`（托管应用来源）；通过反向代理或非默认外部端口访问时，可在配置中设置 `server.apps_public_url` 为实际外部托管应用来源。如使用 DataRoost 内置 TLS，需要把证书/私钥放入 `deploy/docker/config/tls/` 并确保容器内 UID 10001 可读，同时按 `config.toml` 注释配置 `tls_certfile` / `tls_keyfile`。启用内置 TLS 后，镜像默认的 HTTP 健康检查会失败，请在 Compose 中覆盖 `healthcheck`，或优先使用反向代理方案。

> 管理 API 与管理台永远同源、不开启 CORS；托管应用来源（默认 8655）与主端口不同源且不挂载管理 API；需要外部来源的单 HTML 应用调用同步 API 时，仅在 `[server].cors_allowed_origins` 中列出确切来源。不要把未加 TLS 与 `allowed_hosts` 限制的端口直接暴露到不可信网络。

### 2.7 升级、停止与清理

```bash
# 升级：拉取新代码、重新构建镜像并强制重建容器（数据卷与配置保留）
git pull
docker compose build --pull
docker compose up -d --force-recreate
docker compose ps
curl http://127.0.0.1:8654/api/v1/health

# 停止但保留数据卷
docker compose down

# 停止并删除数据卷（会永久删除数据库、备份与托管应用）
docker compose down -v
```

启动时如果数据库需要迁移，会先在 `/data/dataroost/backups/` 生成 `pre-migrate-*` 备份再执行迁移。升级前建议额外执行一次 `docker compose exec -T dataroost python3 -B -m dataroost backup`。

## 3. 两种部署方式共同注意事项

- 服务为单进程模型，不要在同一个数据目录上同时启动两个 `serve` 进程（包括 systemd 与 Docker 指向同一数据目录）。
- 托管应用运行在独立来源端口 `server.apps_port`（默认 8655），与主端口管理台（默认 8654）不同源且不挂载管理 API/AI API；仍建议只放置可信自有 HTML 应用；使用 HTTPS 时 Cookie 自动带 `Secure`。
- AI 上游 HTTPS 校验由 `[ai] tls_verify` / `ca_file` 控制，默认关闭（兼容自签内网模型）；跨网络或生产模型服务建议启用校验或配置私有 CA。
- 默认只监听/发布 `127.0.0.1` 且只信任 `127.0.0.1`/`localhost` 的 Host 头；任何局域网或反代访问都必须同步配置 `allowed_hosts`。
- 数据库与备份默认不加密，请依赖专用系统用户/容器用户、目录权限、磁盘加密与备份访问控制保护数据。
- 常用运维命令（备份、恢复、Token、密码重置、升级）的通用行为见 `docs/runbook.md`（发布包内为 `RUNBOOK.md`）。
