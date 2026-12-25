# 贡献指南

感谢你考虑为 DataRoost 做贡献！DataRoost 是一个本地优先的个人 JSON 数据同步服务，欢迎 bug 报告、文档改进、测试补充与功能建议。参与前请先阅读本指南与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 开始之前

- 对于较大的功能或协议变更，请先开 Issue 讨论，说明使用场景、对同步协议/管理 API/存储 schema 的影响，以及是否仍满足运行环境二进制门禁。
- 本项目有**不可协商的运行环境约束**（详见 [docs/architecture.md](docs/architecture.md)）：
  - 运行期 Python 代码只允许导入标准库 + `starlette` + `uvicorn`；
  - 不允许第三方二进制依赖、原生扩展、外部进程调用（`subprocess`、`ctypes`、`cffi`、`os.system`、`os.exec*`、`os.spawn*` 等）；
  - 前端产物只能是纯文本静态资源，无 CDN / 在线字体 / 在线图标 / WASM / 远程 source map。
- 任何 PR 都不能通过绕过门禁的方式“修复”问题。

## 开发流程

1. Fork 仓库并从 `main` 创建分支（例如 `feat/kv-batch-api`、`fix/resync-watermark`）。
2. 按 [docs/development.md](docs/development.md) 准备环境并实现改动。
3. 为新行为添加/更新测试：
   - 领域/协议/API/storage/维护/CLI 改动 → `tests/` 下的 pytest 测试；
   - 同步 SDK 改动 → `frontend/sync-sdk/tests/`（含真实后端集成测试）；
   - 管理台改动 → `frontend/admin/src/__tests__/` 并确保 `pnpm run typecheck`、`pnpm run build` 通过。
4. 同步更新相关文档：`docs/protocol.md`（协议/API 变化）、`docs/architecture.md`（设计取舍）、`docs/runbook.md`（运维行为）、`CHANGELOG.md`。
5. 本地运行全部检查（或使用脚本）：

   ```bash
   PYTHONPATH=server .venv/bin/python -m pytest -q
   (cd frontend/admin && pnpm run typecheck && pnpm test && pnpm build)
   (cd frontend/sync-sdk && pnpm run typecheck && pnpm test && pnpm build)
   python3.12 -B tools/build_release.py
   ```

   若修改了运行期 Python 或前端产物，请额外对发布目录运行 `python3.12 -B tools/runtime_gate.py --root dist/dataroost-<version>`。
6. 提交 Pull Request，描述改动动机、实现要点、测试结果以及是否更新了文档。

## 提交信息约定

使用 [Conventional Commits](https://www.conventionalcommits.org/) 风格：

```text
<type>(<scope>): <subject>

[optional body]
```

示例：

- `feat(sync): add kv superseded status for stale writes`
- `fix(admin): show current record on rev_mismatch`
- `docs(protocol): clarify resync watermark semantics`
- `test(sdk): cover lost-response idempotency retry`
- `chore(release): prepare 0.1.0`

常用 type：`feat`、`fix`、`docs`、`test`、`refactor`、`perf`、`build`、`ci`、`chore`。

## 代码风格

- Python：遵循 PEP 8，`ruff` 配置见 `pyproject.toml`；类型标注清晰；领域逻辑不依赖 Starlette；SQL 参数化。
- TypeScript / Vue：严格模式（`noUnusedLocals`、`strict`）；管理台使用 `<script setup lang="ts">` 与 Composition API；无在线资源；SDK 不引入框架依赖。
- 文档：中文为主，代码标识符/路径保持英文；协议与 API 变更必须与实现保持一致。

## 报告问题

- Bug 报告请使用 Issue 模板，尽量附上：复现步骤、期望/实际结果、`python3.12 -B -m dataroost check` 输出、`runtime_gate.py` 报告（如相关）、服务版本与（如可公开）相关日志片段。
- **不要**在 Issue / PR / 日志中粘贴访问 Token、管理员密码、Cookie 或未脱敏的备份文件。
- 安全漏洞请按 [SECURITY.md](SECURITY.md) 私下报告，不要直接公开 Issue。

## 许可

提交贡献即表示你同意以 [MIT License](LICENSE) 授权你的贡献。
