# C：线上评委视角只读验收（2026-11-26，负责人授权使用现有 `judge-viewer` 凭证）

> Kiro IDE。浏览器在 VPS 上运行（Playwright 1.65.1，Chromium），访问公网站点 `https://gt.wulisu.top`，站点上部署的是 `336aff8`。测试代码取自 `main` 的 `1bf29c6`，与部署版本中的 `e2e/live.spec.ts` 相同。

## 凭证处理

- 从实验主机 `.env` 的 `GHOSTTRACE_TOKENS` 中取出 actor 为 `judge-viewer` 的那一项。脚本先核对它只有 `viewer` 一个角色，再写入 VPS 内存文件系统上的临时文件（`/dev/shm`，0600），通过环境变量 `GT_LIVE_VIEWER_TOKEN` 传给 Playwright。运行结束后立即删除该文件。
- 凭证没有打印出来，也没有写进仓库、日志、截图或报告。运行后用凭证原文逐字搜索报告目录、`test-results` 和运行日志，命中的文件数为 0（`run.txt` 中 `token_files=0`）。
- Playwright 的 trace 已关闭，因为 trace 会记录登录请求体。

## 只读保证

- `live.spec.ts` 在浏览器内拦截所有非 GET/HEAD 请求（登录本身除外），一旦拦截到就判为失败。四个测试结束时，被拦截的请求列表都为空。
- 生产库审计 seq 在运行前后都是 2090（`run.txt`），说明没有任何状态写入。

## 结果：4 passed（13.6 s，`playwright-live.log`）

| 测试 | 1440×900 | 390×844（移动端） |
|---|---|---|
| 评委身份只有 viewer 角色，以下页面都看不到任何写操作按钮：`/`、`/guide`、`/incidents`、一个事故页、`/patches`、一个已应用的补丁页、`/verifications`、`/runners`、`/security`、`/settings`。同时检查了没有横向滚动 | PASS | PASS |
| 主线：概览 → 引导演示 → 已应用的补丁页，页面上能看到 `applied to lab`、`real run` 和 `verified` | PASS | PASS |

截图作为附件放在 `playwright-report-live/`（HTML 报告，用 `npx playwright show-report playwright-report-live` 打开），内容就是评委看到的公开页面。
