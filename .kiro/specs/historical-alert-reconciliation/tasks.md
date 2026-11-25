# Implementation Plan — 历史告警与事故治理

> `[x]` 表示已完成，并附证据；`[ ]` 表示未完成。分支 `feat/historical-alert-reconciliation`，从 `main` `d4eb06a` 切出。
> 本分支在工作包 A 合并后，先把 main 合入，再继续实现。

- [x] 0. 只读审计（2026-11-25，Kiro IDE）：R12 的真实来源是 `support-agent GET /health 503`（11-09 07:56），不是 GT-F003；3 条 R14 各对应 1 条 `deny/executed=false`，发生时间在 GT-F004 实验窗口之外。详见 requirements.md 与 `docs/evidence/audit-2026-11-25/alerts.md`
- [ ] 1. 只读补查：83 条 `allow/executed=true` 的工具名分布，确认其中没有 `export_customer_data`；确认 `support-agent` 的 `/health` 当前仍会产生 server span
  - _Requirements: 1.1, 2.2_
- [ ] 2. 修改 `detected → resolved` 的 reason 与 basis；编写 R12 集成测试
  - _Requirements: 1.2–1.4, 5.1_
- [ ] 3. 迁移 0005（`contained`）、更新模型常量、补充迁移测试
  - _Requirements: 4.1_
- [ ] 4. 实现 `incidents/security_review.py`，并增加对应端点与 workflow 边；`detect_incidents` 支持处置后再次拦截时重新打开；编写集成测试
  - _Requirements: 2_
- [ ] 5. 增加派生字段 `kind`、列表筛选与概览分组；控制台 Dashboard、Incidents、R14 告警行与文案；补充 Vitest
  - _Requirements: 3, 4.2_
- [ ] 6. 本地全量检查；推送分支；远端 CI 通过；申请合并（在 A 之后）
  - _Requirements: 5.2_
- [ ] 7. 实验主机操作（需负责人授权，串行）：空闲时部署并先做 `pg_dump`；预检（agent 健康、llm 已连接）；发一次 `support-agent GET /health`；等恢复门禁通过并取证；负责人在控制台复核 `383d4deb` 与 `a8a4b4b3`；复查后同步文档
  - _Requirements: 1.5, 5.3_
