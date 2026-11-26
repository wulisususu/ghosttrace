# Implementation Plan — P0 写接口在响应前提交事务

> 分支 `fix/transaction-commit-before-response`，从 `integration/2026-11-26`（`7c20b2e`）切出，修复后合并回集成分支。

- [x] 0. 审计：用 `create_app()` 的真实路由表列出全部 48 个非 GET 路由及其会话作用域（见 requirements.md）
- [x] 1. 编写测试（路由守卫、立即读取、幂等重试、提交失败），在未修复的代码上运行：5 个因本问题失败，1 个因测试写法错误失败，修正后重跑同样失败（服务器先发出成功响应，再中断连接）；`docs/evidence/p0-commit-2026-11-26/`
  - _Requirements: R-6, R-7_
- [x] 2. 增加 `WriteSession`（`api/deps.py`），25 个关键写接口改用它；删除同步路由的显式提交；`get_session` 和其他路由不变
  - _Requirements: R-1, R-2, R-3, R-4, R-5_
- [x] 3. 重新运行：新测试 6/6 PASS；VPS 全量 ruff、mypy、ledger、secret scan、OpenAPI 不变、pytest 790 passed
- [x] 4. 推送 `df349bf`，CI 45738122420 通过；合并进 `integration/2026-11-26`（`6c33e1e`），集成 CI 45738680851 通过（backend 790、Vitest 79、Playwright 103）
- [x] 5. 负责人决定（2026-11-26）：剩余 23 个写接口做最后一次分类，只修复能证明有实际风险的接口。分类结果见 requirements.md「第二轮分类」
- [x] 6. 第二轮：先写回归测试（遥测提交失败、runner 注册后立即使用、吊销后立即使用旧凭证、路由守卫），在未修复的代码上复现 4 个失败；再修复 14 个路由（12 个函数，含 `require_probe`）；分支 `fix/commit-before-response-tail`（从 `main` `3eb5e73` 切出）；9/9 PASS
- [x] 7. 全量检查（VPS pytest 793 passed）；推送 `8bd5777`，CI 45743931762 通过（backend 793、Vitest 79、Playwright 103）；快进合并进 `main`
- [x] 8. 负责人接受（2026-11-26）：其余 6 个写接口不修改，限制如实记在 `docs/limitations.md`，不再扩大事务修复范围；已随 `336aff8` 部署到实验主机
