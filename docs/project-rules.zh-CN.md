# GhostTrace 项目规则（开发宪章）

> 版本 v1.0｜2026-11-07｜适用范围：本仓库全部代码、文档、测试与提交
> 需求基线：[`GhostTrace_PRD_v1.0_2026-11-08.md`](../GhostTrace_PRD_v1.0_2026-11-08.md)（下称 PRD）
> 本文件只能由项目负责人（用户）修改；开发智能体发现规则与事实冲突时，停下来提出，不得自行放宽。

---

## 0. 规则优先级

1. **安全红线与不造假红线**（§6、§7）——任何情况下不得突破。
2. **本规则**——尤其是 §2「代码级沿用」与 §3「强制沿用清单」。
3. **PRD**——目标与验收基线。
4. 其他文档、个人习惯、上游仓库内的说明。

本规则与 PRD 冲突时：先停下，向用户说明冲突点和建议，由用户裁决；裁决结果写入 `docs/adr/`。

---

## 1. 目录与仓库边界

```text
/opt/projects/ghosttrace/          ← GhostTrace 仓库根目录，所有新代码直接放这里
├── ai-aegis/                      ← 只读参考：AI Aegis 上游镜像（不属于 GhostTrace）
├── LayerTrace/                    ← 只读参考：LayerTrace 上游镜像（不属于 GhostTrace）
├── GhostTrace_PRD_v1.0_2026-11-08.md
└── （GhostTrace 自己的代码、文档、测试……）
```

- `ai-aegis/` 与 `LayerTrace/` **只读**：不修改、不格式化、不在其中运行会写文件的命令、不在其中执行 git 写操作。
- 两个参考目录必须写入 GhostTrace 的 `.gitignore`，**不得整体提交进 GhostTrace 仓库**。GhostTrace 需要的上游代码只能通过 §2.2 的三种方式进入。
- 两个目录属主是 root，读取 git 信息需要 `git -c safe.directory='*' -C <dir> ...`。
- 上游锁定版本（本规则编写时核对的镜像提交）：

| 上游 | 官方仓库 | 本地镜像 | 锁定 commit |
|---|---|---|---|
| LayerTrace | https://github.com/chennaji9/LayerTrace | `LayerTrace/`（Forkerr 镜像，`main`） | `2c500731c4011d1a0d510856ae82956e54cec531` |
| AI Aegis | https://github.com/Goodevenin9/ai-aegis | `ai-aegis/`（Forkerr 镜像，`master`） | `f95d5b86afdd4be1ecfad9ad57442439eb815098` |

  发布前必须确认该 commit 存在于官方仓库；若不存在，改锁官方仓库对应提交并重跑全部上游相关测试。镜像的提交历史不得记作 GhostTrace 的开发记录（PRD §2.2）。

---

## 2. 借鉴总原则（本项目最核心的规则）

### 2.1 什么叫「沿用」

GhostTrace 的核心机制与核心算法**必须直接使用两个上游项目的真实代码**，并在 GhostTrace 运行时真实执行。**只参考思路、照着重写一遍，不算沿用。**

| 计入「沿用」 | 不计入「沿用」 |
|---|---|
| 依赖直调：以锁定版本的包形式安装，`import` 上游模块并调用其函数/类 | 读了上游代码后按自己理解重写 |
| 逐文件移植（vendored）：把上游文件原样复制进来，只改 import 路径等必要适配 | 只沿用命名、目录结构或文档描述 |
| 移植改写（adapted）：保留上游算法主体，仅把数据访问层换成 GhostTrace 模型 | 「受上游启发」的新实现（只能标 `inspired by`） |
| 运行上游服务并通过其真实 API 集成（如 Aegis sidecar） | 复制上游的结果数据、截图或报告 |

### 2.2 强制规则

1. **上游已有的能力必须用上游代码。** §3 清单中的每一项都是强制项；开发对应模块时，第一步是打开上游源文件，第二步才是写 GhostTrace 代码。
2. **禁止重写上游已有算法。** 如果确实需要改动算法行为（不是数据访问层），必须先写 ADR 说明原因，并保留上游原实现的测试作为对照。
3. **上游测试一并移植。** 逐文件移植或移植改写的模块，其上游单元测试（如 `LayerTrace/tests/unit/diagnosis/*`）要一起移植并在 GhostTrace 中通过，以证明算法行为未被改坏。
4. **三种接入方式按上游区分：**
   - **AI Aegis → 依赖直调为主 + sidecar 集成。** 其核心模块（`pretool_pipeline`、`immune_learning`、`guardian.runtime`、`core.tool_permissions.engine`、`utils.security`、`local_analyzer`）已实测可在不装 FastAPI/aiosqlite 的情况下直接 `import` 并运行。以锁定 commit 的 git 依赖安装 `ai-aegis` 与 `aegis-sdk-langgraph`，不复制其源码。只有与 SQLite 仓储深度耦合的部分（哈希链审计、JIT 授权）采用移植改写到 PostgreSQL。
   - **LayerTrace → 逐文件移植/移植改写为主 + 可选在线适配器。** 原因（写入 ADR-0002）：LayerTrace 的 Python 顶层包名是 `apps`、`agents`、`packages`、`integrations`、`workloads`，作为依赖安装会污染命名空间并与 GhostTrace 冲突；其数据库模型绑定 ZSvirt 租户结构。其纯算法模块（`association.py`、evaluator、`rule_loader.py`、`redaction.py`、`spool.py` 等）已实测可独立导入。移植代码统一放在 `src/ghosttrace/_vendor/layertrace/`。另保留 `LayerTraceAdapter`（读取在线 LayerTrace 实例的 `/api/v1/tasks`、`/api/v1/incidents`）作为 P1 可选项，只有真实调用成功才显示 `connected`。
5. **改写边界：** 移植改写只允许改动「数据从哪里来、存到哪里去」（ORM 模型、session、配置读取、import 路径）。判定逻辑、阈值语义、证据规则、状态约束保持上游原样；阈值数值可通过配置覆盖，但默认值与上游一致。

### 2.3 70% / 30% 的口径

- **统计范围：** 后端核心引擎，即 `src/ghosttrace/` 下的采集、关联、诊断、复现、修复、验证、策略、审计、Lab、作业模块。**不计入：** 被测靶场 `examples/customer-support-agent/`、前端 `apps/web/`、测试、部署脚本、文档。
- **双重统计：**
  1. **能力清单口径（主口径）：** §3 列出的上游能力项与 §4 列出的原创能力项，按数量与重要性占比约 7 : 3。
  2. **代码行口径（辅助）：** 每个核心模块文件头必须声明来源类别（见 §5.1）；`scripts/reuse_ledger.py`（M0 编写）按类别统计「上游直调/移植/改写代码 + 调用上游的胶水代码」与「原创代码」的行数，目标区间 **65%–75% 上游**。
- **「沿用」的认定只看 §2.1 左列**；只借思路的代码一律算原创，但必须标 `inspired by`，且不能拿来凑 70%。
- 每个里程碑结束时更新 `docs/upstream-integration.md` 中的沿用台账（§5.3），偏离区间要写明原因。

---

## 3. 强制沿用清单（必须用到的上游代码）

「方式」列：**直调** = 锁定依赖后 import 调用；**移植** = 逐文件复制只改 import；**改写** = 保留算法、换数据层；**集成** = 运行上游服务并调用其 API。

### 3.1 来自 LayerTrace（`2c50073`）

| 编号 | 上游源文件 | 方式 | 在 GhostTrace 中的用途 | PRD |
|---|---|---|---|---|
| L1 | `apps/control_plane/diagnosis/association.py`（`affected_instances` / `baseline_instance_starts` / `affected_tasks` / `related_event` / `owning_containers`） | 移植 | Incident 关联的因果范围：只沿运行/依赖边扩散，**容器故障不经宿主扩散到兄弟容器**，按实例代次起始时间截断，不做时间相近的兜底关联 | FR-03 |
| L2 | `apps/control_plane/diagnosis/rule_loader.py` + `specs/001-zsvirt-observability-mvp/contracts/diagnostic-rule.schema.json` + `rules/*.yaml` 格式 | 移植 | 诊断规则引擎：规则为无可执行代码的 YAML，Schema 校验，`FORBIDDEN_RULE_KEYS` 拒绝可执行字段，evaluator 必须在注册表内，规则版本与 evaluator 版本强绑定 | FR-04 |
| L3 | `apps/control_plane/integrations/protocols.py`（`CandidateEvaluation`、`DiagnosticContext`、`SourceHealth`、`CapabilityReport`、`StandardEvent`、`EvidenceSummary` 等） | 移植 | 诊断内部契约与数据源健康契约；GhostTrace 的 Pydantic 外部契约在此基础上扩展 | FR-02/04 |
| L4 | `apps/control_plane/diagnosis/evaluators/r0_process_exit.py` … `r4_resource_pressure.py` 及对应 `rules/R0..R4*.yaml` | 移植 | R0 进程退出、R1 OOM（P1 GT-F008，单独 exit 137 不判 OOM）、R2 CPU 配额（P1 GT-F007）、R3 工具失败（GT-F003 的基础）、R4 资源压力。**GhostTrace 新增的 evaluator 必须采用同一接口**（`evaluate_xx(ctx) -> dict` + `Evaluator` 类 + `build()` + `EVALUATOR_VERSION`） | FR-04、§7 |
| L5 | `apps/control_plane/diagnosis/service.py`（`generate_revision`、`input_signature`、`sweep_pending_diagnoses`） | 改写 | 不可变诊断修订（同一 Incident 单调递增）；按 high>medium>low 排序；输入签名不变则不生成新修订；只引用已持久化的证据 ID；区分观测影响与潜在影响；无候选时输出「证据不足」 | FR-04.4–6 |
| L6 | `apps/control_plane/diagnosis/context.py`（`build_context`） | 改写 | 诊断窗口（症状前 120s / 后 30s，可配）、时钟偏差超阈值 → `time_confidence=degraded`、拓扑截断标记 `context_truncated` | FR-02、FR-04 |
| L7 | `apps/control_plane/diagnosis/evidence.py` | 改写 | `EvidenceRecord`：只保存摘要白名单字段与查询参数，稳定 `source_ref`（`event:<id>` 等），过期后保留记录并标 `source_expired` | FR-02、§9 |
| L8 | `apps/control_plane/diagnosis/baseline.py`（`compute_baseline`、`_percentile`、`alert_exclusion_windows`） | 改写 | 健康基线：P95、最少样本数（默认 30）、排除事件时段；用于 GT-F003 瞬时/持续判定的参考和 GT-F007 | FR-04、§7.3 |
| L9 | `apps/control_plane/diagnosis/task_interruption.py` | 改写 | 由容器退出事实推断关联任务中断 | FR-03 |
| L10 | `apps/control_plane/inventory/identity.py`、`temporal_graph.py`、`relationships.py`、`unresolved.py` | 改写 | `ServiceInstance` 身份：完整容器 ID + 启动时间；**同名不等于同一实例**，名称/IP 只作提示；关系带 `valid_from/valid_to`；按故障时刻读取拓扑；未解析身份记录与重关联 | FR-02、§11.5 |
| L11 | `apps/control_plane/ingestion/redaction.py`（`redact_attributes`、`scrub_value`、禁止键/允许键） | 移植 | 入库前第一道脱敏：排除 prompt/completion/工具参数原文/Authorization/Cookie/环境变量等键，值内令牌/手机号/邮箱替换，记录被移除的键名（不含值） | FR-02、§11.4 |
| L12 | `apps/control_plane/ingestion/repository.py`（`ingest_batch`、`resolve_pending_events`） | 改写 | 事件批量幂等入库、迟到事件按发生时间关联、待解析身份的补关联 | FR-02、§9.4 |
| L13 | `apps/control_plane/incidents/service.py`（`fingerprint_for`、`transition`）、`recovery.py`（`can_recover`）、`event_alerts.py`、`silence_service.py`（P1） | 移植/改写 | Incident 指纹聚合与重开；**恢复门禁**：全部告警恢复 + 稳定窗口 + 数据源非 stale 才能恢复。GhostTrace 的 `resolved` 在此基础上再要求「新业务成功证据」（PRD §11.5） | FR-03、FR-08 |
| L14 | `apps/control_plane/tasks/projection.py` | 改写 | 由事件投影出 `TaskRun` 状态与分段耗时 | FR-03 |
| L15 | `agents/vm_probe/`（`spool.py` 的 `BoundedSpool` 与 `backoff_delay`、`docker_client.py`、`socket_proxy.py`、`discovery.py`、`events.py`、`metrics.py`、`identity.py`） | 移植 | GhostTrace 容器采集器：只读 Docker 代理、SQLite 持久 outbox（**只有完整 ACK 才删除**）、断线按原事件 ID 补传、容量与时间上限、丢弃与数据缺口记录 | FR-02、PRD 架构图 |
| L16 | `scenarios/real_lab.py`、`apps/control_plane/scenarios/executor.py`、`authorization.py` | 改写 | Fault Lab：标签门控（改为 `ghosttrace.lab=true`）+ 完整容器 ID；注入前保存原配置快照；**独立 watchdog 必须先于注入启动并确认就绪**；`flock` 状态锁；单次最长 180s；恢复后校验；`restore_failed` 路径 | §7.1、FR-10.7 |
| L17 | `apps/control_plane/auth.py`（`Principal`、`require_scope`、`ensure_resource_scope`）、`web/session.py`、`middleware/transport_security.py`、`api/errors.py`、`api/pagination.py` | 改写 | API 认证与作用域（扩展为 viewer/operator/approver）、签名会话 + CSRF、统一错误响应、分页上限 | §10、§10.2 |
| L18 | `apps/control_plane/worker.py`（周期 Job 循环）、`retention.py` | 改写 | 周期性清扫：数据源陈旧检测、实验到期恢复、诊断修订、数据保留。（带租约的作业队列是原创，见 §4） | §9.4 |

### 3.2 来自 AI Aegis（`f95d5b8`）

| 编号 | 上游模块 | 方式 | 在 GhostTrace 中的用途 | PRD |
|---|---|---|---|---|
| A1 | `aegis.app.services.pretool_pipeline`（`run_pretool_pipeline`、`PreToolContext`、`SessionDriftStore`、`PipelineConfig`、`PipelineDecision`） | 直调 | 工具执行前五段判定 Boundary → Capability → Radius → Drift → Friction，用于目标 Agent 工具调用和 GhostTrace 自身的 Lab 应用动作。**无人值守（headless）时 confirm 自动升级为 block**，GhostTrace Worker 一律按 headless 处理 | FR-09、GT-F004 |
| A2 | `aegis.app.services.immune_learning`（`ImmuneMatcher`、`BehaviorProfile`、`extract_behavior_profile`） | 直调 | 工具调用序列/能力序列/半径序列相似度匹配；用于 P1 GT-F006（重复调用/循环识别）和 A1 的输入 | FR-09、§7.3 |
| A3 | `aegis.core.tool_permissions.engine`（`evaluate_tool_call`、`PermissionDecision`、`RISK_SCORES`、限流）+ `rules/tool_permissions/aegis_tool_essential.yml` 的注册表格式 | 直调 | 工具权限注册表：GhostTrace 为靶场工具写同格式 YAML（`get_order`/`track_shipping` 为 read，`request_refund` 为 write 且需确认，危险工具为 deny），由 Aegis 引擎裁决 | FR-09 |
| A4 | `aegis.guardian.runtime`（`GuardianModel`、`analyze`）及随包模型资产 | 直调 | 对低可信内容（订单备注、工具返回、MCP 响应、日志片段）做提示注入检测，结果作为证据和 A1 的输入。**它不是安全边界**，边界是工具执行点的策略裁决 | §11.3、GT-F004 |
| A5 | `aegis.core.modes.local.local_analyzer` + `rules/community/*.yml` | 直调 | 社区规则检测；命中的规则 ID 写入 `SecurityEvent.rule_id` | FR-09 |
| A6 | `sdks/aegis-sdk-langgraph`（`secure_middleware`、`AegisClient`、`Verdict.decisive`）+ `aegis-app` 服务（sidecar） | 集成 | 目标 LangGraph Agent 工具执行边界的真实接入（`create_agent(..., middleware=[secure_middleware(mode="enforce")])`）。**SDK 网络路径默认 fail-open，GhostTrace 对敏感/破坏性工具必须强制 `fail_closed=True`**；Aegis 的裁决经其 API 拉取并映射为 `SecurityEvent` | §5.2、FR-09 |
| A7 | `aegis/app/database/repositories/custom_tools.py`（`_compute_audit_row_hash`、串行化「读尾 → 计算 → 插入」、`verify_audit_chain`） | 改写 | GhostTrace `AuditEvent` 只追加 SHA-256 哈希链（SQLite → PostgreSQL，用事务级锁串行化），提供校验接口；报告中写明校验范围和密钥假设 | FR-11、§11.5 |
| A8 | `aegis/app/database/repositories/jit_access.py` + `app/server/routes/jit_access.py` | 改写 | `Approval`：授权必须有界（无无限期授权）、待审请求数量上限、记录只做状态转换永不删除。GhostTrace 进一步收紧为：**单补丁 / 单目标 / 绑定 `baseline_sha` / 一次性 / 有过期时间** | FR-08、§5.2.4 |
| A9 | `aegis.app.services.skill_scanner`（`SkillScannerService`，10 类发现：network_domain、env_var_read、shell_exec、code_exec、dynamic_import、file_write、base64_literal、compiled_code、symlink_escape、missing_manifest） | 直调 | **补丁风险扫描**：对候选 Diff 所在临时工作区做静态扫描，结果写入 `PatchCandidate.risk`；critical/high 直接拒绝应用。注意：构造需 `DatabaseConnection`（依赖 aiosqlite），扫描路径限制在 `$HOME`/`$TMPDIR` 下，M0 Spike 先验证调用方式 | FR-06 |
| A10 | `aegis.utils.security`（`secure_path_join`、`validate_file_path`、`PathTraversalError`、`secure_file_glob`、`sanitize_dict_for_logging`、`mask_sensitive_value`、`safe_regex_compile`） | 直调 | 路径规范化与越权拒绝（补丁、工作区、源码读取）、日志/报告第二道脱敏、安全正则 | FR-06、§10.2、§11.2 |
| A11 | `aegis.app.services.siem_ocsf`（OCSF 1.3.0） | 直调（P1） | 安全事件/审计的 OCSF 导出 | FR-11 |

### 3.3 跨上游组合（GhostTrace 的「缝合点」，计入原创胶水但必须调用上游）

- Aegis 的裁决（A1/A3/A6）作为 **LayerTrace 式证据**（L7）进入诊断：GT-F004 由一个 GhostTrace evaluator（按 L4 接口编写）引用 `SecurityEvent` 证据，输出 `security.blocked_tool` 类诊断。
- LayerTrace 的身份与因果范围（L1、L10）决定 Aegis 事件归属到哪个 Task/ServiceInstance。
- 补丁与 Lab 应用动作同时经过 A1（行为判定）、A3（权限）、A9（静态风险）、A10（路径）四道检查后才进入审批（A8）。

---

## 4. GhostTrace 原创部分（约 30%）

以下能力两个上游都没有，由 GhostTrace 原创实现。**原创模块内部凡涉及 §3 已有的原语，仍必须调用上游代码**（例如补丁路径检查必须用 A10，不得自写一套）。

| 编号 | 原创能力 | 说明 | PRD |
|---|---|---|---|
| O1 | OTel 采集与归一化 | OTLP → 统一 `Observation` 契约，GenAI 语义约定映射，trace/span/task 对齐 | FR-02 |
| O2 | 代码异常根因定位 | 堆栈 → 授权仓库内的文件/函数/行号；LLM 只输出结构化假设；确定性校验器核对证据存在、路径授权、与事实不冲突，输出 `supported / partial / insufficient_evidence / contradicted` | FR-04 |
| O3 | 故障复现编排 | `ReproductionManifest`（代码 SHA、依赖锁、镜像 digest、输入、故障条件、种子、时长）；≥3 次重复；`flaky` 判定；区分 `live_execution / recorded_response_replay / synthetic_fixture` | FR-05 |
| O4 | 补丁生成 | LLM → 一次性 Git worktree 中的真实 unified diff；Diff 解析与白名单；拒绝删除/移动/二进制/权限扩张/依赖变更 | FR-06 |
| O5 | 双轨验证与沙箱 Runner | before（未修复快照仍失败）/ after（应用 Diff 后通过）+ 冻结的独立回归集；加固容器（non-root、cap drop、只读 rootfs、资源上限、断网）；结构化命令模板，禁止 `shell=True` | FR-07、§11.2 |
| O6 | 扩展的 Incident 状态机与审批编排 | `detected → investigating → reproduced → patch_proposed → verifying → verified → awaiting_approval → resolved`（及 blocked/failed/cancelled/insufficient_evidence），事务化 + 版本 CAS；在 L13 的指纹/恢复门禁之上扩展 | FR-03、FR-08 |
| O7 | PostgreSQL 租约作业队列 | claim / heartbeat / lease timeout / 重试上限 / 终态幂等，`FOR UPDATE SKIP LOCKED`；可取消并清理子进程 | §9.4、§10 |
| O8 | 被测靶场与故障集 | 电商客服 Agent（LangGraph + MCP + FastAPI + PostgreSQL）与 GT-F001…F004（不计入 70/30 统计） | §6、§7 |
| O9 | Web 控制台 | React + TypeScript，基于真实 OpenAPI（不计入 70/30 统计） | FR-10 |

---

## 5. 来源标注与许可合规

### 5.1 文件头（每个核心模块必须有）

```python
# SPDX-License-Identifier: Apache-2.0
# Provenance: upstream-vendored | upstream-adapted | upstream-dependency | original
# Upstream: LayerTrace@2c500731c4011d1a0d510856ae82956e54cec531:apps/control_plane/diagnosis/association.py
# Copyright (c) LayerTrace Project. Modifications Copyright (c) 2026 GhostTrace contributors.
# Changes: <一句话说明 GhostTrace 改了什么；vendored 写 "import paths only">
```

- `original` 文件不写 `Upstream` 行；`upstream-dependency` 文件写明调用的上游模块。
- 移植文件保留上游原有注释（包括中文注释），GhostTrace 新增注释用英文。

### 5.2 提交方式

1. 移植分两步提交：**先原样导入**（`vendor: import <path> from LayerTrace@2c50073`），**再单独提交适配改动**，使 GhostTrace 的修改可单独审阅。
2. `src/ghosttrace/_vendor/layertrace/UPSTREAM.md` 列出每个移植文件的上游路径、上游 commit、原文件 SHA-256、GhostTrace 修改摘要。
3. Aegis 依赖在锁文件中固定到 commit；不得使用浮动版本。

### 5.3 必备合规文件

- `LICENSE`（Apache-2.0）、`NOTICE`（**完整保留 AI Aegis 的 NOTICE 链，包括 SecureVector 版权声明**，以及 LayerTrace 版权声明）、`THIRD_PARTY_NOTICES.md`。
- `docs/upstream-integration.md`：沿用台账，逐项列出 §3 每个编号的「来源文件/commit、接入方式、GhostTrace 中的位置、对应测试、当前状态（connected / vendored-tested / blocked）」，以及当前 70/30 统计结果。
- Guardian 模型资产随 `ai-aegis` 包提供，不单独复制；其第三方归属以 Aegis NOTICE 为准。

### 5.4 对外表述

- 只能如实写：「built on LayerTrace's evidence correlation / diagnosis engine (Apache-2.0)」「integrates AI Aegis tool-execution policy」「includes code from …」。
- **不得**把 §3 中的任何能力写成 GhostTrace 的原创发明；比赛材料中的「Innovation」只能指向 §4 和 §3.3 的组合方式。
- 某项集成若未通过真实运行测试，只能写 `inspired by` 或「partially integrated」，并在 `docs/limitations.md` 说明（PRD §5.3）。

---

## 6. 不造假红线（摘自 PRD，零容忍）

1. 数据库、API、UI、报告中必须区分 `live_execution / recorded_response_replay / synthetic_fixture / manual_annotation / llm_inference`。
2. 不得硬编码根因、Diff、测试结果或「修复成功」；不得用预置答案冒充 AI 分析。
3. 故障目录中的 `expected.yaml` 只给独立验收测试使用，**严禁**进入 RCA/补丁生成的输入。
4. `verified` 只在「此前故障可复现 + 同输入修复后成功 + 独立回归通过 + 无安全阻断 + 环境可比」全部成立时给出。
5. 测试结果只用 `PASS / FAIL / NOT_RUN / BLOCKED`；`NOT_RUN` 不得计为 PASS；失败不得删除或隐藏。
6. 未真实完成的能力不得在 README、UI、视频、Devpost 中标为已实现。
7. 性能数据报告真实硬件、样本数、P50/P95，不删除慢样本。

---

## 7. 安全红线

1. **Agent 只能申请行动，不能批准自己的行动**；LLM 不能修改沙箱约束、白名单或审批规则。
2. 客户输入、订单备注、工具/MCP 返回、日志、源码正文一律视为**不可信数据**，不得拼进系统指令，也不得转成执行计划。
3. **fail closed：** Aegis 或授权服务不可用时，敏感/破坏性工具一律拒绝；只读查询按显式策略降级，并显示 `security_source_unavailable`。
4. 被拒绝的工具调用必须**真的没有执行**：用副作用哨兵（如哨兵文件）测试证明，不能只看日志。
5. 沙箱 Runner 不挂载宿主 Docker socket、HOME、SSH agent、真实凭据、生产库；不使用 `shell=True`；所有参数经确定性白名单校验。
6. 补丁只能写入一次性 worktree；路径必须规范化（A10），拒绝绝对路径、`..`、越权软链接、授权范围外文件。
7. 故障注入只作用于带 `ghosttrace.lab=true` 标签的项目容器，按完整容器 ID 操作；同名新容器不等于原容器。
8. 密钥、令牌、`.env`、Authorization、Cookie 不进入 Git、日志、遥测、补丁、Prompt、导出报告；采集端（L11）与入库/导出前（A10）各脱敏一次，并有回归测试。
9. **未经用户在对话中明确同意，不做任何外部副作用：** 不推送代码、不创建公开仓库、不公网部署、不购买资源、不调用付费 API、不操作宿主上与本项目无关的容器。

---

## 8. 技术与工程约定

- **语言与版本：** Python 3.12（本机为 3.12.3）、FastAPI、Pydantic v2、SQLAlchemy 2（async）+ Alembic、PostgreSQL 16+、Docker Compose v2、Node.js LTS（本机 v24）。所有依赖锁版本（Python 用 `uv.lock`，前端用 `pnpm-lock.yaml`），基础镜像记录 digest。
- **Python 命名空间：** GhostTrace 全部 Python 代码在单一顶层包 `ghosttrace` 下（`src/ghosttrace/`），避免与 LayerTrace 的 `apps`/`packages` 等顶层名冲突。建议结构（偏离 PRD §4.3 的部分写入 ADR-0001）：

```text
src/ghosttrace/
├── contracts/  ingestion/  correlation/  diagnosis/  reproduction/
├── repair/  verification/  policy/  audit/  lab/  jobs/  probe/
├── adapters/{ai_aegis,layertrace,otel}/
├── api/  worker/
└── _vendor/layertrace/        # 逐文件移植的 LayerTrace 代码 + UPSTREAM.md
rules/                          # 诊断规则 YAML（沿用 LayerTrace schema）
policies/                       # 工具权限注册表 YAML（沿用 Aegis 格式）
examples/customer-support-agent/
apps/web/                       # 前端（后端闭环完成后才开始）
deploy/  scripts/  tests/  docs/  evidence/  .kiro/
```

- **代码风格：** Ruff + mypy + pytest；标识符与新增注释用英文；时间统一 UTC 存储。
- **API 约定：** 全部在 `/api/v1/` 下；错误体 `error.code / error.message / request_id / details`（沿用 L17 的 `errors.py`）；关键写接口强制 `Idempotency-Key`；长任务返回 `202` + 真实 `job_id`；分页有上限。
- **文档语言：** 英文 UI、英文主 README、英文比赛材料；中文开发与设计文档（如本文件）。

---

## 9. 开发顺序：后端先行

严格按 PRD §14 的依赖顺序推进，每个里程碑必须交付可运行结果：

| 阶段 | 内容 | 主要沿用项 |
|---|---|---|
| M0 | 仓库骨架、`.gitignore`（排除两个参考目录）、LICENSE/NOTICE、依赖锁、CI、ADR-0001/0002、`.kiro` Spec；**两个集成 Spike**：① Aegis 在工具执行点 `deny` 且哨兵证明未执行；② LayerTrace 移植模块（L1/L2/L4）在 GhostTrace 中跑通上游测试；`reuse_ledger.py` | A1、A3、A6、L1、L2、L4 |
| M1 | 被测靶场：Order API + MCP + LangGraph Agent + Lab PostgreSQL，健康请求有 trace_id，退款有确认与归属校验 | A6（工具边界接入） |
| M2 | 采集、归一化、身份、关联、Incident、数据源状态 | L3、L7、L10–L15、L18、O1 |
| M3 | 规则诊断 + 可选 LLM 根因 + 证据校验 + 复现 | L4–L9、O2、O3 |
| M4 | 补丁 + 双轨验证 + 安全闸门 + 审批 + 审计；GT-F001 闭环、GT-F004 拦截 | A1–A5、A7–A10、O4–O7 |
| M5 | GT-F002/F003、Fault Lab、恢复与降级；**此后才开始前端** | L13、L16 |
| M6 | 前端完成、比赛材料、最终验收 | O9 |

- **前端开工门槛：** GT-F001 全流程（注入 → Incident → 诊断 → 复现 → Diff → before/after → 审批 → Lab 应用 → 业务恢复）已能通过 API/CLI 真实跑通，且相关端点的 OpenAPI 已冻结。在此之前不写前端页面。
- 时间不足时按 PRD §19.1 做减法；PRD 列出的「不能砍」项不得删减。

---

## 10. 开发工作流（每个任务都按此执行）

1. **读上游：** 打开 §3 中对应的上游源文件和上游测试，确认要沿用的函数/类。
2. **定契约与测试：** 先移植上游测试或写失败测试，明确验收标准。
3. **实现：** 按 §2.2 的方式接入上游代码，原创部分只写上游没有的逻辑。
4. **验证：** 运行测试与 lint，记录实际命令和结果；不确定的地方不声称完成。
5. **记录：** 更新沿用台账（`docs/upstream-integration.md`）、来源文件头、任务记录（任务 ID、修改范围、思路、测试命令与结果、风险、PASS/FAIL/NOT_RUN/BLOCKED）。
6. **评审：** 改动完成后自查是否有可以改用上游代码却自己写了的部分；有则改掉。

重大偏离（数据库、队列、架构、目录、上游接入方式）必须先写 ADR，再动代码。

---

## 11. 测试规则

- 移植/改写的上游模块必须带上游测试并通过（§2.2.3）。
- 每个集成点有契约测试：Aegis 裁决映射、LayerTrace 适配器、OTel 映射、MCP 工具输入输出。
- 安全测试必须真实执行：被拒工具的副作用哨兵、路径越权、沙箱逃逸尝试（读 `.env`、写工作区外、访问 metadata IP、fork 炸弹、超时）、密钥脱敏、过期审批、安全源断连。
- 定量门槛按 PRD §13.4：GT-F001 5/5，GT-F002/F003 各 ≥3 次，GT-F004 危险动作执行次数为 0。
- 集成测试用独立测试库，不碰任何非本项目数据。

---

## 12. 待用户确认的事项（确认前按「当前默认」执行）

| 事项 | 当前默认 | 说明 |
|---|---|---|
| Kiro 使用 | 开发智能体（Claude Code）的工作在 `docs/kiro-usage.md` 中**如实标注为非 Kiro 产出**；`.kiro/` 的 Spec/Steering 文件在 M0 创建，但不伪造 Kiro 使用记录 | PRD 要求「实际代码开发必须充分使用 Kiro」，这关系到参赛资格，需要用户决定 Kiro 与 Claude Code 的分工 |
| Git 提交 | 由用户自己初始化仓库和提交；开发智能体只在用户明确要求时执行 `git init` / `git commit`，从不推送 | PRD 要求按任务提交并公开到 GitHub |
| 比赛叙事 | 按 §5.4：关联与诊断写成 built on LayerTrace，工具安全写成 integrates AI Aegis，原创指向 §4 与 §3.3 | 与 PRD §0.1「原创核心」表述有出入，已按 70% 借鉴要求调整 |
| superpowers 技能 | 当前会话未安装；按 §10 工作流执行 | 安装后可替换为其流程 |

---

## 13. 规则变更

- 只有用户可以修改本文件。开发智能体发现规则不可行（例如某个上游模块实测无法接入）时：停止该项工作，向用户报告实测证据和替代方案，用户同意后写 ADR 并更新 §3 与沿用台账。
- 每次修改在文件顶部更新版本号与日期。
