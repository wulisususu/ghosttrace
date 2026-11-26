# Implementation Plan — 历史事故工作流一致性协调

> `[x]` 表示已完成并附证据；`[ ]` 表示未完成。分支 `feat/incident-workflow-reconciliation`，从 `main` 的 `d4eb06a` 切出。
> 2026-11-25：负责人批准 Spec 并授权第二阶段。同时要求：区分自然恢复、其他轮次恢复和本事故补丁修复；控制台要解释原因；生产库执行协调前先提交 dry-run 报告。

- [x] 0. 只读审计（2026-11-25，Kiro IDE）。所有查询都在 `READ ONLY` 事务中执行，结果见 requirements.md 和 `docs/evidence/audit-2026-11-25/incidents.md`。实验主机没有任何写入。
- [x] 1. `incidents/recovery_evidence.py`：逐条告警判定 evidence（business / health_check_legacy / other / open）和 attribution（own_patch / other_run / natural）。判定复用 `detection.failed_operation` 和 `_operation_of`，与在线恢复规则保持一致。
  - _Requirements: 2, 6.2_
- [x] 2. `workflow.py`：新增 `RECONCILE_EDGES`，只允许 `ghosttrace:reconcile` 使用，仍受 `check_resolution` 约束；`transition(reconcile=True)`。公开的 `ALLOWED` 和人工 API 不变。
  - _Requirements: 2.1, 2.2, 6.4_
- [x] 3. `incidents/reconciliation.py`：
  - `build_plan`：分类为 RB / RH / skip，检查活动工作和静默期，计算 `plan_digest`。
  - `apply_plan`：用 `FOR UPDATE` 锁定后重算，比对摘要，按 `row_version` 做 CAS，写汇总审计 `reconcile.applied`。
  - 补丁一致性：在 `approval/service.py::reconcile_orphaned_approval` 中按状态和版本做 CAS，写审计 `patch.reconciled`。
  - _Requirements: 1, 3, 4, 5.3, 5.4_
- [x] 4. API：
  - `GET /api/v1/reconciliation/incidents`，需要 operator 角色。
  - `POST /api/v1/reconciliation/incidents:apply`，需要人工 admin 角色和 `Idempotency-Key`；摘要不符返回 409 `plan_changed`。
  - OpenAPI 和前端类型已重新生成。
  - _Requirements: 4.1, 5.1, 5.2_
- [x] 5. 事故详情增加派生字段 `recovery`。控制台：
  - 事故详情的「恢复证据」卡：证据类型、归因（本事故补丁 / 其他轮次 / 自然恢复）、协调原因。
  - Settings 的「工作流一致性协调」卡：只读计划；admin 两步确认后执行。
  - 中英文案齐全；Vitest 6 例（`reconcile.test.tsx`）。
  - _Requirements: 6.1–6.3_
- [x] 6. 集成测试 `tests/integration/test_incident_reconciliation.py`，17 例，使用真实 PostgreSQL，覆盖：
  - RB：natural、other_run、补丁被拒后；
  - RH：有 / 无已验证复原；
  - 活动工作 ×3（审批、验证 job、运行中实验）；
  - 静默期、事后调查；
  - 孤立审批的补丁；
  - dry-run 只读；
  - 幂等、并发、重开后摘要失效、角色、协调边封闭。
  - _Requirements: 7.1_
- [x] 7a. 本地全量检查（VPS 工作树 `e0605a4` + 本分支，2026-11-26）：
  - ruff、mypy（158 个文件）、reuse ledger（全树和 core）、secret scan 均无问题；
  - `pytest -m "not docker"` 766 passed；
  - web typecheck 通过、Vitest 74 passed、build 通过。
- [x] 7b. 推送分支 `31fe848`，CI 45663440115 通过；2026-11-26 按负责人授权以 `--no-ff` 合并进 `integration/2026-11-26`（第一个合并），集成 CI 45738680851 通过。
  - _Requirements: 7.2_
- [x] 8. 实验主机（需负责人授权）：
  - 空闲时部署，先做 `pg_dump` 备份；
  - 以 operator 身份生成 dry-run 计划，存证后提交负责人审核；
  - 负责人以 admin 身份执行；
  - 复查计划为空、审计链完整，同步文档。
  - 进度（2026-11-26）：已在空闲时部署 `336aff8`（功能代码 `8bd5777`），部署前做了 `pg_dump` 备份；dry-run 计划已在只读事务中生成并存证（`docs/evidence/deploy-2026-11-26/reconcile-dry-run.json`，`plan_digest` `sha256:b3a17d4c…`）：cancelled 6，resolved 2，跳过 2，补丁回到 proposed 1。比第一阶段审计少 2 个 RB，原因见证据 README。负责人选择方案 (b)：对 dec2d775 和 f50ae267 做了只读逐条核查，17 条告警中有 5 条是被其他工具或其他服务的成功关闭的，所以这两个事故不能按 RB 协调。重新生成的计划 digest 不变（`docs/evidence/acceptance-2026-11-26/a-reconcile-audit/`）。
  - 执行（2026-11-26 06:07Z）：负责人授权执行 digest `sha256:b3a17d4c4b1de47954440344d73bab6d0be6153b3f8106ad29e4587695127902` 对应的计划。Kiro 按授权用 admin 令牌调用 apply（令牌只在进程内读取），执行前重新核对 digest 一致。结果：RH 6 个 → cancelled，RB 2 个 → resolved，补丁 `9181ed7b` → proposed。`dec2d775` 和 `f50ae267` 没有标为 resolved，而是通过已有的人工转换接口（operator，`POST /incidents/{id}/transitions`）改为 cancelled，理由里写明历史恢复证据不合格、实验已验证复原、修复流程不再需要。审计 seq 2090 → 2102，最终计划为空，审计链 ok（2102 行）。证据：`docs/evidence/acceptance-2026-11-26/a-reconcile-apply/`。注：需求里预估的 "RB 4" 实际为 RB 2 + 人工取消 2
  - _Requirements: 7.3_
