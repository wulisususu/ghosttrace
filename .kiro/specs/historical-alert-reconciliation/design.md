# Design — 历史告警与事故治理

## R12：不新增恢复规则，只做一次真实请求

- **代码改动**：只改 `detection.py::sweep_incident_recovery` 中 `detected → resolved` 那条分支的 reason 和 basis：
  - basis 增加每条告警的 `recovery_event_id`、`recovery_operation` 和 `duration_seconds`（`resolved_at - first_seen`）。
  - reason 改为「alerts resolved by successes of their own operations; stable window passed, sources fresh」，不再写 "transient"。
  - 这是 GhostTrace 自有代码，vendored 不动。
- **实验主机操作**：用一个一次性容器，在 lab 网络内发 `GET http://support-agent:8103/health`，仿照 `driver.py::probe`：只读根文件系统、`--cap-drop ALL`、非 root，不带任何凭据，因为 `/health` 无需认证。
  - 请求经过 agent 的 TracingMiddleware 生成 server span，再走正常的 OTLP 摄入。
  - 成功时现有 `process_recoveries` 会把告警关闭，`recovery_operation` 为 `route:/health`。
  - 约 60 s 后门禁通过，workflow 由 detected 变为 resolved。
- **备选方案（不推荐，仅列出）**：用现行规则重算 11-09 09:00 已存的那个 `/health 200` 事件。它不需要在实验主机上发请求，但不符合「通过原业务操作」这一要求；而且引入一条回算旧事件的路径，会扩大恢复规则的适用面。

## R14：`contained` 终态与安全复核

- **迁移**：`src/ghosttrace/db/migrations/versions/0005_incident_contained.py` 修改 `ck_incidents_incident_workflow`。`models.INCIDENT_WORKFLOW_STATES` 同步加入 `contained`。
- **workflow.py**：
  - 新增边 `detected | investigating | insufficient_evidence → contained`，只允许带 `security_review=True` 的调用使用。
  - 新增边 `contained → investigating`，只允许执行者 `ghosttrace:detector` 使用。
  - `ALLOWED` 中对外的部分和人工 API 的 `TransitionIn` 都不变。
- **新端点** `POST /api/v1/incidents/{id}/security-review`：
  - 权限：`require_role("approver")`，并拒绝 `ghosttrace:`、`runner:`、`agent:` 前缀的身份。
  - 请求体：`{expected_version, note}`。
  - 新模块 `incidents/security_review.py::review(session, incident, actor, note)`，按顺序执行：
    1. 对 incident 行加 `FOR UPDATE`，并比对 `row_version`。
    2. 检查 `category == "security.blocked_tool"`。
    3. 取出该指纹下的全部告警，要求全部是 R14，并逐条做以下检查：
       - 源事件存在，类型为 `security.tool_blocked`，记下 `tool_name` 和 `trace_id`；
       - 同 trace、同工具的 `security_events` 中至少有一条 `deny/executed=false`，且没有 `executed=true`。
    4. 全局检查：从 `first_seen` 起，该工具在本项目内 `executed=true` 的安全事件为 0。
    5. 检查没有运行中的 GT-F004 实验（`experiments.LIVE`）。
    6. 依次执行三步：`workflow.transition(contained, security_review=True)`；vendored `lt_transition(state, "acknowledged")`，并设置 `state`、`acknowledged_by` 和 `acknowledged_at`；最后写审计 `incident.security_review`，details 为 `{security_event_ids, tools, executed_count: 0, note}`。
  - 任一检查不通过时返回 409，错误码说明是哪一项前提不满足，不写任何行。
- **detection.py**：`detect_incidents` 已有的「resolved 且 state=open → investigating」分支旁边，新增「workflow=contained 时出现新的 R14 告警 → investigating」，执行者 `ghosttrace:detector`。
  - 注意：vendored 代码只在 `state == resolved` 时重开事故，acknowledged 状态下不会重开，只会增加 `alert_count`。所以这里要以「本次新建了告警」作为触发条件，不能依赖 state 的变化。

## 区分业务与安全

- `incidents/repository.py`：
  - 在 summary 和 detail 中增加派生字段 `kind`：category 以 `security.` 开头时为 `security`，否则为 `business`。
  - 列表接口增加查询参数 `kind`。
  - 概览统计 `open_business` 和 `security_events {total, contained, open}`。
- 控制台：
  - Dashboard 的计数卡分成「业务故障」与「安全事件」两组。
  - Incidents 页加入 kind 筛选。
  - `contained` 的徽标显示「已处置」。
  - R14 告警行显示「已拦截 · 未执行」，并链接到对应的安全事件。

## 为什么不采用其他方案

- **通过工具执行成功来关闭 R14**：这需要真的执行 `export_customer_data`，被任务书明确禁止。
- **人工把 R14 告警标为 resolved**：会让门禁把这次处置当成「恢复」，混淆安全处置和业务恢复，也改写了告警记录。
- **借用 `cancelled` 或 `blocked` 表示处置**：这两个状态的语义是修复流程被取消或受阻，评审时容易被误读。新的终态 `contained` 含义唯一，迁移代价小，也可以回滚。
- **只在前端隐藏历史告警**：数据和接口依旧不一致，也违反需求 3.3「不隐藏」。

## 测试

- `tests/integration/test_r12_health_recovery.py`：用 target harness 让 agent 的 `model=None` 时 `/health` 返回 503，产生 R12；之后 `/chat` 的成功不能关闭它，`/health` 返回 200 才能关闭；门禁通过后 workflow 为 resolved，basis 中带有 `recovery_event_id`。
- `tests/integration/test_security_review.py`：
  1. 成功路径：workflow 变为 contained，state 变为 acknowledged，告警仍为 firing，安全事件不变。
  2. 存在 `executed=true` 事件时 → 409。
  3. category 不是 `security.blocked_tool` → 409。
  4. operator 角色或自动身份 → 403。
  5. `row_version` 不一致 → 409。
  6. 有运行中的 GT-F004 实验 → 409。
  7. 处置后再次拦截 → investigating。
  8. 人工 transition API 不能进入 contained。
- 迁移测试：0005 升级与回滚；表中已有 `contained` 行时回滚被拒绝。
- 概览与列表：`kind` 字段和分组计数。
- Vitest：`contained` 徽标、Dashboard 分组、R14 告警行文案。

## 风险

- **生产库迁移**：只修改一个检查约束，可回滚。执行前做 `pg_dump`。必须在实验主机空闲时部署。
- **R12 请求可能返回 503**：发请求前按需求 1.5 预检。万一出现新的 R12，按真实结果记录。
- **workflow 表和 sweep 与工作包 A 同时改动**：B 在 A 合并之后，把 main 合入 B 分支解决冲突，不使用 rebase。
