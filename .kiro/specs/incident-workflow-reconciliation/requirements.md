# Requirements — 历史事故工作流一致性协调（incident-workflow-reconciliation）

> Kiro IDE 会话，2026-11-25。负责人工作包 A：「只读审查历史状态不一致事故；实现证据约束、幂等、可审计的状态协调；
> 禁止直接修改数据库状态伪造恢复；覆盖并发、审批失效、活动任务及事后调查等边界情况。」
> 本文件是第一阶段产物：只读审计 + 需求。代码未改动，实验主机未写入。

## 背景

`incidents` 有两套状态：

- `state`（open / acknowledged / resolved）：归 vendored LayerTrace 恢复门禁管理。
- `workflow_status`：归 GhostTrace 修复流程管理。

`sweep_incident_recovery` 只在以下情况把 workflow 同步为 `resolved`：
- workflow 为 `detected`；
- workflow 为 `investigating`，且调查开始早于恢复；
- workflow 为 `awaiting_approval`，且本事故有补丁已 `applied_to_lab`。

其余 workflow（`patch_proposed`、没有已应用补丁的 `awaiting_approval` 等）会一直停在原处，而 `state` 已经是 `resolved`。

## 只读审计结果（实验主机，2026-11-25，全部查询在 `BEGIN TRANSACTION READ ONLY` 中执行）

`state × workflow_status` 分布：open/detected 3、resolved/awaiting_approval 7、resolved/patch_proposed 3、resolved/resolved 47。

10 个不一致事故，按 `state = resolved` 的依据分两类：

| 事故 | 类别 | workflow | 告警关闭依据 | 本事故补丁 | 实验（基线 = 补丁 source_commit） |
|---|---|---|---|---|---|
| `f1007871` (11-09) | code_exception | awaiting_approval | 3× `/health`（修复前规则） | v2 proposed，PASSED/real，从未审批 | `c47be130` restored（TTL），verified、attested |
| `b2eb821a` (11-12) | code_exception | patch_proposed | 3× `/health` | v1 rejected（rehearsal） | `95530848` restored，verified、attested |
| `e7b0272b` (11-12) | code_exception | patch_proposed | 3× `/health` | v2 rejected（rehearsal） | `9822cc09` restored，verified、attested |
| `efb8e465` (11-12) | code_exception | awaiting_approval | 2× `/health` | v1 failed，apply rolled_back（RL-13 演练） | `700a8eb1` restored，verified、attested |
| `84e566cd` (11-12) | code_exception | awaiting_approval | 3× `/health` | v2 proposed，审批 expired | `de0c1b63` restored（TTL），verified、attested |
| `5534448e` (11-22) | code_exception | awaiting_approval | 3× `/health` | v1 proposed，从未审批 | `e53bff11` restored，verified、attested |
| `dec2d775` (11-22) | connection_refused | patch_proposed | 9× `tool:track_shipping`（11-23 09:59，他轮补丁容器） | v1 FAILED，v2/v3 failed | `4d2184bd` restored，verified、attested |
| `f50ae267` (11-22) | connection_refused | awaiting_approval | 8× `tool:track_shipping`（11-23 09:59） | v1 proposed，从未审批 | `97fbdfed` restored，verified、attested |
| `cba93b58` (11-23, run 7) | code_exception | awaiting_approval | 3× `route:/orders/1001`（run 8 的补丁容器） | v1 `approved_for_lab`，审批 revoked | `1a802b9e` restored（TTL），verified、attested |
| `55f78d69` (11-23) | connection_refused | awaiting_approval | 4× `tool:track_shipping`（17:24） | v1 proposed，从未审批 | `6295260b` restored，verified、attested |

其他事实：
- 当前没有活动工作：0 个未完成 job、0 个 active 审批、0 个运行中实验、0 个未终止的 apply。
- 全库 107 条告警由 `/health` 关闭，涉及 34 个指纹。这是 `fb2fdb0` / `f8027e7` 之前的规则造成的，之后的规则要求告警由失败的同一操作关闭。这 34 个指纹里有 28 个事故已是 resolved/resolved，本工作包不改动它们（见需求 6.3）。
- 补丁 `9181ed7b`（run 7）处于 `approved_for_lab`，但它唯一的审批已 `revoked`。原因是当时 apply 阶段撤销审批时没有把补丁退回 `proposed`；新代码已修复这一点，但历史这一行仍不一致。

## 术语

- **业务恢复证据**：告警注解里有 `recovery_operation`；它指向的 `recovery_event_id` 事件存在，是同一服务、同一失败操作（路由或 MCP 工具）的 2xx/3xx server span，并且发生在告警开始之后。这与 `process_recoveries` 现行规则一致。
- **旧规则健康检查关闭**：告警的 `recovery_route` 为 `/health`，没有 `recovery_operation`，且告警失败的操作不是 `/health`。
- **活动工作**：本事故任一补丁、验证、复现关联的未终止 job；active 且未过期的审批；未终止的 apply；`faulty_commit` 等于本事故任一补丁基线、且未终止的实验。

## 需求

### 需求 1 — 只读分类（dry-run）
1.1 系统提供一个只读的协调计划：对每个 `state = resolved` 且 `workflow_status ∉ {resolved, cancelled}` 的事故，给出分类、拟议动作和全部依据。依据包括每条告警的关闭证据、补丁/审批/apply 状态、实验与复原证据。
1.2 生成计划不写任何行。测试断言前后 `audit_events` 的最大 seq、各表行数、各事故 `row_version` 都不变。
1.3 计划有确定的摘要（`plan_digest`），由事故 id、`row_version`、拟议动作和依据 id 计算。同一数据库状态得到同一摘要。

### 需求 2 — 按证据分类
2.1 **RB（业务恢复，本事故补丁未应用）**：全部告警都有业务恢复证据，且没有活动工作。拟议动作：workflow → `resolved`，执行者 `ghosttrace:reconcile`。
    - reason 必须写明「业务已恢复，但不是本事故补丁所致；本事故补丁状态为 X」。
    - basis 列出每条告警的 `recovery_event_id` 与 `recovery_operation`，以及补丁和审批的状态。
2.2 **RH（旧规则健康检查关闭）**：至少一条告警属于旧规则健康检查关闭，没有活动工作，且存在基线匹配的实验处于 `restored`，`restore_verified = true` 且 `attested = true`。拟议动作：workflow → `cancelled`，执行者 `ghosttrace:reconcile`。
    - reason 必须写明：「恢复门禁当时依据健康检查通过（`fb2fdb0` 之前的规则），不是业务恢复证据；故障由实验 X 的已验证复原移除；未应用任何补丁」。
    - 不得把 RH 标为 `resolved`。
2.3 **跳过（needs_review）**：任何其他情况都不改动，计划中写明原因。包括：
    - 证据混合或缺失；
    - 恢复事件找不到；
    - 实验未复原或复原未验证。
2.4 已有补丁 `applied_to_lab` 的 `awaiting_approval` 仍由现有恢复 sweep 处理，本功能不重复处理。

### 需求 3 — 边界情况
3.1 **活动工作**：存在活动工作的事故一律跳过。审批、验证或 apply 进行中的事故不会被协调。
3.2 **审批失效**：审批状态为 expired / revoked / rejected / cancelled，视为没有待决的人工决定。
    - 补丁处于 `approved_for_lab`，但没有 active 或 consumed 审批（例如 `9181ed7b`）：补丁回到 `proposed`。执行者 `ghosttrace:reconcile`，对补丁行做 CAS，写审计 `patch.reconciled`。这与现行 apply 撤销规则一致。
3.3 **事后调查**：workflow 为 `investigating`（例如人工发起的事后调查）时一律不动，因为它不在可协调的状态集合里。最近 1 小时内有任何 workflow 变化的事故也跳过，即「静默期」，表示可能还有人在处理。
    - **实现时的修正（2026-11-26）**：原写法是「`resolved_at` 之后有人工 transition 就跳过」。按实验主机的数据，RH 类事故在故障后约 18 s 就被旧规则判为 resolved，之后人工照常做了验证、拒绝等操作，所以原写法会把全部 RH 事故误判为「事后调查」。已改为上面的规则，并补了测试。
3.4 **并发**：执行时按事故 id 顺序 `SELECT … FOR UPDATE`，并对 `row_version` 做 CAS。任一事故的 `row_version`、拟议动作或依据与计划不符，整批失败（409），一行也不写。
3.5 **重开**：执行前事故若已不是 `state = resolved`，例如同指纹再次触发被重开，就跳过；计划摘要也会因此不符。

### 需求 4 — 幂等
4.1 执行必须带 `Idempotency-Key`，并带 `plan_digest`。同一 key 重放时返回首次结果。
4.2 执行完成后，再生成的计划对已处理事故不再给出动作。第二次执行对它们是空操作，不新增 transition 行或审计行。

### 需求 5 — 授权与审计
5.1 只读计划：`operator` 角色可查看。
5.2 执行：只有人工 `admin` 能执行；`ghosttrace:`、`runner:`、`agent:` 开头的执行者一律拒绝。Agent 只能生成计划，不能执行计划。
5.3 每个改动写一行 `incident_transitions`，并追加一条审计链事件 `incident.transition`，details 含 `reconcile: true`、`plan_digest` 和 `class`。另写一条汇总审计 `reconcile.applied`，记录执行人、计划摘要和处理数量。
5.4 不改写任何已有行：`state`、`resolved_at`、告警、已有 transition、实验、审批的历史值保持原样。只追加行，或对 workflow / 补丁状态做受 CAS 保护的前进。

### 需求 6 — 呈现与范围
6.1 事故详情时间线显示协调 transition，并显示其 class 与 reason。时间线已经从 `audit_events` 渲染，不需要新的数据来源。
6.2 事故详情 API 增加只读派生字段 `recovery`，由告警注解和已记录的 apply、实验计算，不落库，内容如下：
    - `evidence`：`business`、`health_check_legacy`、`mixed`、`other`、`open` 或 `none`；
    - `attribution`：负责人要求区分三种情况，`own_patch`（本事故补丁修复成功）、`other_run`（其他轮次恢复：其他事故的 lab apply 或其他实验）、`natural`（自然恢复）；
    - 逐条告警的明细。

    控制台据此在事故详情显示「恢复证据」卡，解释旧规则的健康检查判定和协调原因，不再把健康检查关闭显示成业务恢复。
6.3 已是 resolved/resolved、但依据旧规则健康检查关闭的 28 个事故不改 workflow，只通过 6.2 的标注如实显示。
6.4 不改 vendored 代码，不改恢复门禁，不改 `ALLOWED` 对人工 API 的开放范围。人工 API 的 `TransitionIn` 仍不提供 `resolved`。

### 需求 7 — 验收
7.1 集成测试使用真实 PostgreSQL（pgserver），覆盖 RB、RH、各类跳过、补丁一致性、幂等、并发、摘要不符、自动执行者被拒、dry-run 不写库。
7.2 本地全量测试和远端 CI 通过后才申请合并。
7.3 实验主机上的执行顺序如下：
    1. 部署（空闲时，按 runbook）。
    2. 我用 operator 身份生成只读计划，存为证据。
    3. 负责人审阅后以 admin 身份执行。
    4. 再生成一次计划，确认为空，并核对审计链完整性。
