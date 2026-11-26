# Implementation Plan — P0 写接口在响应前提交事务

> 分支 `fix/transaction-commit-before-response`，从 `integration/2026-11-26`（`7c20b2e`）切出，修复后合并回集成分支。

- [x] 0. 审计：用 `create_app()` 的真实路由表列出全部 48 个非 GET 路由及其会话作用域（见 requirements.md）
- [ ] 1. 编写测试（路由守卫、立即读取、幂等重试、提交失败），在未修复的代码上运行并记录失败结果
  - _Requirements: R-6, R-7_
- [ ] 2. 增加 `WriteSession`，关键写接口改用它；删除同步路由的显式提交
  - _Requirements: R-1, R-2, R-3, R-4, R-5_
- [ ] 3. 重新运行新测试和全量检查，记录通过结果
- [ ] 4. 推送分支，远端 CI 通过后合并进 `integration/2026-11-26`，集成 CI 通过
- [ ] 5. 「已审计、本次不改」的路由（遥测、`security/decide`、探针、runner 注册与心跳、targets、identities）是否跟进，由负责人决定
