# Implementation Plan — P0 写接口在响应前提交事务

> 分支 `fix/transaction-commit-before-response`，从 `integration/2026-11-26`（`7c20b2e`）切出，修复后合并回集成分支。

- [x] 0. 审计：用 `create_app()` 的真实路由表列出全部 48 个非 GET 路由及其会话作用域（见 requirements.md）
- [x] 1. 编写测试（路由守卫、立即读取、幂等重试、提交失败），在未修复的代码上运行：5 个因本问题失败，1 个因测试写法错误失败，修正后重跑同样失败（服务器先发出成功响应，再中断连接）；`docs/evidence/p0-commit-2026-11-26/`
  - _Requirements: R-6, R-7_
- [x] 2. 增加 `WriteSession`（`api/deps.py`），25 个关键写接口改用它；删除同步路由的显式提交；`get_session` 和其他路由不变
  - _Requirements: R-1, R-2, R-3, R-4, R-5_
- [x] 3. 重新运行：新测试 6/6 PASS；VPS 全量 ruff、mypy、ledger、secret scan、OpenAPI 不变、pytest 790 passed
- [x] 4. 推送 `df349bf`，CI 45738122420 通过；合并进 `integration/2026-11-26`（`6c33e1e`），集成 CI 45738680851 通过（backend 790、Vitest 79、Playwright 103）
- [ ] 5. 「已审计、本次不改」的路由（遥测、`security/decide`、探针、runner 注册与心跳、targets、identities）是否跟进，由负责人决定
