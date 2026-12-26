# DataRoost 同步助手（单浏览器扩展示例）

> 通用接入说明、SDK 用法、定时同步与错误处理见 [浏览器扩展对接指南](../../../docs/integration-extension.md)。

合并后的唯一浏览器扩展示例，MV3，同时提供**显示页（Popup）**与**管理页（Options）**：

- **显示页**（点击扩展图标）：同步状态、定时同步次数、上次定时触发、上次同步、当前已同步的 KV 与 DOC 数据，以及「立即同步一次」和「打开管理页」入口。
- **管理页**（扩展选项页，或显示页中的「打开管理页」）：
  - 全部配置：服务地址 `baseUrl`、客户端 Token、KV 集合名 `collection`、DOC 集合名 `docCollection`、定时同步间隔（30 秒 / 1 分钟 / 5 分钟 / 15 分钟）；
  - 首次接入初始化：合并（推荐）/ 以服务器为准；
  - 手动同步、刷新状态、查看同步统计；
  - KV 数据管理：查看、写入/更新、删除当前 KV 集合的键值（通过 SDK 的 KV 门面与本地 outbox）；
  - DOC 数据管理：查看、写入/更新、删除当前 DOC 集合的 JSON 文档（通过 SDK 的 doc 集合适配器与本地 outbox）。
- **后台 Service Worker**：
  - 按配置的间隔用 `chrome.alarms` 定时同步；每次定时触发先写入 KV 的 `syncCount`（+1）与 `lastTimerTick`，同时更新 DOC 的 `extension-status` 文档（含触发方式、定时次数、定时时间与最近同步时间），再执行「拉取 → 推送 → 再拉取」，便于直观验证 KV 与 DOC 两种数据的变化；
  - 触发时机：扩展安装、浏览器启动、定时器、数据写入/删除后、显示页/管理页手动同步；
  - SDK 状态、outbox、游标持久化在 `chrome.storage.local`，Service Worker 被回收后自动恢复；
  - 首次安装会自动打开管理页，引导填写配置。

## 文件

```text
single-extension/
├── manifest.json      # MV3：storage + alarms；host_permissions 仅 http://127.0.0.1:8654/*
├── background.js      # Service Worker：配置、alarm、SDK KV 门面 + DOC 集合同步、消息协议
├── popup.html/css/js  # 显示页
├── options.html/css/js# 管理页（配置 + 初始化 + 同步状态 + KV/DOC 数据管理）
├── icons/             # 归栖 R 图标（16/32/48/128 PNG）
└── vendor/dataroost-sync.esm.js  # 同步 SDK ESM 文本产物
```

## 加载与配置

1. 确认 DataRoost 服务已启动（默认 `http://127.0.0.1:8654`）。
2. 在管理台「客户端」页创建 Token（或使用已有 Token），建议将集合白名单限制为要同步的两个集合（例如默认的 KV 集合 `ext.timer.demo` 与 DOC 集合 `ext.timer.doc`；如选择允许所有集合则无需单独配置）。
3. 打开 `chrome://extensions`，开启「开发者模式」，「加载已解压的扩展程序」选择本目录
   `frontend/examples/single-extension/`。
4. 安装后会自动打开管理页；也可以点击工具栏扩展图标 →「打开管理页」。
5. 在管理页「连接与定时配置」填写：
   - 服务地址：默认 `http://127.0.0.1:8654`
   - 客户端 Token：`dr_...`
   - KV 集合名：默认 `ext.timer.demo`
   - DOC 集合名：默认 `ext.timer.doc`（不能与 KV 集合同名）
   - 定时同步间隔：默认 30 秒（Chrome 120+ 支持 0.5 分钟；旧内核最小 1 分钟）
6. 点击「保存并连接」。配置保存在 `chrome.storage.local`（`dataroost:single:config`），不写死在页面代码中；保存后会重置定时器并立即同步（若本地为空、服务器已有数据会自动合并拉取）。

## 验证定时同步

- 打开显示页，可以看到「定时同步次数」为 `0`（或服务器记录中的已有值）。等待约 30 秒，**不要点击任何按钮**：
  - 「定时同步次数」自动 +1，「上次定时触发」更新为最新时间；
  - 这两个值会被推送到服务端，在管理台 KV 集合 `ext.timer.demo` 中可以看到 `syncCount` 与 `lastTimerTick` 记录更新；
  - 管理台 DOC 集合 `ext.timer.doc` 中的 `extension-status` 文档每次同步都会产生新的 `rev` / `seq`，可在记录详情与版本历史中观察数据变化。
- 验证拉取：在管理台把 KV 集合的 `serverNote` 改成任意内容，等待下一次定时同步（≤ 30 秒），显示页与管理页的数据列表会自动出现新值。
- 验证 DOC 推送：在管理页「数据管理（DOC 文档）」填写记录 ID（例如 `note-001`）与 JSON 载荷并写入，可在管理台 `ext.timer.doc` 中看到新文档；在管理台直接修改该文档后，等待下一次同步也能拉回扩展显示。
- 关闭显示页不影响后台定时同步（由 `chrome.alarms` + Service Worker 驱动）。
- 「立即同步一次 / 立即同步」是手动触发，不会增加定时同步次数。

## 其他说明

- `manifest.json` 仅申请 `storage`、`alarms` 和 `http://127.0.0.1:8654/*` 权限；若服务地址或端口变化，需要同时修改 `manifest.json` 的 `host_permissions` 后在扩展管理页重新加载。
- 首次接入时如果本地和服务器都有数据，同步会停在「待初始化」状态，需要在管理页显式选择「合并」或「以服务器为准」；不会静默覆盖。
- Token 只保存在当前浏览器扩展的本地存储中；`vendor/dataroost-sync.esm.js` 会在执行 `./scripts/build_frontend.sh` 时更新。
- 调试：在 `chrome://extensions` 点击本扩展的「Service Worker」打开控制台，日志前缀为 `[DataRoost]`。
- 本地存储键：
  - `dataroost:single:config`：连接与定时配置；
  - `dataroost:single:state`：KV 集合的 SDK 同步状态（records / outbox / cursors / meta）；
  - `dataroost:single:doc-state`：DOC 集合的 SDK 同步状态；
  - `dataroost:single:status`：显示页与管理页共用的状态摘要。
