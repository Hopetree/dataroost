# @dataroost/admin

dataroost 管理台（Vue 3 + TypeScript + Vite + Element Plus + Pinia + Vue Router + `@tanstack/vue-query` + CodeMirror 6）。

## 开发

```bash
pnpm install --frozen-lockfile
pnpm run dev        # http://localhost:5173/admin/，/api 代理到 http://127.0.0.1:8654
pnpm run typecheck  # vue-tsc --noEmit
pnpm test           # Vitest + jsdom 单元测试
pnpm run build      # 类型检查并构建到 ../../server/dataroost/web/admin/
pnpm run test:e2e   # Playwright E2E（真实后端 + 构建后管理台 + 单 HTML 示例）
```

- `pnpm run test:e2e` 需要已构建后端静态资源（`server/dataroost/web/` 已提交构建产物，或先 `pnpm run build`）与可用的 Chromium/Chrome（`PLAYWRIGHT_CHANNEL=chrome` 使用已安装 Chrome；默认使用 Playwright 自带 Chromium，需 `pnpm exec playwright install chromium`）。
- E2E `e2e/global-setup.ts` 会在随机临时目录初始化管理员（密码 `e2e-password-123`）并启动真实后端（默认 `127.0.0.1:8899`，可用 `E2E_PORT` 覆盖），同时把 `frontend/examples/single-html/index.html` 托管到 `/apps/todo/`。

## 目录

```text
src/
├── api/          # http.ts（fetch 封装、ApiError、CSRF/401 处理）与按资源拆分的 API 模块、类型
├── components/   # JsonEditor（CodeMirror 6）、JsonDiff（@codemirror/merge）、OneTimeTokenDialog
├── layouts/      # AdminLayout（侧边栏 + 顶栏 + 主题切换：浅色/深色/跟随系统）
├── router/       # 路由与登录守卫
├── stores/       # Pinia：session（会话/CSRF 仅内存）、ui（侧边栏/主题模式偏好）
├── styles/       # 设计变量、Element Plus 主题覆盖、代码编辑器与暗色主题样式
├── utils/        # 格式化、JSON 工具、剪贴板、mutation_id 生成
├── views/        # 登录、概览、集合、记录列表/详情、版本历史、客户端、备份、设置、404
└── __tests__/    # Vitest 单元测试
e2e/              # Playwright E2E 与后端启动 global-setup
```

## 约束

- 所有请求使用相对路径 `/api/admin/...`，不写死协议/主机/端口。
- 无 CDN、在线字体、在线图标 API、远程 source map；字体为系统字体栈，图标为 `@element-plus/icons-vue` 内联 SVG。
- 构建产物仅包含 HTML / CSS / JS / SVG 文本，发布扫描会检查外链、字体、WASM、source map 等。
- 详细设计（查询键约定、冲突处理、幂等提交等）见 `docs/architecture.md` 第 8 节。
