# Design — 历史事故工作流一致性协调

## 位置（全部为 GhostTrace 自有代码；vendored 不动）

- 新模块 `src/ghosttrace/incidents/reconciliation.py`（`# Provenance: original`）：
  - `build_plan(session, *, now) -> Plan`：只读，供 dry-run 与执行共用。
  - `apply_plan(session, plan_digest, *, actor, now) -> Result`：在一个事务里重算计划，比对摘要后执行。
- `src/ghosttrace/incidents/workflow.py`：
  - 新增 `RECONCILE_EDGES`，只开放给执行者 `ghosttrace:reconcile`：`{patch_proposed, verifying, verified, awaiting_approval, reproduced} → resolved`，以及对应的 `→ cancelled`。`cancelled` 原本就允许，`resolved` 是新增。
  - `transition(..., reconcile=True)` 才会查这张表。`check_resolution`（`state` 必须是 `resolved`）照常生效。
  - 公开的 `ALLOWED` 和人工 API 不变。
- 新路由 `src/ghosttrace/api/routers/reconciliation.py`：
  - `GET /api/v1/reconciliation/incidents`（operator）：返回计划。
  - `POST /api/v1/reconciliation/incidents:apply`（admin，必须人工、必须带 `Idempotency-Key`），body `{plan_digest}`。
  - 成功返回 200 和结果；摘要不符返回 409 `plan_changed`；执行者是自动身份返回 403。
- `src/ghosttrace/incidents/repository.py`：事故详情增加派生字段 `recovery_evidence`。
- 控制台 `Settings` 页：新增「状态协调」卡片，展示只读计划表。admin 可见 `ConfirmButton` 两步确认，执行时提交当前 `plan_digest`。时间线已能渲染新的 transition。

## 分类算法

```text
for incident in state=resolved and workflow ∉ {resolved, cancelled}, order by id:
  if active_work(incident):                    skip("active work: …")
  if workflow ∉ RECONCILE_FROM:                skip("not a half-finished repair")   # investigating / post-mortem
  if last transition < 1 h ago:                skip("changed recently")            # quiet period (impl. change)
  if workflow == awaiting_approval and has applied_to_lab patch:  skip("handled by recovery sweep")
  per alert of the fingerprint:
     business      := recovery_operation present AND recovery_event exists AND
                      failed_operation(alert) == (event.service, *operation_of(event.payload)) AND
                      event is server span 2xx/3xx AND event.occurred_at > alert.starts_at
     health_legacy := recovery_route == "/health" AND failed_operation(alert) != (svc, route, "/health")
  if all business:                              RB → resolved
  elif any health_legacy and none unknown and restored_verified_experiment(baseline): RH → cancelled
  else:                                         skip("needs review: …")
patch rule (independent): patch.status == approved_for_lab AND no approval in {active, consumed} → proposed
```

- `failed_operation` 和 `_operation_of` 直接复用 `detection.py` 里的现有函数，保证判定与在线恢复规则完全一致。
- `active_work` 检查以下几项：
  - 未终止的 job：payload 中带本事故补丁、验证或复现 id 的，以及这些行自己的 `job_id`；
  - active 且未过期的审批；
  - `lab_applies.status` 不在终止集合中；
  - 实验 `status ∈ experiments.LIVE`，且 `faulty_commit` 等于本事故任一补丁的 `source_commit`。
- `plan_digest` 的计算方式：把 `[(incident_id, row_version, action, class, sorted evidence ids)]` 和补丁行 `(patch_id, row_version, action)` 按 id 排序，序列化为规范 JSON（排序键、无空格），取 SHA-256。

## 执行事务

1. `SELECT incidents … WHERE id IN (plan ids) ORDER BY id FOR UPDATE`，补丁行同样加锁。
2. 在加锁后的快照上重算计划。摘要不等于请求中的 `plan_digest` 时回滚，返回 409。
3. 逐个调用 `workflow.transition(reconcile=True, expected_version=row_version)`。补丁行用 CAS `UPDATE … WHERE row_version = v AND status = 'approved_for_lab'`。任一处 rowcount ≠ 1 就整体回滚。
4. 追加汇总审计 `reconcile.applied`，details 包含 `{plan_digest, counts, actor}`。
5. 幂等由现有 `IdempotencyRecord` 中间件保证：同一 key、同一请求摘要重放时返回首次响应。

## 预期结果（基于 2026-11-25 审计，执行前会再算一次）

| class | 事故 | 动作 |
|---|---|---|
| RH | f1007871、b2eb821a、e7b0272b、efb8e465、84e566cd、5534448e | workflow → cancelled（理由：旧规则健康检查关闭 + 已验证复原，未应用补丁） |
| RB | dec2d775、f50ae267、cba93b58、55f78d69 | workflow → resolved（理由：业务已恢复，但不是本事故补丁所致） |
| 补丁 | 9181ed7b（cba93b58） | approved_for_lab → proposed（审批已 revoked） |

这个结果只是预测。实际以执行当时重算的计划为准，任何差异都在计划中写明。

## 为什么不采用其他方案

- **直接 `UPDATE workflow_status`**：没有 transition 行和审计记录，违反需求 5，也就是"禁止直接修改数据库状态"。
- **把 RH 也标为 `resolved`**：这些事故的告警是被健康检查关闭的，不是业务恢复证据；标成 resolved 等于伪造恢复。
- **把 `state` 改回 `open`**：需要改写 vendored 生命周期和历史值；而且故障早已由复原移除，重新打开也不符合事实。改用派生字段 `recovery_evidence` 如实标注。
- **放进每轮恢复 sweep 自动执行**：历史数据变更应由负责人确认后才执行。`fb2fdb0` 之后不会再产生 RH 类事故，RB 类将来若再出现，也走同一个 dry-run 加人工执行的流程。

## 测试

文件 `tests/integration/test_incident_reconciliation.py`，使用 pgserver，并复用 `test_approval_and_lab.py` 的 `verified_patch`、`_approve` 和 `accepted_result`：

1. RB，审批过期：计划给出 resolved；执行后 transition 的执行者是 `ghosttrace:reconcile`，reason 写明"不是本事故补丁所致"。
2. RB，补丁被拒（patch_proposed）：执行后 workflow 为 resolved。
3. RH：告警由 `/health` 关闭，且有已验证复原的实验 → cancelled；workflow 不会变成 resolved。
4. RH 缺少已验证复原 → 跳过，原因 needs_review。
5. 活动工作导致跳过，分别覆盖 active 审批、queued 验证 job、运行中实验、进行中 apply。
6. 事后调查：`resolved_at` 之后人工转到 investigating → 跳过。
7. 补丁处于 approved_for_lab 且审批已 revoked → proposed，审计 `patch.reconciled`。
8. dry-run 不写库：审计 seq、行数、`row_version` 都不变。
9. 幂等：同一 key 重放返回首次结果；换新 key 再执行，计划为空，不新增行。
10. 并发：两个会话同时执行同一摘要，一个成功，另一个得到 409，事务回滚、一行不写。
11. 计划生成后事故被重开（state=open）→ 摘要不符，返回 409。
12. 自动身份（`ghosttrace:`、`runner:`、`agent:`）调用执行接口 → 403；operator 调用执行接口 → 403。
13. `recovery_evidence` 派生字段的四种取值。
14. 控制台 Vitest：计划表渲染；非 admin 看不到执行按钮。

## 风险

- **语义扩展**：`→ resolved` 的边只开放给 reconcile 执行者，并且仍受 `check_resolution` 约束。概览统计里 `verified_fixes` 来自验证记录，不来自事故数量，所以不会被抬高；会加测试锁定这一点。
- **生产写入**：只追加行，并对 workflow 和补丁状态做 CAS 前进，没有破坏性操作。执行前对实验主机数据库做 `pg_dump` 备份。
- **审计链**：现有的事务级 advisory lock 保证串行写入，执行后调用 `/audit/integrity` 校验。
