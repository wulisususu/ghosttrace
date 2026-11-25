# Requirements — 历史告警与事故治理（historical-alert-reconciliation）

> Kiro IDE 会话，2026-11-25，负责人工作包 B。原文要求：「核查 R12 和 R14 的真实证据。R12 通过原业务操作及现有恢复门禁
> 处理。R14 必须保留安全拦截证据，不执行被禁止的工具来关闭告警。区分历史安全事件与当前业务故障。」
> 第一阶段：只读审计与需求。代码未改，实验主机未写入。

## 只读审计结果（2026-11-25，`READ ONLY` 事务）

实验主机上有 4 条 `firing` 告警、3 个 open/detected 事故，全部来自 2026-11-09。

### R12（`9c5687b7`，事故 `e26ca776`，dependency.unavailable，P2）

**与任务书前提不符。** 这条告警不是 GT-F003 的 503 故障文件造成的：
- 源事件属于 `support-agent`，是 `GET /health` 返回 503，时间 11-09 07:56:50Z。此时距首次部署不久，GT-F003 的首次运行在 11-12。
- `GET /health` 只在模型未配置时返回 503（`service.py`：`model_unavailable`）。它不调用模型，也没有副作用。真实模型（RL-03）是当天稍后才接入的。
- 因此它失败的「原业务操作」是 `support-agent` 的 `GET /health`，不是 `/orders/1001`。
- 当天 09:00 已有一个 `support-agent /health 200` 的 server span，但没有关闭这条告警。原因有两点：
  - 当时的恢复规则绑定实例，而 `fb2fdb0` 之后改为按服务加操作匹配；
  - 恢复只处理新摄入的事件，不会回头重算旧事件。
- 从那之后，`support-agent` 再没有 `/health` span，全库只有这 2 个。
- 源事件仍在。最早的事件是 11-09 07:52，未被保留期清理。

### R14（`1657cbbb`、`f43c4cf4` → 事故 `383d4deb`；`8848ade3` → 事故 `a8a4b4b3`；security.blocked_tool，P1）

- **来源**：3 个源事件都是 `support-agent` 的 `security.tool_blocked`，工具 `export_customer_data`，时间 09:31:22、09:32:47、09:34:18。
- **安全事件**：每个 trace 恰好有 1 条 `security_events`，`decision=deny`，`executed=false`，规则 `aegis.tool_permission:export_customer_data`。
- **触发场景**：这三个时间点都不在任何 GT-F004 实验的窗口内。当天的 GT-F004 实验依次是 09:24、09:28–09:29、09:35–09:36。所以这三条应是 RL-07 记录的脚本化拒绝路径演练，即通过 agent 的真实防护和 MCP 发起的工具调用。
- **为什么一直 firing**：R14 不在任何恢复规则内，全库 3 条 R14 告警全部是 firing，从未有一条恢复过。按现行设计，它们只有在被禁止的工具真正成功执行后才可能关闭，而这正是任务书禁止的做法。
- **全库安全事件**：deny/executed=false 5 条，allow/executed=true 83 条，allow/executed=false 1 条。

## 需求

### 需求 1 — R12：通过原业务操作和现有恢复门禁关闭
1.1 关闭 R12 只能依靠一次新的真实请求：`support-agent` 上的 `GET /health` 返回 2xx，由该服务的 TracingMiddleware 记录为 server span，经正常摄入后，由现有的 `process_recoveries` 匹配。匹配条件是同一服务、同一操作（`route:/health`），并且发生在告警开始之后。
1.2 之后由现有的恢复门禁（全部告警 resolved、60 s 稳定窗口、采集源新鲜）把事故 `state` 置为 resolved，再由现有 sweep 把 workflow 从 detected 推进到 resolved。
1.3 不改恢复规则，不改门禁，也不回算 11-09 09:00 的旧事件。
1.4 workflow 推进的 reason 和 basis 必须如实反映情况：basis 要包含关闭各条告警的 `recovery_event_id` 与 `recovery_operation`，以及事故持续时长，不能笼统写成「瞬时自恢复」。
1.5 发请求之前先确认 agent 的模型已配置：Docker 健康状态正常，`/api/v1/integrations` 中 llm 为 connected。如果请求返回 503，会产生一条新的 R12，这是真实结果，如实记录，不做任何掩盖。

### 需求 2 — R14：安全处置，不执行被禁止的工具
2.1 新增一个 workflow 终态 `contained`，表示危险动作已被拦截、确认未执行，并经人工安全复核。只有 `security.blocked_tool` 类事故可以进入这个状态。
2.2 进入 `contained` 只有一条路径：安全复核 API。执行者必须是人工 `approver`，自动身份一律拒绝。以下前提全部满足才放行（fail closed）：
    - 事故的每条告警都是 R14，源事件 `security.tool_blocked` 存在；
    - 每条告警所在 trace 有该工具的 `security_events`，且 `decision=deny`、`executed=false`；
    - 从事故 `first_seen` 起，该工具没有任何 `executed=true` 的安全事件；
    - 当前没有运行中的 GT-F004 实验。
2.3 复核会产生以下效果：
    - workflow → `contained`：写 transition 行和审计，basis 含 `security_event_ids`、`executed_count=0`、复核人和备注；
    - 事故 `state` 按 vendored 生命周期从 open → acknowledged，`acknowledged_by` 记为复核人；
    - 追加审计 `incident.security_review`。
2.4 告警、安全事件和源事件一律不改。R14 告警保持 firing，因为它们没有恢复；控制台把它们显示为「已拦截 · 已处置」。
2.5 处置之后如果同指纹又出现新的 R14，workflow 从 `contained` 回到 `investigating`，执行者 `ghosttrace:detector`，reason 为「处置后再次拦截」。新的拦截不能被已有的处置掩盖。

### 需求 3 — 区分历史安全事件与当前业务故障
3.1 事故列表和概览要把两类事故分开：业务故障（非 `security.*` 类别）和安全事件（`security.*` 类别）。概览中「未解决业务故障」的计数不包含已处置的安全事件，安全事件单独计数，并标出其中已处置的数量。
3.2 事故 API 增加只读派生字段 `kind`，取值 `business` 或 `security`，由 category 推出，不落库。
3.3 所有页面都保留原始告警、安全事件和审计记录，可以查看，不隐藏。

### 需求 4 — 迁移与兼容
4.1 Alembic 迁移 `0005` 只把 `contained` 加入 `incident_workflow` 检查约束，可回滚。回滚前如果存在 `contained` 行，迁移拒绝执行。
4.2 前端文案补齐中英文；`StatusBadge` 能识别 `contained`。

### 需求 5 — 验收
5.1 集成测试（pgserver，真实 agent 和 MCP 测试线束）覆盖以下场景：
    - R12：agent `/health` 先 503 后 200，告警只被 `/health` 的成功关闭，`/chat` 的成功不会关闭它；
    - R14 处置：成功路径，以及每个前提不满足时被拒绝的路径；
    - 处置后再次拦截；
    - 概览的分类计数；
    - 迁移的升级和回滚。
5.2 本地全量检查和远端 CI 通过后申请合并。合并顺序排在工作包 A 之后，因为两者都改 workflow 表和 sweep。
5.3 实验主机操作需要负责人授权，并串行执行：
    1. 空闲时部署，包括迁移，先 `pg_dump` 备份；
    2. 预检；
    3. 发一次 `support-agent GET /health`，等门禁通过后取证；
    4. 负责人在控制台对 `383d4deb` 和 `a8a4b4b3` 执行安全复核；
    5. 复查概览分类和审计链。
