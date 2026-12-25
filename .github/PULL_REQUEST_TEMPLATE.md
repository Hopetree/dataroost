## 变更说明

<!-- 说明这个 PR 做了什么、为什么需要它。关联相关 Issue：Closes #... -->

## 变更类型

- [ ] 新功能（feat）
- [ ] 缺陷修复（fix）
- [ ] 文档（docs）
- [ ] 测试（test）
- [ ] 重构 / 性能（refactor / perf）
- [ ] 构建 / CI / 发布（build / ci / chore）

## 运行环境门禁检查

- [ ] 运行期 Python 代码只导入标准库 + `starlette` + `uvicorn`（或包内相对导入）
- [ ] 未引入 `subprocess`、`ctypes`、`cffi`、`os.system`/`exec*`/`spawn*` 等外部进程或原生加载调用
- [ ] 前端产物为纯文本，无 CDN / 在线字体 / 在线图标 / WASM / 远程 source map
- [ ] 如涉及发布内容，已运行 `python3.12 -B tools/build_release.py` 并通过扫描与 `runtime_gate.py`

## 验证情况

<!-- 列出你运行的命令与结果，例如： -->
- [ ] `PYTHONPATH=server python -m pytest -q`
- [ ] `cd frontend/admin && pnpm run typecheck && pnpm test && pnpm build`
- [ ] `cd frontend/sync-sdk && pnpm run typecheck && pnpm test && pnpm build`
- [ ] 如涉及管理台/示例：`pnpm run test:e2e`（Playwright）
- [ ] 如涉及协议/API/运维行为：已更新 `docs/protocol.md` / `docs/architecture.md` / `docs/runbook.md` 与 `CHANGELOG.md`

## 补充说明

<!-- 架构取舍、迁移影响、兼容性说明、截图等（不要包含 Token/密码等敏感信息） -->
