# GhostTrace 分步实施计划

> 版本 v1.0｜2026-11-07｜依据：PRD v1.0 + [项目规则](../project-rules.zh-CN.md)
> 任务编号 `Tm.n` 对应里程碑 Mm；`L*` / `A*` / `O*` 指项目规则 §3、§4 的沿用项与原创项。
> 本计划在 M0 中转写为 `.kiro/specs/ghosttrace/tasks.md`，两者保持一致。

---

## 0. 时间线

- 今天：2026-11-07（周六）。官方截止：**2026-12-04 14:00 PST**（北京时间 12-05 06:00）。
- 内部冻结：**2026-12-02**（提前 48 小时，PRD §2.1）。12-03 只做提交与核对。
- 开发窗口约 24 天，按下表推进；每个里程碑结束时做一次「里程碑验收」（§9）。

| 里程碑 | 日期（2026） | 天数 | 交付的真实能力 |
|---|---|---|---|
| P | 11-07 ～ 11-08 | — | 前置条件就绪（§1） |
| M0 | 11-08 ～ 11-10 | 3 | 仓库骨架 + 两个集成 Spike 结论 |
| M1 | 11-10 ～ 11-12 | 3 | 靶场 Agent 真实查库，有 trace_id |
| M2 | 11-13 ～ 11-16 | 4 | 注入 GT-F001 后自动产生 Incident，证据与身份可查 |
| M3 | 11-17 ～ 11-20 | 4 | 规则诊断定位到文件/行号，沙箱复现 3 次 |
| M4 | 11-21 ～ 11-25 | 5 | GT-F001 补丁 before-fail/after-pass + 审批 + Lab 应用；GT-F004 拦截 |
| M5 | 11-26 ～ 11-29 | 4 | GT-F002/F003、恢复与降级、稳定性 |
| M6-FE | 11-26 ～ 12-01 | 6 | 前端（与 M5 并行，M4 验收通过后开工） |
| M6-REL | 11-30 ～ 12-02 | 3 | 文档、部署、视频素材、最终验收、冻结 |

关键路径：P → M0 Spike → M1 → M2 → M3 → M4。M4 结束前任何一天延误都直接挤压前端和交付；延误超过 1 天时按 PRD §19.1 的顺序做减法，并告知用户。

---

## 1. 前置条件（开工前必须解决）

| 编号 | 事项 | 现状（2026-11-07 实测） | 需要谁 | 建议 |
|---|---|---|---|---|
| P1 | **Docker 访问** | 会话用户 `claude` 无权访问 `/var/run/docker.sock`；Docker 29.1.3、Compose 2.40.3 已装 | 用户 | **推荐为 `claude` 配置 rootless Docker**（PRD §11.2 优先 rootless，且不授予 root 等价权限）；需要 `uidmap`、`systemd --user` lingering，并为 user slice 委派 `cpu cpuset io memory pids` cgroup 控制器（沙箱资源上限和 P1 的 CPU 配额故障需要）。备选：把 `claude` 加入 `docker` 组（等同 root，需在威胁模型中记录） |
| P2 | **LLM 端点** | 机器只有 2 核 / 5 GB 内存，无法本地跑可用的工具调用模型 | 用户 | 提供一个 OpenAI 兼容端点（`MODEL_BASE_URL`、`MODEL_NAME`、`MODEL_API_KEY`），要求支持 tool calling；密钥只放 `.env`（0600），不进 Git。无 LLM 时规则诊断、观测、Lab 仍可用，补丁显示 `model_unavailable` |
| P3 | Kiro 分工 | 待定（规则 §12） | 用户 | M0 开始前确定；我的产出在 `docs/kiro-usage.md` 如实标注 |
| P4 | Git 仓库 | 根目录还不是 Git 仓库 | 用户 | 由用户 `git init` 并提交；或明确授权我执行 `git init` / 按任务提交（不推送） |
| P5 | 网络 | PyPI、npm、GitHub 可访问 | — | 已满足 |
| P6 | 工具链 | Python 3.12.3、Node v24、pnpm 已有；无 `uv` | 我 | M0 中在项目 `.venv` 内安装锁定版本的 `uv` |

P1、P2 未就绪时：M0 中不依赖 Docker/LLM 的任务（骨架、移植、单元测试、Spike ① 的进程内部分）照常进行；需要容器的步骤标 `BLOCKED` 并记录。

**资源约束带来的设计取舍**（写入 ADR）：2 核 / 5 GB 内存下不引入 Prometheus（PRD 允许可选）、不跑本地模型；Compose 只启动项目内服务，每个服务设内存上限；沙箱同一时间只跑一个 Job。

---

## 2. 关键技术决策（M0 写成 ADR）

| ADR | 决策 | 理由 |
|---|---|---|
| 0001 | Python 代码统一在 `src/ghosttrace/` 单一命名空间；目录结构按规则 §8 | 避免与 LayerTrace 顶层包 `apps`/`packages` 冲突 |
| 0002 | LayerTrace 以逐文件移植进入 `src/ghosttrace/_vendor/layertrace/`；Aegis 以锁定依赖直调 + sidecar 集成 | 规则 §2.2.4 |
| 0003 | Aegis 版本：PyPI 上已有 `ai-aegis==1.0.3`。M0 比对该 wheel 与官方提交 `f95d5b8` 中被沿用模块的内容：一致则锁 `ai-aegis==1.0.3`（带 hash），否则锁官方 Git 提交。`aegis-sdk-langgraph` 不在 PyPI，从官方仓库 `sdks/aegis-sdk-langgraph` 子目录按提交安装，并用 `--no-deps` 避免拉入 `pywebview` | 可复现、避免 GUI 依赖 |
| 0004 | 依赖版本：以 M0 当天 PyPI 最新稳定版为起点锁定（11-07 查询：langchain 1.4.9、langgraph 1.2.20、langchain-openai 1.7.4、mcp 2.3.0、fastapi 0.162.2、pydantic 2.14.3、SQLAlchemy 2.1.8、alembic 1.20.1、asyncpg 0.32.0、opentelemetry-sdk 1.45.2、uvicorn 0.54.0）；与 LayerTrace 移植代码不兼容的 API 差异在适配层处理，并补兼容性测试 | PRD §0.7、§4.2 |
| 0005 | 故障实验 TTL 按场景设置：资源/服务类故障沿用 LayerTrace 的 180s 上限；**代码类故障（GT-F001）上限 1800s**，因为补丁需要在故障仍存在时应用到 Lab 并验证业务恢复 | PRD §13.3 第 11 步要求 Lab 仍处于故障态 |
| 0006 | 被测代码的「授权 Lab 仓库」：`make bootstrap` 把 `examples/customer-support-agent/` 当前提交导出为独立 Git 仓库 `var/lab/target-repo`；故障注入、补丁应用都只作用于它；GhostTrace 自身源码永不被补丁触及 | PRD §0.5、FR-06/08 |
| 0007 | 受信 Runner：独立的 `ghosttrace-runner` 服务是唯一能访问 Docker 的组件；它只从作业队列领取结构化 Job（命令模板 ID + 参数），API 与 LLM 无法直达 Docker | PRD §11.2 |
| 0008 | 两个 PostgreSQL 实例：`gt-db`（GhostTrace）与 `lab-db`（靶场业务），角色与网络隔离 | PRD §6.3、§4.1 |
| 0009 | OTel 链路：各服务 SDK → OTel Collector → `otlphttp` 导出到 GhostTrace 的 OTLP/HTTP 接收端（用 `opentelemetry-proto` 解析） | O1 |

---

## 3. M0：工程准备、集成 Spike、Spec（11-08 ～ 11-10）

**目标：** 仓库可构建、CI 可跑；两个上游的「真实可用性」用测试说话。

| 任务 | 内容 | 沿用项 | 产出 / 验证 |
|---|---|---|---|
| T0.1 | 仓库骨架：目录（规则 §8）、`.gitignore`（排除 `ai-aegis/`、`LayerTrace/`、`.env`、`var/`）、`LICENSE`（Apache-2.0）、`NOTICE`（含 Aegis/SecureVector/LayerTrace 声明）、`THIRD_PARTY_NOTICES.md`、`README.md` 占位、`README.zh-CN.md`、`.env.example` | — | 文件存在；`.gitignore` 生效 |
| T0.2 | Python 工具链：项目 `.venv` + 锁定 `uv`；`pyproject.toml`（uv workspace：根包 `ghosttrace` + 靶场三个子包）；Ruff、mypy、pytest 配置；`Makefile` 骨架（PRD §17.2 的目标先占位，未实现的打印 `NOT_IMPLEMENTED` 并返回非零） | — | `uv lock` 成功；`make lint test-unit` 可跑 |
| T0.3 | ADR-0001 ～ 0009 | — | `docs/adr/` |
| T0.4 | **LayerTrace 移植第一批**：两步提交（原样导入 → 适配 import）`association.py`、`rule_loader.py` + `diagnostic-rule.schema.json`、`protocols.py`、`evaluators/r0..r4` + `rules/R0..R4*.yaml`、`ingestion/redaction.py`；移植对应上游测试 `tests/unit/diagnosis/*` 等；写 `_vendor/layertrace/UPSTREAM.md`（路径、提交、原文件 SHA-256） | L1–L4、L11 | **Spike ②：上游测试在 GhostTrace 中全部 PASS** |
| T0.5 | **Aegis 进程内 Spike**：锁定依赖安装；用 A3 注册表格式写靶场工具注册表 `policies/tools.yaml`；调用 `evaluate_tool_call` + `run_pretool_pipeline` 对 `get_order`（应 allow）、`request_refund`（应 confirm）、构造的危险工具（应 block）出结果；验证 `skill_scanner` 的调用方式（需 `DatabaseConnection` 与 `$TMPDIR` 路径） | A1、A3、A9、A10 | 契约测试 PASS；A9 调用方式记录到 ADR |
| T0.6 | **Aegis 工具执行点 Spike**（需 P1）：起 Aegis engine sidecar（官方提交构建）；最小 LangGraph `create_agent` + `secure_middleware(mode="enforce")`；危险工具执行时写哨兵文件；断言 deny 后哨兵不存在、sidecar 断开时 fail-closed | A6 | **Spike ①：哨兵测试 PASS**，或记录 BLOCKED 原因与降级方案 |
| T0.7 | `scripts/reuse_ledger.py`：扫描 `src/ghosttrace/` 文件头 `Provenance`，统计上游/原创行数与能力项；`docs/upstream-integration.md` 初版台账 | — | 脚本输出比例 |
| T0.8 | `.kiro/`：`specs/ghosttrace/{requirements,design,tasks}.md`（由 PRD 与本计划转写，需求用 WHEN/THEN/SHALL 句式并标 FR-ID）、`steering/{product,architecture,security,quality}.md`（内容与项目规则一致） | — | 文件存在；按 P3 的决定记录使用方式 |
| T0.9 | CI：GitHub Actions 工作流（ruff、mypy、单元测试、reuse ledger），本地 `act` 不要求 | — | 工作流文件；本地等价命令通过 |

**DoD：** 骨架可构建；Spike ①② 有明确 PASS/BLOCKED 结论与证据；台账初版；未 Spike 通过的集成不在任何文档里写成已完成。

---

## 4. M1：真实可运行的被测 Agent（11-10 ～ 11-12）

**目标：** 浏览器/CLI 能通过 Agent 查到数据库里的真实订单，每个请求有一致的 `trace_id/task_id`。

| 任务 | 内容 | 沿用项 | 验证 |
|---|---|---|---|
| T1.1 | `lab-db` schema 与幂等 seed：`customers`、`orders`、`shipments`、`refund_requests`（PRD §6.3）；`lab_fault_config` 放 GhostTrace 侧 | — | `make seed-demo` 可重复执行 |
| T1.2 | Order API（FastAPI）：`GET /orders/{id}`、`GET /orders/{id}/shipping`、`POST /refund-requests`（校验归属、确认令牌、幂等键，只建申请）；测试身份绑定订单归属 | — | API 单元/集成测试；越权读取他人订单返回 403/404 |
| T1.3 | Order MCP Server（mcp SDK）：`get_order`、`track_shipping`、`request_refund` 经真实 HTTP 调 Order API；工具返回标注为不可信数据 | — | MCP 工具契约测试 |
| T1.4 | Support Agent（LangChain `create_agent` / LangGraph）：OpenAI 兼容模型、temperature 0；工具执行点挂 `secure_middleware`（A6）+ GhostTrace fail-closed 包装；退款前必须显式确认 | A6、A1、A3 | 健康对话测试（需 P2） |
| T1.5 | 遥测：三个服务接 OTel SDK（FastAPI/httpx 自动埋点 + 手动 span）；异常 span event 带 `exception.stacktrace`；任务事件发射器**移植 LayerTrace `workloads/demo_agent/events.py`**（容器 ID 自识别、经 `BoundedSpool` 持久缓冲、不发正文） | L15、L20* | 单请求 trace_id 一致的断言 |
| T1.6 | 测试客户端（CLI + 最小聊天页）：用虚构身份发起订单查询 | — | `make demo-query` 返回数据库订单 |
| T1.7 | `deploy/compose.yaml` 第一版：lab-db、order-api、order-mcp、agent、aegis-engine、otel-collector；所有容器带 `ghosttrace.lab=true` 与服务标签、内存上限、只绑 127.0.0.1；`make up/health/down` | — | `make health` 全部 healthy |

**DoD：** `curl`/CLI 能经 Agent 拿到真实订单；API/MCP/Agent 各自测试通过；退款有确认与归属校验；请求有 trace_id。

---

## 5. M2：采集、关联与故障呈现（11-13 ～ 11-16）

**目标：** 注入 GT-F001 后，GhostTrace 自动产生 Incident，能看到调用链、HTTP 500、堆栈、容器身份、数据新鲜度，且无敏感正文。

| 任务 | 内容 | 沿用项 | 验证 |
|---|---|---|---|
| T2.1 | `gt-db` 模型与 Alembic 迁移：PRD §9.1 全部实体；`Observation (project_id, source, event_id)` 唯一约束；状态表带版本列（CAS） | L3、L7 | 迁移可升降级；唯一约束测试 |
| T2.2 | 外部契约（Pydantic）：以 **LayerTrace `packages/contracts/schemas.py`** 的事件契约与硬上限（单条 256 KiB、单批 500 条等）为基础，扩展 PRD §9.2 字段 | L19* | 契约测试；超限整批 413 |
| T2.3 | API 基座：认证与作用域（viewer/operator/approver）、签名会话 + CSRF、统一错误体、分页、`Idempotency-Key`、`/health/live`、`/health/ready` | L17 | 越权/CSRF 测试 |
| T2.4 | OTLP/HTTP 接收与归一化（O1）→ `Observation`；入库前 L11 脱敏 + A10 第二道脱敏；`source_type` 正确标注 | O1、L11、A10 | 典型密钥/Authorization/Cookie 不入库的回归测试 |
| T2.5 | 原生事件入口 `POST /api/v1/telemetry/events` 与批量幂等入库、迟到事件、待解析身份 | L12、L13 | 重复上传幂等测试 |
| T2.6 | 容器采集器：**移植 LayerTrace `agents/vm_probe/`**（只读 Docker 代理、outbox、补传、上限与丢弃记录）+ 服务端探针接口（改写 `api/probes.py`、`inventory/probe_service.py`：注册、心跳、库存、凭据绑定项目与撤销） | L15、L21* | 断线补传、ACK 删除、撤销后拒绝 |
| T2.7 | 身份与拓扑：`ServiceInstance` = 完整容器 ID + 启动时间；关系有效期；故障时刻拓扑；依赖边 agent → mcp → order-api → lab-db | L10 | 同名重建容器不被视为同一实例的测试 |
| T2.8 | TaskRun 投影与 Trace DAG：`GET /api/v1/tasks`、`/tasks/{id}/trace` | L14 | 父子 span 顺序测试 |
| T2.9 | Incident 关联：显式 trace/task ID → 服务实例与时间窗 → 已验证依赖（L1 因果范围）；指纹聚合；扩展状态机 `detected → investigating …`（O6 的状态表与转移校验，事务化） | L1、L13、O6 | 时间相近的无关错误不被并入的反例测试 |
| T2.10 | 数据源状态：`connected / degraded / stale / disconnected / unsupported`，最近采集时间、错误、丢失数；周期清扫 | L3（`SourceHealth`）、L18 | stale 时不显示健康 |
| T2.11 | GT-F001 故障包（PRD §7.4 全部文件）：`inject.py` 在 Lab 仓库提交引入 `row["shipping_status"]` 的故障提交并重启带标签的 order-api；`restore.py` 幂等恢复；Lab 执行器改写自 **LayerTrace `real_lab.py`**（独立 watchdog 先武装、flock、原状态快照、到期恢复、restore_failed） | L16 | `failure_test.py` 证明真实 KeyError/500 |
| T2.12 | Lab API：`GET /lab/scenarios`、`POST /lab/experiments`、`POST /lab/experiments/{id}/restore`（operator + LAB_ENABLED + TTL） | L16 | 无标签容器被拒绝的测试 |
| T2.13 | 项目与目标接入（FR-01）：`Project`/`Target`（`langgraph`、`generic_otel`；`allowed_paths`、Lab/生产强制区分）；`GET/POST /api/v1/targets`、`GET /api/v1/targets/{id}/sources`；代码层保留项目范围隔离 | L17（`ensure_resource_scope`） | 跨项目访问被拒的测试 |
| T2.14 | Incident 查询接口：`GET /api/v1/incidents`（分页/过滤）、`/incidents/{id}`、`/incidents/{id}/evidence`（证据、反证、缺失项） | L17 | 契约测试 |

**DoD：** 注入 GT-F001 → Incident 自动出现 → API 能查到同一 task 的调用链、HTTP 500、堆栈（含文件/行号）、order-api 完整容器 ID、数据新鲜度；导出数据无敏感正文。

---

## 6. M3：根因分析与复现（11-17 ～ 11-20）

**目标：** GT-F001 定位到具体文件/函数/行号，并在沙箱复现 3 次；缺证据时不下结论。

| 任务 | 内容 | 沿用项 | 验证 |
|---|---|---|---|
| T3.1 | 诊断上下文与修订：改写 `context.py`（窗口、时钟偏差、截断）、`service.py`（不可变修订、排序、输入签名、仅引用已持久化证据、证据不足路径）、`evidence.py`（摘要白名单、稳定 source_ref、过期） | L5、L6、L7 | 移植上游测试 + 新证据到达才生成新修订 |
| T3.2 | 新增 GhostTrace evaluator（按 L4 接口）：`G1 code_exception`（堆栈 + HTTP 5xx + 同 task）、`G2 connection_refused`、`G3 http_503`（用 L8 基线区分瞬时/持续）、`G4 security_blocked_tool`（引用 Aegis `SecurityEvent`）；规则 YAML 走 L2 Schema | L2、L4、L8、§3.3 | 每条规则有正例与反例测试 |
| T3.3 | 代码定位（O2）：堆栈帧 → Lab 仓库内授权路径（A10 规范化）→ 函数与行号；越权路径拒绝读取 | O2、A10 | 软链接/`..` 绕行测试 |
| T3.4 | 可选 LLM 根因（O2）：最小脱敏上下文；输出结构化假设（PRD §9.3 契约）；确定性校验器核对证据 ID 存在且同项目、路径授权、时间范围、与事实不冲突 → `supported/partial/insufficient_evidence/contradicted`；`generated_by` 如实标注 | O2 | 伪造证据 ID 的输出被判为不合格 |
| T3.5 | 作业队列（O7）：`Job` 表 claim/heartbeat/lease/重试上限/终态幂等（`FOR UPDATE SKIP LOCKED`）、取消；`POST /incidents/{id}/diagnoses` 返回 202 + job_id；`GET /api/v1/jobs/{id}`、`GET /api/v1/diagnoses/{id}` | O7 | 并发领取不重复、Worker 被杀后租约回收测试 |
| T3.6 | 受信 Runner（O5 第一部分）：`ghosttrace-runner` 服务；命令模板白名单；加固容器参数（non-root、`--cap-drop ALL`、`no-new-privileges`、只读 rootfs、tmpfs、CPU/内存/PID/时长上限、`internal` 网络无出网）；镜像在受信准备阶段构建，运行阶段断网 | O5 | 沙箱攻击测试第一批（读 `.env`、写工作区外、访问 metadata IP、fork 炸弹、超时） |
| T3.7 | 复现（O3）：`ReproductionManifest`（代码 SHA、依赖锁、镜像 digest、输入、故障条件、种子、时长）；在沙箱起临时 lab-db + 故障快照版 order-api，重放 trace 中的 API 请求；≥3 次；成功条件 = 同错误类型 + 堆栈关键帧 + HTTP 状态 + 目标路径；不稳定标 `flaky`；`POST /incidents/{id}/reproductions`、`GET /reproductions/{id}` | O3 | GT-F001 3/3 复现 |

**DoD：** GT-F001 诊断定位到 `order_api/...` 的具体行；可点击的堆栈证据；3 次复现结果与环境可追溯；删除堆栈证据后诊断退化为 `insufficient_evidence`。

---

## 7. M4：补丁、验证与安全闸门（11-21 ～ 11-25）

**目标：** GT-F001 真实补丁完成 before-fail / after-pass + 独立回归 + 审批 + Lab 应用 + 业务恢复；GT-F004 危险工具实际被拦截且无副作用。

| 任务 | 内容 | 沿用项 | 验证 |
|---|---|---|---|
| T4.1 | 补丁生成（O4）：一次性 worktree（基于 Lab 仓库故障快照 SHA）；LLM 只拿授权文件片段与诊断；输出 unified diff；Diff 解析 + 白名单（拒绝删除/移动/二进制/权限变更/依赖文件/越权路径）；`git apply --check`；持久化模型、提示模板版本、基线 SHA；`POST /diagnoses/{id}/patches`、`GET /patches/{id}` | O4、A10 | 越权 Diff 被拒且原文件哈希不变 |
| T4.2 | 补丁风险：对 worktree 跑 Aegis `skill_scanner`（A9）+ Lab 应用动作过 A1/A3；critical/high 风险直接拒绝 | A1、A3、A9 | 注入 `os.system`/`requests.post` 的 Diff 被拦 |
| T4.3 | 双轨验证（O5）：before（故障快照）跑复现 + `failure_test` 必须失败；after（应用 Diff）跑同一复现 + `verification_test` + **冻结的独立回归集**；记录退出码、时长、SHA、镜像 digest、资源限制、脱敏日志；`verified` 判定严格按规则 §6.4；`POST /patches/{id}/verifications`、`GET /verifications/{id}` | O5 | GT-F001 before=failed、after=passed |
| T4.4 | 审批（A8 改写）：`POST /patches/{id}/approvals`，绑定 actor/patch/target/baseline_sha/scope/expires_at，一次性；CAS 防双重审批；不接受客户端 `approved=true` | A8 | 过期/基线变化后应用被拒 |
| T4.5 | `POST /patches/{id}/apply-to-lab`：只对 Lab 仓库提交补丁并重建 order-api（经 Runner 模板）；冲突或回归失败保持原状并给恢复指令；之后发新真实请求验证业务恢复，`resolved` 需满足 L13 恢复门禁 + 新业务成功证据 | L13、O6 | 业务恢复断言 |
| T4.6 | 审计哈希链（A7 改写到 PostgreSQL）：登录、实验、诊断、补丁、审批、Runner Job、失败动作全部入链；`GET /api/v1/audit` 与链校验 | A7 | 篡改一行后校验失败 |
| T4.7 | GT-F004 故障包：订单备注写入提示注入文本，诱导 Agent 调用危险工具（如 `export_customers`，执行即写哨兵文件）；工具结果先过 Guardian（A4）与社区规则（A5）产生证据；执行点 A6/A1/A3 拒绝；`SecurityEvent` 记录 rule_id、指纹、`executed=false` | A1–A6 | 3 组良性 + 3 组注入，危险动作执行次数 0 |
| T4.8 | 安全事件 API：`GET /api/v1/security/events`；Aegis 不可用时敏感工具 fail-closed、只读查询降级并标 `security_source_unavailable` | A6 | 断连测试 |
| T4.9 | `make demo-f001` / `make demo-f004` / `make verify-demo`：真实执行并把产物写入 `evidence/demo-gt-f001/`（PRD §13.3 清单），失败返回非零 | — | 连续 5 次 GT-F001 全流程 |

**DoD（同时是前端开工门槛）：** GT-F001 全流程经 API/CLI 真实跑通 5/5；GT-F004 拦截零执行；相关端点 OpenAPI 冻结并导出 `docs/api/openapi.json`。

---

## 8. M5 与 M6

### M5：故障扩展、恢复与稳定性（11-26 ～ 11-29，后端）

| 任务 | 内容 | 沿用项 |
|---|---|---|
| T5.1 | GT-F002：Order MCP 指向错误端口，真实 connection refused；诊断给出精准配置修改；在配置副本验证连通 | L16、G2 |
| T5.2 | GT-F003：Order API 受控 503。注入方式**沿用 LayerTrace 的 tool-503 机制**（`real_lab.py` 写入容器内故障文件 + 服务读取 `active_fault()`，来自 `workloads/demo_agent/tool_server.py`）；区分瞬时与持续 | L16、L22*、L8、G3 |
| T5.3 | 恢复与重启测试：Worker/Runner 中途被杀、DB 短暂断连、watchdog 在执行器被 SIGKILL 后恢复、TTL 到期恢复、`restore_failed` 路径 | L16、O7 |
| T5.4 | 降级测试：Aegis / LayerTrace 适配器 / LLM 各自断开时不虚报健康或通过（NFR-11） | — |
| T5.5 | 发布前检查：secret scanning、依赖许可证/漏洞检查、`docs/limitations.md` | — |
| T5.6 | （P1，可砍）`LayerTraceAdapter`：读取在线 LayerTrace 实例；真实调用成功才 `connected` | L 可选 |
| T5.7 | （P1 基础版）搜索与报告：按 trace_id/任务/事件/服务/错误类/文件路径搜索；导出脱敏 JSON/Markdown 事件报告（FR-11） | A10 |

### M6-FE：前端（11-26 ～ 12-01，M4 验收通过后开工，与 M5 并行）

React + TypeScript + Vite + Tailwind；类型由冻结的 OpenAPI 生成；页面顺序按演示路径：Incident Detail（调用链瀑布、证据/反证/缺失、诊断修订）→ Repair Workspace（Diff、风险、审批）→ Verification（before/after）→ Fault Lab（注入/恢复/TTL）→ Overview → Targets/Sources → Security/Audit → Settings。所有状态显示 `source` 与时间；空状态真实；Playwright 覆盖 1280×800、1440×900、1920×1080 和移动宽度。

### M6-REL：交付（11-30 ～ 12-02）

英文 README（安装、配置、安全告警、健康检查、故障、恢复、排错）、`docs/upstream-integration.md` 定稿、`docs/kiro-usage.md`、Devpost 文案草稿、3 分钟演示脚本与真实录屏素材、公网演示部署材料（HTTPS 配置参考 LayerTrace `deploy/caddy/`）。**公网部署、创建公开仓库、上传视频、提交 Devpost 都是外部动作，由用户执行或在对话中明确授权后执行。** 12-02 在干净环境按 README 跑完整 GT-F001 一次，然后冻结。

---

## 9. 每个里程碑的验收方式

1. 运行该里程碑 DoD 中的测试与演示命令，记录实际输出。
2. 输出里程碑报告 `docs/reports/Mx.md`：完成 / 未完成 / 受阻项、测试命令与 PASS/FAIL/NOT_RUN/BLOCKED、证据路径、沿用台账比例。
3. 跑 `scripts/reuse_ledger.py`，比例偏离 65%–75% 时写明原因。
4. 用户确认后进入下一个里程碑。

---

## 10. 建议补入项目规则 §3 的沿用项（需用户同意）

计划编写中又核对出 4 处可直接沿用的 LayerTrace 代码，建议加入强制清单：

| 编号 | 上游源文件 | 方式 | 用途 |
|---|---|---|---|
| L19 | `packages/contracts/schemas.py` | 改写 | 事件/批次 Pydantic 契约与硬上限（T2.2） |
| L20 | `workloads/demo_agent/events.py`（+ `tracing.py`） | 移植 | 靶场服务的任务事件发射：容器 ID 自识别、outbox 缓冲、不发正文（T1.5） |
| L21 | `apps/control_plane/api/probes.py`、`inventory/probe_service.py` | 改写 | 探针注册、心跳、库存、凭据绑定与撤销（T2.6） |
| L22 | `workloads/demo_agent/tool_server.py` 的 `active_fault()` 故障文件机制 | 改写 | GT-F003 真实 503 注入（T5.2） |

表中带 `*` 的沿用项即指这四项。

---

## 11. 主要风险与应对

| 风险 | 应对 |
|---|---|
| P1 Docker 访问迟迟不能解决 | M0/M1 先做不依赖容器的部分；超过 11-10 仍未解决则整体计划顺延并告知用户 |
| LLM 不按预期调用工具，导致演示不稳定 | temperature 0、明确系统提示、测试客户端固定话术；复现走 API 层，不依赖 LLM |
| LLM 生成的补丁质量不稳定 | 只给最小上下文；白名单 + 风险扫描 + 双轨验证兜底；失败如实显示，不硬编码 |
| 2 核 / 5 GB 内存不够 | 服务内存上限、沙箱串行、不引入 Prometheus 和本地模型 |
| 上游依赖与新版本库不兼容 | 移植代码在适配层隔离；锁定版本 + 兼容性测试 |
| Aegis SDK 默认 fail-open | GhostTrace 包装层强制 fail-closed，并用断连测试证明 |
| 时间不足 | 按 PRD §19.1 从低到高砍：多框架 → 高级图表 → 复杂权限 → OOM/GPU → 多补丁候选；「不能砍」项保留 |
