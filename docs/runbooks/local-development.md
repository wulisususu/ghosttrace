# 本地开发与部署（无 Docker）

开发环境不需要、也不使用 Docker。PostgreSQL 由 `pgserver`（随 Python 依赖安装的 PostgreSQL 16 二进制）在临时目录启动。

## 1. 环境

| 组件 | 版本 | 说明 |
|---|---|---|
| Python | 3.12 | `uv` 0.13.7 管理，依赖锁在 `uv.lock`（工作区：GhostTrace + `examples/customer-support-agent`） |
| Node.js | ≥20（开发用 24） | 前端依赖锁在 `apps/web/pnpm-lock.yaml`，pnpm 10.17.1 |
| PostgreSQL | 16（pgserver） | 也可用外部库：`GHOSTTRACE_TEST_DATABASE_URL=postgresql://…` |

```bash
uv sync --all-packages --locked
cd apps/web && pnpm install --frozen-lockfile && cd -
make bootstrap        # 环境检查，不会覆盖 .env 或数据
```

## 2. 常用命令

| 命令 | 作用 |
|---|---|
| `make lint` / `make typecheck` | ruff / mypy（`src/ghosttrace` 与靶场源码） |
| `make test` | 全部后端测试（真实 PostgreSQL 16；标记为 `docker` 的测试需要真实 Lab，CI 中排除） |
| `make test-unit` / `test-upstream` / `test-integration` / `test-security` | 分组运行 |
| `make test-web` | 前端 typecheck + Vitest |
| `make web-build` | 构建控制台到 `apps/web/dist`（API 进程会直接托管） |
| `make openapi` | 重新导出 `docs/api/openapi.json`；之后在 `apps/web` 运行 `pnpm gen:api` 更新前端类型 |
| `make ledger` | 来源头检查 + 沿用比例（全树与 §2.3 核心范围两种口径） |
| `make audit` | pip-audit + pnpm audit + 密钥扫描 |
| `make preview` | 本地预览（见下） |

## 3. 本地预览 `make preview`

`scripts/dev_preview.py` 会：

1. 在 `var/dev-preview/pgdata` 启动 PostgreSQL，执行 Alembic 迁移；
2. 生成随机的 admin / ingest / 会话 / Runner 注册密钥，保存在 `var/dev-preview/*.secret`（权限 600，git 忽略）；
3. 用**脚本化模型**驱动靶场 Agent（真实 Order API、MCP、AI Aegis 守卫与 OpenTelemetry），注入 GT-F001（实验仓库中的真实故障代码）和 GT-F004；
4. 运行规则诊断，用**模拟 Runner** 跑复现和验证（结果全部标 `SIMULATED`，永远不是 `verified`）；
5. 在 `http://127.0.0.1:8080` 提供 API 与控制台（`--port` 可改），`--fresh` 重建数据。

预览只用于开发与界面检查，不能作为任何能力的验收证据。

## 4. 前端开发

```bash
make preview                     # 终端 1：后端（8080）
cd apps/web && pnpm dev          # 终端 2：Vite 5173，/api 代理到 8080
```

前端类型来自 OpenAPI（`src/api/schema.d.ts`，openapi-typescript 生成），后端接口变更后先 `make openapi` 再 `pnpm gen:api`；`tests/integration/test_overview_and_cli.py::test_committed_openapi_matches_the_app` 会在 OpenAPI 与代码不一致时失败。

## 5. 数据库迁移

```bash
DATABASE_URL=postgresql+asyncpg://… .venv/bin/python -m ghosttrace.cli migrate
```

迁移脚本在 `src/ghosttrace/db/migrations/`；`tests/integration/test_migrations.py` 验证 upgrade/downgrade 与模型一致。

## 6. 提交前检查

```bash
make lint typecheck test test-web ledger audit
```

CI（`.github/workflows/ci.yml`）执行同样的检查，且不依赖 Docker。
