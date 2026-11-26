# Implementation Plan — Playwright 控制台产品化验收

> `[x]` 表示已完成并附证据，`[ ]` 表示未完成。分支 `feat/playwright-console-acceptance`，从 `main` 的 `d4eb06a` 切出。
> 2026-11-25 负责人批准，并提出以下要求：
> - 录制响应作为 fixture 前要脱敏，并标明来源；
> - 修复已发现的两个 bug；
> - 评委令牌只通过环境变量提供，不进仓库、日志、截图或公开报告；
> - 保留线上评委视角的只读验收；
> - 测试组合可以减少，核心流程不能删。
>
> 本分支覆盖 main 上已有的页面。A（协调卡片）和 B（`contained`、分类展示）合并后，再把 main 合入本分支并补测这些新增内容。

- [x] 0. 代码调研（2026-11-25，Kiro IDE）。现状写在 requirements.md：已有主题和 viewer 角色，没有 Playwright 和 artifact，发现两个 bug（登录页主题、非 JSON 错误响应）。
- [x] 1. `scripts/e2e_server.py`：
  - 复用 `dev_preview` 的种子数据和 PostgreSQL 启动逻辑，`dev_preview` 本身不改。
  - 为 viewer、operator、approver、admin、ingest 五个角色生成令牌，写入 `var/e2e/tokens.json`（权限 0600）。
  - 日志只输出令牌文件路径。
  - `/health/ready` 作为就绪检查。
  - _Requirements: 1_
- [x] 2. 引入 `@playwright/test` 1.65.1（精确锁定版本）。
  - `playwright.config.ts`：4 个视口 project；用标签缩减矩阵，`@pair` 只跑 1440 和 390，`@single` 只跑 1440，被排除的组合不生成，报告里没有 skipped。
  - `e2e/support.ts`：登录、检查无横向滚动、检查控件未被遮挡、检查未翻译的 key、计算对比度、截图附进报告。
  - _Requirements: 2.2, 2.4_
- [x] 3. `pages.spec.ts`：
  - 9 个页面（dashboard、guide、incidents、incident、patch、verification、verifications、runners、security）。
  - en + 浅色跑全部 4 个视口；zh + 深色、en + 深色跑 1440 和 390。
  - 长 diff 在容器内滚动。
  - 登录页的语言切换和已保存主题。
  - _Requirements: 2.1, 2.3, 3.1, 3.2_
- [x] 4. 修复两个 bug 并补测试：
  - `client.ts` 对代理返回的 HTML 502 和非 JSON 的 2xx 给出可读的 ApiError，不再抛 SyntaxError。
  - 登录页应用已保存的主题（`applyTheme` 与 Layout 共用）。
  - 新增 Vitest 3 例。
  - 新增 `network.spec.ts`（断网后重试、500 JSON、502 HTML、403、401）和 `roles.spec.ts` 中的登录、退出与错误令牌用例。
  - _Requirements: 3.3, 4.4, 5_
- [x] 5. `roles.spec.ts`：
  - viewer、operator、approver、admin 各自只看到本角色的按钮。
  - 以 viewer 身份强行写入，服务器返回 403，数据没有变化。
  - _Requirements: 4.1–4.3, 4.5_
- [x] 6. 录制响应（负责人已授权）：
  - 获取方式：用实验主机上配置的 viewer-only 令牌（`judge-viewer`）发起只读 GET，令牌不打印。
  - 内容：`ai-smoke-1` 的 10 个响应，检查过不含私网地址、邮箱或 bearer。
  - 来源说明见 `e2e/fixtures/recorded/ai-smoke-1/README.md`。
  - `evidence.spec.ts`：模拟证据显示 SIMULATED 并且绝不显示 verified；录制的真实证据显示 real run、verified 和 applied to lab。
  - _Requirements: 6_
- [x] 7a. 本地（VPS 工作树）验收结果：
  - Playwright 103 passed，0 skipped，用时约 1 分钟。
  - Vitest 71 passed。
  - typecheck 和 build 通过；ruff、ledger、secret scan 通过。
- [x] 7b. CI 新增 `e2e` job：缓存浏览器，并在 `always()` 时上传 `playwright-report` 和 `playwright-results` 两个 artifact，保留 14 天。远端实际跑通：CI 45669096652 的 e2e 通过，两个 artifact 已上传。
  - _Requirements: 7_
- [x] 8. 推送分支 `4f3bf61`，CI 45669096652 通过；2026-11-26 合并进 `integration/2026-11-26`（在 A、B 之后，无冲突）。集成后 Playwright 103 passed（VPS 与集成 CI 45738680851 一致）。
  - _Requirements: 9.1_
- [x] 9. 线上评委只读验收：2026-11-26 用现有 `judge-viewer` 凭证（负责人授权）在 `https://gt.wulisu.top`（部署 `336aff8`）上运行，4 passed（1440 和 390 各 2 个）；凭证未输出，搜索结果为 0 个文件；没有非 GET 请求；审计 seq 2090 前后不变；`docs/evidence/browser-2026-11-26/`；已回填 `ghosttrace` tasks 17.1
  - 需要负责人提供令牌或授权使用现有的 `judge-viewer` 令牌。
  - `playwright.live.config.ts` 和 `e2e/live.spec.ts` 已写好：只允许 GET，其他请求一律在浏览器内拦截并判为失败；不录制 trace。
  - 报告脱敏后存入 `docs/evidence/browser-<date>/`，并回填 `ghosttrace` tasks 17.1。
  - _Requirements: 8, 9.2_
