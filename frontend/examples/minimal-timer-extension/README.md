# 最简定时同步验证插件（MV3）

一个最小化的浏览器扩展，用来验证 dataroost 的**定时同步**：Service Worker 使用 `chrome.alarms`
每 30 秒唤醒一次，通过 dataroost SDK 的 KV 门面完成「先写入本地 outbox → 推送 → 拉取」，
即使关闭弹窗也会在后台继续运行。

## 文件

- `manifest.json`：MV3 清单（仅申请 `storage`、`alarms` 与 `http://127.0.0.1:8654/*`）
- `config.js`：服务地址、客户端 Token、集合名、定时间隔（本地生成，已加入 `.gitignore`）
- `background.js`：Service Worker：初始化 KV 门面、创建 alarm、定时/启动/手动同步
- `popup.html` / `popup.css` / `popup.js`：点击扩展图标弹出的状态面板
- `icons/`：归栖 R 标识生成的 16/32/48/128px 扩展图标
- `vendor/dataroost-sync.esm.js`：同步 SDK ESM 文本产物

## 加载与验证

1. 确认 dataroost 服务正在 `http://127.0.0.1:8654` 运行。
2. 打开 Chrome / Edge 的扩展管理页（`chrome://extensions`），开启「开发者模式」。
3. 点击「加载已解压的扩展程序」，选择本目录
   `frontend/examples/minimal-timer-extension/`。
4. 点击工具栏中的扩展图标打开弹窗：
   - 首次打开会自动初始化集合并拉取服务端预置的 `ext.timer.demo` 数据；
   - 面板显示「定时同步次数」「上次定时触发」「上次同步」「当前数据」；
   - 等待约 30 秒，**不要点击任何按钮**：`定时同步次数` 会增加 1，`上次定时触发`
     变为新的时间；这两个值同时被推送到服务端，在管理台集合 `ext.timer.demo` 中可以看到
     `syncCount` 与 `lastTimerTick` 记录更新。
5. 验证拉取：在管理台把 `ext.timer.demo` 的 `serverNote` 记录改成任意内容，
   等待下一次定时同步（≤30 秒），弹窗里的 `serverNote` 会自动变为新值。
6. 也可以点击「立即同步一次」手动触发，手动同步不会增加定时次数。

## 说明

- Chrome 120+ 支持 `periodInMinutes: 0.5`（30 秒）；若浏览器内核较旧，会按其最小 1 分钟周期触发。
- Token 在 `config.js` 中仅用于本地验证，并且通过客户端白名单限制在 `ext.timer.demo` 集合；
  该文件不进入 Git。需要重新配置时复制 `config.example.js` 为 `config.js` 并填写。
- 若服务端口或地址改变，请同时修改 `config.js` 与 `manifest.json` 的 `host_permissions`。
- 调试：在 `chrome://extensions` 点击本扩展的「Service Worker」可查看后台日志（前缀 `[dataroost-timer]`）。
- SDK 状态保存在 `chrome.storage.local` 的 `dataroost:minimal-timer:state` 键中，
  弹窗状态摘要保存在 `dataroost:minimal-timer:status`。
