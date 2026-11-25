# Implementation Plan — Playwright 控制台产品化验收

> `[x]` 表示已完成并附证据，`[ ]` 表示未完成。分支 `feat/playwright-console-acceptance` 从 `main` 的 `d4eb06a` 切出。
> 实现排在 A、B 合并之后，先把 main 合入本分支再继续，这样测试才能覆盖新的协调卡片和 `contained` 状态。

- [x] 0. 代码调研（2026-11-25，Kiro IDE），现状写在 requirements.md：已有主题和 viewer 角色；缺少 Playwright 和 artifact；发现两处缺陷——登录页主题、非 JSON 错误响应
- [ ] 1. 编写 `scripts/e2e_server.py`，提供多角色 token，不依赖 Docker，带就绪检查；dev_preview 保持不变
  - _Requirements: 1_
- [ ] 2. 安装 `@playwright/test`（版本锁定），编写 `playwright.config.ts`，配置 4 个视口 project，编写 fixtures（auth、layout）
  - _Requirements: 2.2, 2.4_
- [ ] 3. 编写 `pages.spec.ts`，覆盖布局、语言和主题的拆分矩阵
  - _Requirements: 2.1, 2.3, 3.1, 3.2_
- [ ] 4. 修复 `client.ts` 对非 JSON 错误的处理，修复登录页主题，并补 Vitest；编写 `network.spec.ts` 和 `login.spec.ts`
  - _Requirements: 3.3, 4.4, 5_
- [ ] 5. 编写 `roles.spec.ts`
  - _Requirements: 4.1–4.3, 4.5_
- [ ] 6. 录制响应（需负责人授权，用 viewer token 只读获取并脱敏）；编写 `evidence.spec.ts`
  - _Requirements: 6_
- [ ] 7. 在 CI 中新增 e2e job，配置浏览器缓存，并在 `always()` 时上传 artifact
  - _Requirements: 7_
- [ ] 8. 本地全量检查；推送分支；远端 CI（含 e2e）通过；申请合并（顺序在 A、B 之后）
  - _Requirements: 9.1_
- [ ] 9. 线上评委只读验收（需负责人提供 token 并授权）：编写 `playwright.live.config.ts`，确认报告已脱敏，存入 `docs/evidence/browser-<date>/`；回填 `ghosttrace` tasks 17.1
  - _Requirements: 8, 9.2_
