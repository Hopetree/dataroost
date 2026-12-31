# Roost Todo — DataRoost 单 HTML 示例

> 通用接入说明、SDK 用法、托管与 CORS 配置见 [单 HTML 应用对接指南](../../../docs/integration-html.md)。

一个无构建步骤、无外部资源的单 HTML 待办应用，演示通过 DataRoost 同步 SDK 实现离线可用与双向同步。

## 运行

1. 启动 DataRoost 服务（默认 `http://127.0.0.1:8654`）。
2. 将本目录的 `index.html` 与可选的 `app.json`（托管应用元数据）复制到数据目录的 `apps/todo/` 下：

   ```bash
   mkdir -p ~/.local/share/dataroost/apps/todo
   cp index.html ~/.local/share/dataroost/apps/todo/index.html
   cp app.json ~/.local/share/dataroost/apps/todo/app.json
   ```

   `app.json` 会在管理台「托管应用」中展示标题、描述、分类（示例）、标签（待办 / 单 HTML / 离线同步）、图标、徽标与精选标记；不复制也能运行，只是回退到 HTML `<title>` 与 `<meta name="description">`。

3. 在管理台「客户端」创建一个应用 Token（允许集合 `demo.todo` 或全部集合）。
4. 打开 `http://127.0.0.1:8655/apps/todo/`（托管应用独立来源；旧 `8654` 地址会自动跳转），粘贴 Token 并保存。

## 功能

- 页面通过 `<script src="/sdk/dataroost-sync.iife.js"></script>` 加载 SDK，使用 IndexedDB 适配器（`roost-todo-demo`）。
- 集合 `demo.todo`（`doc` 模式），记录 ID `board`，文档结构：

  ```json
  {
    "title": "我的待办",
    "tasks": [{ "id": "task-xxx", "text": "第一项", "done": false, "createdAt": "..." }]
  }
  ```

- 每次增删改待办都先本地持久化（值 + outbox + base_rev），随后防抖自动同步；支持手动「立即同步」。
- 首次接入若本地与服务器都已有数据，会要求显式选择「合并（推荐）」或「以服务器为准（丢弃本地）」。
- 离线时修改保存在本地队列，恢复联网后自动同步；状态栏显示记录数、墓碑数、待推送数、失败数与游标 `seq`。
- 当本地文档修改与服务器较新版本冲突时，SDK 会把本地内容保存为 `~conflict~` 冲突副本并上传，页面采用服务器版本，并在「冲突与冲突副本」面板展示冲突详情。
- 更换 Token 会清除本地应用配置并重新进入连接流程（不删除 IndexedDB 中的同步状态）。
- 存储：应用 Token 保存在浏览器 `localStorage` 的 `dataroost.demo.token`，同步状态保存在 IndexedDB。
