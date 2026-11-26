# Requirements — Playwright 控制台产品化验收（playwright-console-acceptance）

> Kiro IDE 会话，2026-11-25，负责人工作包 C。范围：PRD FR-10 的布局要求和 NFR-09，即 Playwright 截图测试和交互测试。
> FR-11（审计登录、报告导出）不在范围内。第一阶段：只读调研和需求，代码未改。

## 现状（代码调研，2026-11-25）

- **技术栈**：Vite 6 + React 18 单页应用，同源 cookie 会话，写操作带 CSRF。路由共 18 条。登录页没有独立路由，`/session/me` 返回 401 时渲染登录页。
- **测试与 CI**：已有 Vitest 9 个文件、68 个用例。没有 Playwright 依赖、配置或 CI 步骤；CI 也没有 `upload-artifact`。
- **主题**：已有「系统 / 浅色 / 深色」三档，存储在 `localStorage["gt-theme"]`，作用于 `<html data-theme>`。缺陷：登录页不应用已保存的主题，只跟随系统的 `prefers-color-scheme`。
- **语言**：`localStorage["gt-lang"]` 可取 en 或 zh，默认 en。
- **角色**：viewer、operator、approver、admin、ingest。缺少权限时写按钮直接隐藏，不是置灰。只有 viewer 角色的用户能看到所有页面，但看不到任何写按钮。实验主机上已有 `judge-viewer` 只读令牌。
- **网络异常处理**：`ErrorState` 显示 `code: message`、request id 和「重试」按钮。缺陷：`client.ts` 先 `JSON.parse` 再检查 `ok`，所以反向代理返回 HTML 格式的 502/504 时，用户看到的是 `SyntaxError`，而不是可读的错误信息。
- **真实 / 模拟证据**：用 `SourceTag` 区分。真实证据是实心徽标 ✓；模拟证据是虚线徽标 ◇，带 SIMULATED 字样；`verified` 单独显示。
- **本地服务**：`scripts/dev_preview.py` 不依赖 Docker，可以启动整套服务，但不完全满足测试需要：
  - 只提供 admin 和 ingest 令牌，缺少 viewer、operator、approver；
  - 种子数据全部是模拟证据。
- **布局**：移动端（`md` 以下）用底部 4 个标签，加「更多」菜单。

## 需求

### 需求 1 — 本地与 CI 服务
1.1 新增一个不依赖 Docker 的 e2e 服务启动器 `scripts/e2e_server.py`：
    - 复用 dev_preview 的种子数据（GT-F001 模拟诊断、复现、验证，以及 GT-F004 拦截）。
    - 额外生成 viewer、operator、approver、admin 四个令牌，写入 git 忽略的 `var/e2e/tokens.json`（权限 0600）。日志只打印文件路径，不打印令牌。
    - 端口和数据目录可以配置。
    - `/health/ready` 返回 200 后才算就绪。
1.2 dev_preview 的现有行为保持不变。

### 需求 2 — 页面与分辨率
2.1 覆盖 Login、Dashboard、Guided Demo、Incidents（列表和详情）、Patch（列表和评审）、Verification（列表和详情）、Runner、Security 这几个页面。
2.2 四种视口：1280×800、1440×900、1920×1080、390×844。390×844 按移动端处理（`isMobile`、触摸）。
2.3 每个页面在每种视口下都要满足：
    - 没有页面级横向滚动，即 `scrollWidth <= innerWidth`；
    - 核心按钮在视口内，并且没有被遮挡（按钮中心点经 `elementFromPoint` 命中的是按钮自己或其子元素）；
    - 移动端底部导航不遮挡主操作；
    - 长 diff 可以在容器内滚动；
    - 每个用例截一张全页截图，附进报告。
2.4 截图只作为证据，不做像素比对，因为字体和平台差异会导致误报。布局通过与否由 2.3 的断言判定。

### 需求 3 — 语言、主题
3.1 每个页面都在 en 和 zh 下渲染：`<html lang>` 要正确，关键标题和按钮文案要与词典一致，页面上不能出现未翻译的 key（例如 `nav.` 这类原样泄露的键名）。
3.2 浅色和深色两种主题都要检查：`data-theme` 生效，关键文字与背景的对比度不低于 4.5:1。
    - 检查范围：标题 h1、正文段落、导航链接。
    - 实现说明（2026-11-26）：没有引入 axe，以免新增依赖。对比度由 `e2e/support.ts::contrastOk` 按 WCAG 公式在页面内计算，跳过反色面板和强调色块。这是有限检查，不是完整的可访问性审计。
3.3 修复登录页不应用已保存主题的问题，并加测试。

### 需求 4 — 权限控制
4.1 viewer：所有页面都能访问，不渲染任何写按钮（Diagnose、Verify、Reject、Approve、Apply、Inject、Restore、Revoke）。
4.2 operator：看得到 Diagnose、Verify、Inject、Restore，看不到 Approve、Apply、Revoke。
4.3 approver：看得到 Approve 和 Apply。按钮的置灰条件（必须是真实且已验证、基线是当前版本）按现有规则检查。
4.4 未登录访问任何路由都显示登录页；令牌错误时显示错误信息；退出登录后再访问只读接口返回 401。
4.5 用 viewer 会话强行发起写请求，应被拒绝（403 或 CSRF 拒绝）。这条只在本地和 CI 测，线上不测。

### 需求 5 — 网络异常
5.1 用 `page.route` 模拟以下情况，并检查页面表现：
    - 请求中断：显示错误框和重试按钮，点击重试后恢复；
    - JSON 格式的 500：显示 code 和 request id；
    - HTML 格式的 502：显示可读的错误，不能出现 `SyntaxError`；
    - 401：回到登录页；
    - 403：显示权限提示。
5.2 修复 `client.ts` 对非 JSON 错误响应的处理，并补 Vitest。

### 需求 6 — 真实与模拟证据的区分
6.1 模拟证据：本地种子数据经 `FakeLabExecutor` 生成，页面必须显示虚线的 SIMULATED 徽标和 `simulatedNote`，并且绝不显示 verified。
6.2 真实证据：使用从实验主机只读接口取得的 `ai-smoke-1` 记录（事故、补丁、验证、审批、apply），脱敏后作为「录制响应」fixture，用 `page.route` 注入。页面必须显示实心的 real ✓ 和 Verified。fixture 文件头写明来源、获取时间，以及「录制响应，非实时」。
6.3 不伪造真实数据：不往数据库写入 `execution_mode = real` 的行，也不改 FakeRunner 的结果。

### 需求 7 — CI 与报告
7.1 GitHub Actions 新增一个 `e2e` job，需要 uv、pnpm 和 Playwright Chromium。依赖版本锁定在 lockfile 中，浏览器做缓存。流程依次是：
    1. 构建前端；
    2. 启动 e2e 服务；
    3. 运行 Playwright。
7.2 无论测试通过还是失败，都要用 `actions/upload-artifact` 上传 `playwright-report` 和 `test-results`，保留 14 天。
7.3 CI 只在 Chromium 上运行，用 4 种视口作为 4 个 project。其他浏览器不在本轮范围内。
7.4 workflow 权限保持 `contents: read`。

### 需求 8 — 线上评委只读体验验收
8.1 单独的配置文件 `playwright.live.config.ts`，baseURL 为 `https://gt.wulisu.top`。令牌只从环境变量 `GT_LIVE_VIEWER_TOKEN` 读取，不写入仓库、不写入日志、不写入报告。报告中对令牌做脱敏。
8.2 只读：登录（`POST /session`）后只发 GET 请求；不点击任何写按钮，不强行发写请求。
8.3 验收内容：
    - 登录后 `/session/me` 返回的角色只有 viewer；
    - 每个核心页面在 1440×900 和 390×844 下可以加载，没有布局问题；
    - 页面上不渲染写按钮；
    - 首页到 Guided Demo 的主线可以走通；
    - 真实证据显示 real 和 Verified。
8.4 由负责人提供令牌并授权运行。报告脱敏后存入 `docs/evidence/browser-<date>/`。

### 需求 9 — 验收
9.1 本地全量检查和远端 CI（包括新增的 e2e job）全部通过后，才申请合并。合并排在 A、B 之后，测试要覆盖 A 新增的协调卡片和 B 新增的 `contained` 及分类显示。
9.2 在 `.kiro/specs/ghosttrace/tasks.md` 中把 17.1 标为完成时，必须写明 CI run 编号和报告 artifact 的链接。
