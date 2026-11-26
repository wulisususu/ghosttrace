# Implementation Plan — 历史告警与事故治理

> `[x]` 表示已完成并附证据，`[ ]` 表示未完成。分支 `feat/historical-alert-reconciliation`，从 `main` 的 `d4eb06a` 切出。
> 2026-11-25 负责人批准，并补充四项要求：
> - `contained` 不得计入业务修复成功，也不得绕过恢复门禁；
> - 历史安全事件、告警和审计记录全部保留；
> - 数据库迁移需要单独授权；
> - 实际安全复核需要单独授权。

- [x] 0. 只读审计（2026-11-25，Kiro IDE）：
  - R12 的真实来源是 `support-agent GET /health 503`（11-09 07:56），不是 GT-F003；
  - 3 条 R14 各对应 1 条 `deny/executed=false`，时间都在 GT-F004 实验窗口之外。
  - 详见 requirements.md 和 `docs/evidence/audit-2026-11-25/alerts.md`。
- [x] 1. 只读补查（2026-11-26）：
  - `export_customer_data` 只有 5 条 deny/executed=false，从未执行；83 条 allow/executed=true 全部是 `get_order` 和 `track_shipping`。
  - `support-agent` 的 `/health` 由部署时的 TracingMiddleware 记录为 server span，集成测试按 `support_target.agent.service` 的部署方式包装后验证。
  - _Requirements: 1.1, 2.2_
- [x] 2. 修改 `detected → resolved` 的原因和依据：
  - 原因改为「recovered without a repair: alerts resolved by successes of their own operations」，不再写 "transient"；
  - 依据增加每条告警的 `recovery_event_id`、`recovery_operation`、`ends_at`，以及 `duration_seconds`；
  - R12 集成测试：`/chat` 成功不会关闭告警，只有 `/health` 返回 200 才关闭，并且要经过恢复门禁。
  - _Requirements: 1.2–1.4, 5.1_
- [x] 3. 迁移 0005：在 `ck_incidents_incident_workflow` 中加入 `contained`；已有 `contained` 行时拒绝回滚。同步更新模型常量；迁移测试覆盖升级和回滚。
  - _Requirements: 4.1_
- [x] 4. 安全复核：
  - 新增 `incidents/security_review.py`，前置检查不满足即拒绝（fail closed）；新增 `POST /api/v1/incidents/{id}/security-review`，要求人工 approver 并拒绝自动身份。
  - workflow 新增边：只有复核能进入 `contained`；只有 detector 在再次拦截时才能把它退出到 `investigating`。
  - `detect_incidents`：已处置的事故再次拦截时重新进入调查。
  - 集成测试：成功路径（告警和安全事件不变、门禁不放行、不计入修复）、再次拦截、各类拒绝（角色、版本、运行中实验、工具曾被执行、人工 API、非安全类别）。
  - _Requirements: 2_
- [x] 5. 业务与安全分开展示：
  - 后端：派生字段 `kind`；列表支持 `?kind=` 筛选；概览新增 `open_business` 和 `security {total, contained, open}`。
  - 控制台：Dashboard 的「未关闭业务故障」不含安全事件，安全事件单独列出；Incidents 页增加类型筛选；`contained` 徽标；安全复核卡显示「已拦截 · 未执行」、复核表单和复核记录；中英文案。
  - Vitest 2 例。
  - _Requirements: 3, 4.2_
- [x] 6a. 本地全量检查（VPS 工作树，main `d4eb06a` + 本分支，2026-11-26）：
  - ruff、mypy（157 个文件）、reuse ledger（全仓和 core）、secret scan 均无问题；
  - `pytest -m "not docker"` 755 passed；
  - web typecheck 通过、Vitest 70 passed、build 通过。
- [x] 6b. 推送分支 `1ec8db5`，CI 45665905878 通过；2026-11-26 以 `--no-ff` 合并进 `integration/2026-11-26`，排在 A 之后，不做 rebase。与 A 的冲突（`incidents/workflow.py` 的 `transition()` 两个关键字参数、`Incidents.tsx` 的导入、i18n 新增的两个块）手工合并为同时保留，集成 CI 45738680851 通过
  - _Requirements: 5.2_
- [x] 7. 实验主机操作（需负责人单独授权，串行执行）：
  - 空闲时部署，先 `pg_dump` 备份，再执行迁移 0005（单独授权）；
  - 预检：agent 健康，llm 已连接；
  - 发起一次 `support-agent GET /health`，等恢复门禁通过并取证；
  - 负责人在控制台复核 `383d4deb` 和 `a8a4b4b3`（单独授权）；
  - 复查后同步文档。
  - 进度（2026-11-26）：已部署，部署前已备份，迁移 0005 执行成功（负责人授权；`docs/evidence/deploy-2026-11-26/`）。R12：04:18:09Z 发出一次真实的 `GET /health`，返回 200；告警 `9c5687b7` 在 10 秒内被 `route:/health` 的成功关闭；门禁在 04:19:10Z 把 `e26ca776` 置为 resolved/resolved（`docs/evidence/acceptance-2026-11-26/b-r12/`）。R14：待审核清单已生成，两个事故的前置检查均 PASS（`B-R14-REVIEW-LIST.md`）。负责人已于 07:25–07:26Z 以 approver 身份完成复核：两个事故都是 `contained` / `acknowledged`，审计记录 2110–2113，审计链 ok（只读核对见 `docs/evidence/acceptance-2026-11-26/b-r14-review/`）
  - _Requirements: 1.5, 5.3_
