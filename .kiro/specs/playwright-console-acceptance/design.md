# Design — Playwright 控制台产品化验收

## 目录

```text
apps/web/
  playwright.config.ts          # 本地与 CI：webServer 由 CI 步骤启动；4 个 project（视口）
  playwright.live.config.ts     # 线上只读；仅 GET；token 来自环境变量
  e2e/
    fixtures/auth.ts            # 按角色登录（POST /api/v1/session，读 var/e2e/tokens.json）
    fixtures/layout.ts          # noHorizontalScroll、visibleAndUnobscured、screenshotToReport
    fixtures/recorded/          # ai-smoke-1 的录制响应（脱敏），文件头写明来源
    pages.spec.ts               # 页面 × 视口 × 语言 × 主题
    roles.spec.ts               # viewer / operator / approver 的按钮可见性 + 强制写 403
    network.spec.ts             # abort / 500 JSON / 502 HTML / 401 / 403
    evidence.spec.ts            # SIMULATED（种子）与 real/Verified（录制响应）
    login.spec.ts               # 登录、错误 token、主题与语言、退出
    live.spec.ts                # 只在 live 配置下运行
scripts/e2e_server.py           # 不依赖 Docker；复用 dev_preview.seed；多角色 token
```

## 矩阵与运行时长

- **完整矩阵：** 9 个页面 × 4 种视口 × 2 种语言 × 2 种主题，共 288 个组合，耗时太长，所以拆成三部分：
  - 布局断言：9 个页面 × 4 种视口，en 加浅色主题，共 36 个用例。
  - 语言与主题：9 个页面 × {zh 加深色主题，en 加深色主题} × {1440×900，390×844}，共 36 个用例。
  - 角色、网络、证据、登录：约 25 个用例，在 1440×900 下运行。
- **轮询：** 页面有 2–5 秒一次的轮询。测试里等待页面上的具体元素出现，不用 `networkidle`。截图前用 `page.clock` 或 `page.route` 冻结时间相关文本，避免截图里出现会变的「x 秒前」。
- **目标时长：** CI 中 e2e job 不超过 10 分钟，`workers: 2`，`retries: 1`。失败时报告里会记录重试次数，FLAKY 的用例按 quality 规则单独标出。

## 关键断言

```ts
// 无横向滚动
expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
// 可见且未被遮挡
const box = await btn.boundingBox(); const hit = await page.evaluate(([x, y]) => {
  const el = document.elementFromPoint(x, y); return el?.closest("button,a")?.outerHTML ?? null; }, [box.x + box.width/2, box.y + box.height/2]);
expect(hit).toContain(await btn.evaluate((b) => b.textContent));
```

## 修复项（随测试一起提交）

- `apps/web/src/api/client.ts`：先读 `response.text()`，只在 `content-type` 为 JSON 时解析。非 JSON 的错误响应包装成 `ApiError(status, "http_error", statusText)`。补充 Vitest 用例。
- `Login.tsx`：挂载时应用 `gt-theme`。把 `useTheme` 的副作用抽成 `applyStoredTheme()`，Layout 和登录页共用。

## 录制响应（真实证据渲染）

- **获取方式：** 只读 GET，用 viewer 令牌（judge-viewer 或负责人另外提供的令牌）请求实验主机 API。覆盖 `ai-smoke-1` 的事故 `6f4b54ce`、补丁 `5435d55c`、验证 `bdd1a153`、审批、apply、时间线和概览。
- **脱敏：** 去掉 actor 中的邮箱样式字符串和内网 IP；`trace_id`、digest、提交号保留，因为它们本身就是证据。
- **文件头标注：** `{"_recorded": {"source": "gt lab host API", "at": "...", "note": "recorded response, not live"}}`。

## CI

```yaml
e2e:
  runs-on: ubuntu-24.04
  needs: [web]
  steps:
    - checkout; setup-python 3.12; pip install uv==0.13.7; uv sync --all-packages --locked
    - pnpm/action-setup 10.17.1; setup-node 24 (cache pnpm)
    - cd apps/web && pnpm install --frozen-lockfile && pnpm build
    - pnpm exec playwright install --with-deps chromium   # cache ~/.cache/ms-playwright keyed by version
    - uv run python scripts/e2e_server.py --port 8090 --fresh &  ; wait for /health/ready
    - pnpm exec playwright test
    - if: always() → actions/upload-artifact@v4 {name: playwright-report, path: apps/web/playwright-report, retention-days: 14}
    - if: always() → actions/upload-artifact@v4 {name: playwright-results, path: apps/web/test-results, retention-days: 14}
```

## 线上只读验收

- 用 `GT_LIVE_VIEWER_TOKEN` 登录。测试开始时先拦截所有非 GET 请求，唯一例外是 `POST /api/v1/session`；拦截到其他写请求就直接判失败，以此在测试层面保证只读。
- 报告中的截图会显示 actor 名称（例如 `judge-viewer`），但不包含令牌。上传和存证前，用脚本检查报告目录里没有出现令牌字符串。

## 为什么不采用其他方案

- **像素级视觉回归**：不同运行环境的字体渲染不一致，误报太多。截图只作为证据，是否通过由几何断言决定。
- **往数据库写入"真实"数据来测试 real 徽标**：违反 quality 规则（FakeRunner 的输出必须是 simulated）和 NFR-10。改用录制响应，并在文件头明确标注。
- **三个浏览器全跑**：时间不允许。本轮只跑 Chromium，其他浏览器作为已知限制记录。

## 风险

- **CI 耗时与稳定性**：浏览器做缓存，并行度设为 2；等待具体元素而不是 networkidle；FLAKY 的用例如实标记，不隐藏。
- **种子服务依赖 tests 包**：dev_preview 已经从 `tests.*` 导入，e2e 服务沿用这一做法，需要 `uv sync --all-packages`。
- **线上验收会创建一个会话**：这是只读体验中不可避免的写入，只写会话 cookie，不涉及任何领域数据。
