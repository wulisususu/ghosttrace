# GhostTrace 架构说明

> 适用版本：2026-11-08 开发快照。需求基线：PRD v1.0；约束：`docs/project-rules.zh-CN.md`；决策：`docs/adr/`。

## 1. 组件与边界

| 组件 | 位置 | 职责 | 信任级别 |
|---|---|---|---|
| 控制面 API | `src/ghosttrace/api/` | REST `/api/v1`、会话/CSRF、幂等、托管控制台 | 可信 |
| Worker | `src/ghosttrace/worker/` | 租约作业队列消费者（诊断、补丁、派发）+ 周期清扫（数据源陈旧、Incident 检测与恢复、实验截止、Runner 离线、审批过期、数据保留） | 可信 |
| Lab Runner | `src/ghosttrace/runner/agent.py` + `executors/` | 在独立 Lab 主机上拉取作业，在加固沙箱中执行复现/验证/Lab 操作 | 可信主机，执行不可信代码 |
| 容器探针（可选） | `_vendor/layertrace/agents/vm_probe/` + `api/routers/probes.py` | Lab 主机上经只读 socket 代理采集容器库存/事件/心跳，凭据有效期短、可撤销（ADR-0012） | 可信主机，只读 Docker |
| 靶场 | `examples/customer-support-agent/` | LangGraph Agent + MCP + Order API + PostgreSQL，GT-F001…F006 故障目录 | 被测对象（不可信数据源） |
| 控制台 | `apps/web/` | React + TypeScript，类型由 OpenAPI 生成 | 浏览器 |

控制面不持有 Docker 权限；Runner 主动拉取，控制面从不连接 Lab 主机（ADR-0007）。

## 2. 数据流（GT-F001）

1. **采集**：靶场通过 OTLP/HTTP（`/api/v1/otlp/v1/traces`）和 LayerTrace 事件契约（`/api/v1/events:batch`）上报；源端由 LayerTrace `redaction` 脱敏，入库前再经 AI Aegis `mask_sensitive_value` 二次脱敏。
2. **归一化与身份**（身份权威 `GHOSTTRACE_IDENTITY_AUTHORITY`：默认 `telemetry` 由遥测自注册实例；`probe` 时由 LayerTrace 探针库存命名实例，遥测事件先标 unresolved，库存到达后补关联并重算投影；未解析身份可由 operator 在控制台确认，ADR-0012）：`ingestion/otlp.py` 把 span/异常映射为 `NormalizedEvent`；LayerTrace `inventory` 以「完整容器 ID / service.instance.id + 启动时间」建立 `ServiceInstance`，同名不等于同一实例。
3. **任务投影**：LayerTrace `tasks/projection.py` 由事件投影 `TaskRun`；容器退出/OOM 事实经 LayerTrace `task_interruption.py` 把仍在运行的任务推断为 `interrupted/inferred`。
4. **Incident**：GhostTrace 规则告警 → LayerTrace `fingerprint_for` 聚合、`association` 只沿运行/依赖边扩散；显式 trace/task id 优先于时间窗口。
5. **诊断**：LayerTrace `diagnosis/service.py`（不可变修订、输入签名去重、只引用已持久化证据）在 GhostTrace 模型上运行；规则 R0–R4（LayerTrace）+ R10–R14（GhostTrace，同一 evaluator 接口与 schema）。R10 把异常栈定位到授权仓库内的文件/行。
6. **LLM（可选）**：`rca/` 只让模型输出结构化假设；确定性校验器核对证据 ID 存在、路径授权、与事实不冲突，输出 `supported / partial / insufficient_evidence / contradicted`。
7. **复现**：`reproduction/manifest.py` 生成清单（代码 SHA、依赖锁、镜像 digest、输入、故障条件、种子、超时、≥3 次）；派发 `repro.run` 给 Runner。
8. **补丁**：`repair/` 在一次性 git worktree 中生成 unified diff；Diff 策略（路径白名单、拒绝删除/重命名/二进制/权限/依赖变更）+ AI Aegis `secure_path_join` + `SkillScannerService` 风险扫描。
9. **验证**：`verify.run` —— before（未修复，故障测试须通过以证明故障存在）/ after（修复后验证测试通过）/ 冻结回归集（取自 baseline）；`verification/service.py` 给出判定，`verified` 只对真实执行成立（数据库 CHECK 约束）。
10. **审批与应用**：`approval/service.py`（改写自 AI Aegis JIT）—— 单次、15 分钟/1 小时过期、绑定补丁 digest + 版本 + 目标 + baseline SHA + 验证记录；作者不能批准自己的补丁；自动化主体不能批准；拒绝补丁在同一事务内撤销其有效审批。应用是一个 Saga（`approval/lab_apply.py`，ADR-0013）：请求事务只消费审批、写 `lab_applies`（`requested`）并入队 Worker 步骤作业（outbox），不碰 git；Worker 在行锁下逐步执行「提交到授权实验仓库（带 `GhostTrace-Lab-Apply` trailer）→ 派发 `lab.apply_patch`」，每步先检查 lab HEAD，崩溃后重跑会认领自己的提交而不重复提交；Runner 失败只改数据库并排入回滚步骤；对账清扫重排丢失的步骤，无法识别的 git 状态进入 `needs_attention`。
    **应用验收**（ADR-0014）：Runner 在同一个 `lab.apply_patch` 作业里依次验证 `deployed`（唯一带标签的容器运行的是由该提交构建的镜像）→ `health_verified`（Docker 健康或无健康检查时稳定运行，order-api 在 Lab 网络内 `GET /health` 返回 200）→ `business_recovered`（以批准所依据的验证的验证测试、冻结回归集和失败请求重放对正在运行的 Lab 执行）；首个失败阶段即停止，上传 `lab_acceptance` 证据，自动重新部署批准的基线并复查健康，Saga 回滚实验仓库。只有经过签名核验的结果到达 `business_recovered`，补丁才是 `applied_to_lab`。
11. **恢复**：LayerTrace 恢复门禁（告警全部恢复 + 稳定窗口 + 数据源非 stale）之上再要求新的业务成功证据，Incident 才 `resolved`。

## 3. Incident 工作流

```text
detected → investigating → reproduced → patch_proposed → verifying → verified → awaiting_approval → resolved
     ↘ insufficient_evidence / blocked / failed / cancelled（可回到 investigating，cancelled 为终态）
resolved → investigating（同一指纹再次触发时重开）
```

转换在事务内以 `row_version` CAS 执行，每次转换写入 `incident_transitions` 与哈希链审计事件（`incidents/workflow.py`）。模拟执行的结果永远不推进工作流。

## 4. 接口（`src/ghosttrace/domain/ports.py`）

`TelemetryProvider`、`IncidentRepository`、`DiagnosisEngine`、`SecurityProvider`、`LLMProvider`、`LabRunner`、`FaultInjector`、`PatchGenerator`、`PatchVerifier`、`ApprovalService`。装配在 `wiring.py` / `composition.py`；测试只替换外部依赖（模型厂商、Docker）。

## 5. 安全边界

- **工具执行点**：靶场 Agent 的每次工具调用经 `sdk/guard.py`（LangChain `AgentMiddleware`）→ `security/aegis.py`：AI Aegis 五段管线 + 工具权限引擎 + Guardian/社区规则（只作证据）。deny 时工具不执行（哨兵文件证明）；Aegis 不可用时敏感工具拒绝（fail closed），只读查询按显式策略降级并标 `security_source_unavailable`。
- **沙箱**（`runner/executors/docker.py`）：非 root、`--cap-drop ALL`、`no-new-privileges`、只读根 + noexec tmpfs、CPU/内存/PID 上限、每作业 `--internal` 网络、无 Docker socket/HOME/SSH/凭据；拒绝把密钥类环境变量传入沙箱；超时后按名称删除容器；所有 docker 调用为参数列表，无 `shell=True`。
- **Runner 身份与证据**（ADR-0015）：真实 Runner 由管理员预注册（执行器、能力、Lab target、固定的 Ed25519 节点公钥），凭注册密钥 + 节点私钥签署的一次性挑战登记；每个 real 结果附签名证据清单，绑定作业、租约、参数摘要、结果摘要与上传产物摘要，控制面核验通过才接受。`execution_mode=real` 本身不算证据。签名证明「出自哪个节点、未被篡改」，不证明主机真的执行了（无硬件远程证明）。
- **Lab 门控**：只操作带 `ghosttrace.lab=true` 与服务标签的容器，按完整容器 ID；每个实验有截止时间与独立恢复路径（ADR-0005）。
- **导出**：工具执行决策可经 AI Aegis `siem_ocsf` 编码为 OCSF 1.3.0（class 1007，`raw_data` 恒为空）拉取导出。
- **审计**：只追加 SHA-256 哈希链（改写自 AI Aegis，PostgreSQL 事务锁串行化），`GET /api/v1/audit/integrity` 校验。
- **API**：Bearer 令牌或签名会话 + CSRF；角色 viewer/operator/approver/admin/ingest；关键写接口强制 `Idempotency-Key`；请求体大小与速率限制；统一错误体（LayerTrace `errors.py`）。

## 6. 存储

PostgreSQL 16（JSONB 优先），Alembic 迁移（`src/ghosttrace/db/migrations/`）。控制面库与靶场库分离（ADR-0008）。保留策略沿用 LayerTrace（事件/诊断 30 天，证据过期保留摘要并标 `source_expired`），被补丁/复现引用的诊断保留（ADR-0011）。

## 7. 部署形态

- 开发：无 Docker，`pgserver` 提供 PostgreSQL；`make preview` 本地预览（脚本化模型 + 模拟 Runner）。
- 控制面：`deploy/Dockerfile` + `deploy/compose.yaml`。2026-11-09 已在 EC2 上构建并运行，API/worker 均为只读根（RL-02、RL-10 PASS）。
- Lab 主机：`deploy/lab-host/`，包括基础镜像、靶场栈、Runner systemd unit、容器探针与只读代理、沙箱逃逸测试。手册见 `docs/runbooks/remote-lab.md`。
  - 已在同一台 EC2 的 rootless Docker 上运行（RL-01、07、08、11、13、14 PASS，RL-06、15 PARTIAL）。控制面与 Lab 同机，偏离 ADR-0007 的分机部署。
  - 容器探针在真实 Docker 上尚未运行（RL-12 NOT_RUN）。
  - 逐项结果以 `docs/plan/remote-lab-pending.md` 为准。
