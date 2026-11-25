# Implementation Plan — 历史事故工作流一致性协调

> `[x]` 表示已完成并附证据；`[ ]` 表示未完成。分支 `feat/incident-workflow-reconciliation`，从 `main` `d4eb06a` 切出。
> 第一阶段只做只读审计和 Spec，等负责人确认后才动代码。

- [x] 0. 只读审计（2026-11-25，Kiro IDE）：所有查询都在 `READ ONLY` 事务里执行，结果见 requirements.md 和 `docs/evidence/audit-2026-11-25/incidents.md`；实验主机没有任何写入
- [ ] 1. `incidents/reconciliation.py`：实现 `build_plan`，包括分类、活动工作判定和 `plan_digest`；补齐单元测试
  - _Requirements: 1, 2, 3.1–3.3_
- [ ] 2. `workflow.py`：新增 `RECONCILE_EDGES` 和 `transition(reconcile=True)`；验证人工 API 与 `ALLOWED` 都没有变化
  - _Requirements: 2.1, 2.2, 6.4_
- [ ] 3. `apply_plan`：加锁、重算计划、CAS、汇总审计；补丁一致性规则
  - _Requirements: 3.2, 3.4, 3.5, 4, 5.3, 5.4_
- [ ] 4. API 路由（plan 和 apply）：角色控制、拒绝自动身份、幂等；更新 OpenAPI
  - _Requirements: 4.1, 5.1, 5.2_
- [ ] 5. 详情接口增加 `recovery_evidence`；控制台 Settings 页的协调卡片和中英文案；Vitest
  - _Requirements: 6.1–6.3_
- [ ] 6. 集成测试 `tests/integration/test_incident_reconciliation.py`，覆盖 design.md 第 1–13 项
  - _Requirements: 7.1_
- [ ] 7. 本地全量检查（ruff、mypy、pytest、web、ledger、secret scan）；推送分支、跑远端 CI；申请合并
  - _Requirements: 7.2_
- [ ] 8. 实验主机（需负责人授权）：确认空闲后部署，备份 `pg_dump`；我以 operator 身份生成计划并存证；负责人以 admin 身份执行；之后复查计划为空、审计链完整；同步文档
  - _Requirements: 7.3_
