# dataroost 浏览器扩展示例（MV3）

演示如何用 `chromeStorage` 适配器 + `createSyncedStorage` KV 门面 + `createExtensionSync` 触发封装，在 MV3 Service Worker 中同步扩展设置。

## 目录

```text
manifest.json     MV3 清单：permissions storage/alarms；host_permissions 仅 http://127.0.0.1:8654/*
background.js     Service Worker：创建 SDK 客户端、监听安装/启动/alarm/storage 变化、处理选项页消息
options.html/css/js  选项页：连接配置、初始化策略、立即同步、KV 数据编辑
vendor/dataroost-sync.esm.js  构建产物（由 scripts/build_frontend.sh 复制）
```

## 加载

1. 先在仓库根目录运行 `./scripts/build_frontend.sh`（生成 SDK 产物并复制到 `vendor/`）。
2. 启动 dataroost 服务（默认 `http://127.0.0.1:8654`），在管理台「客户端与 Token」页创建 Token（建议选择“仅允许指定集合”并添加 `ext.example.settings`）。
3. Chromium 系浏览器打开扩展管理页，开启开发者模式，选择「加载已解压的扩展程序」，选择本目录。
4. 点击扩展图标（或扩展详情 → 扩展程序选项）打开选项页，填写服务地址、Token、集合名并保存。
5. 首次接入点击「初始化 · 合并（推荐）」；如果本地与服务器都有数据，必须显式选择策略。
6. 在「扩展数据（KV 门面）」中写入/删除 key/value，点击「立即同步」，另一台客户端或管理台集合记录中应能看到对应记录。

## 说明与约束

- `manifest.json` 的 `host_permissions` 仅包含 `http://127.0.0.1:8654/*`。若服务配置了其他地址/端口，需要同时修改清单中的主机权限；跨域访问还要求在服务端 `cors_allowed_origins` 中允许该扩展来源（或使用默认同源/管理台配置）。
- SDK 状态保存在 `chrome.storage.local` 的保留键 `dataroost:example:state` 中，配置与状态摘要分别在 `dataroost:example:config`、`dataroost:example:status`，与业务数据隔离。
- 业务键值通过 KV 门面读写；不支持直接读取其他第三方扩展的 `chrome.storage`。
- Service Worker 被浏览器回收后，启动/闹钟/存储变化事件会重新唤醒并注册监听器；`outbox` 与游标均已持久化，不会因常驻内存丢失。
- 触发封装同时支持 MV2 后台页；若目标 UOS 浏览器只支持 MV2，可把 `manifest.json` 调整为 MV2 后台脚本形式并打包同一 SDK 产物。
