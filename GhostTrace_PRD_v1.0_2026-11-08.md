# GhostTrace — AI Agent Failure Diagnosis & Self-Healing Lab

> **产品需求文档（PRD） v1.0｜执行基线｜2026-11-08**  
> **中文名：** AI Agent 故障自愈实验室  
> **GitHub 仓库建议：** `ghosttrace`（是否被占用，以实际创建时检查为准）  
> **目标赛项：** Kiroween 2026 · Frankenstein Track  
> **产品性质：** 新开发的开源应用；基于 LayerTrace 与 AI Aegis 的真实能力进行有归属声明的集成，核心自愈能力由 GhostTrace 原创实现  
> **交付对象：** 可独立进行架构设计、编码、测试、文档、部署与比赛材料准备的开发智能体  
> **状态：** 待实现的产品需求，不是已有系统能力说明。凡未完成的事项一律不得在 README、UI 或参赛视频中标为已实现。

---

## 0. 给接手开发智能体的最高优先级指令

你是 GhostTrace 的技术负责人和主要实现者。你必须以本 PRD 为**目标与验收基线**，将设计落地为可部署、可操作、可测试的新项目，而不只是生成规划文档、漂亮前端或模拟视频。

1. **立即开始工程化执行，不反复索要本 PRD 已明确的信息。** 从检查开发环境、创建新仓库结构、核对第三方集成接口、设计契约、创建 Kiro Spec、实现第一个垂直闭环开始。
2. **所有实际代码开发过程必须充分使用 Kiro（IDE、CLI、Web 或 Crew），保留真实使用证据。** 其他工具可以辅助，但不能把其他工具的成果冒充 Kiro 使用记录。将 `.kiro/` 纳入版本控制。
3. **严格区分事实来源：** 真实运行、真实回放、确定性模拟、人工输入、LLM 推断，必须在数据库、API、UI、报告中分别标记。不能用预置答案冒充 AI 根因分析，也不能把假测试写成通过。
4. **坚持垂直切片优先：** 第一次里程碑应有一个真实客户查询引发的真实 Python 异常，GhostTrace 采到证据，完成根因定位，生成真实 Diff，沙箱复测通过，并显示审计记录；然后扩展能力。
5. **优先安全和可恢复：** 所有代码生成、命令执行与修复验证先在隔离的、明确授权的实验环境运行；默认不修改宿主机源代码和生产环境。任何越界、危险、失去身份信息或安全组件失效的情形必须停止执行，不得静默放行。
6. **禁止未经授权的外部副作用：** 不得自动发布公网服务、购买云资源、使用真实客户数据、提交个人密钥、修改非当前项目的仓库、推送第三方代码、操纵宿主 Docker 中无关容器。若需账号、GitHub 公网发布、付费 API 或生产部署，只准备可执行交付物和明确的人工操作清单。
7. **接口和版本必须实测：** 下列技术版本和架构为建议；遇到 SDK API 变化，选择兼容且可复现的已发布版本，提交锁文件与兼容性测试，不得伪造第三方方法。
8. **每个阶段交付可运行结果。** 记录实际命令、通过/失败用例、已实现/待实现/受阻项、证据路径、Git 提交。后续功能失败不得掩盖上一阶段结论。
9. **有实现自由但无需求造假自由：** 可以调整数据库、消息队列、UI 库及内部结构，但不得降低本 PRD 的核心验收标准；重大偏离须写 ADR（Architecture Decision Record）说明取舍。
10. **默认交付英文用户界面、英文主 README、英文比赛文案，另提供中文开发与设计说明。**

### 0.1 决策冻结表

| 决策 | 冻结结果 | 理由 |
|---|---|---|
| 产品名称 | **GhostTrace** | 独立品牌；不是 Frankenstein 赛道的同名复刻 |
| 仓库名 | `ghosttrace` | 简短、中性、可扩展 |
| 一句话定位 | **Evidence-driven failure diagnosis, reproduction, and verified repair for AI Agents.** | 强调证据、复现、验证 |
| 首个目标系统 | **AI Customer Support Agent（电商客服 Agent 靶场）** | 自研、可控、可复现、真实运行 |
| 首个目标软件技术 | **LangGraph/LangChain + FastAPI + MCP + PostgreSQL + Docker** | 工具链开放、可维护、可追踪 |
| GhostTrace 产品范围 | 框架无关的 Agent 故障诊断与安全修复引擎 | 不是专为 OpenClaw 开发的插件 |
| OpenClaw | **不是必需依赖；P2 可选适配** | 避免对单一产品过度绑定 |
| 上游基础 | LayerTrace 与 AI Aegis | 前者跨层证据，后者工具安全治理 |
| 原创核心 | Incident Correlation / Root Cause / Failure Reproduction / Repair / Verification / Approval Orchestration | 形成新的闭环价值 |
| 首个核心修复案例 | Python 订单 API 真实 `KeyError`/HTTP 500 | 可以真实定位、修改与回归验证 |
| 面向评委的运行方式 | 公网受控演示 + 可本地复现 Docker Compose | 满足可测试性及安全性 |
| 目标语言 | 英文 UI/README/提交材料，中文补充文档 | 国际评审理解成本低 |

---

## 1. 项目背景与问题定义

### 1.1 背景

AI Agent 应用普遍采用 LLM、工具执行、MCP、HTTP API、持久化数据库与容器化部署。一个最终任务失败可能发生在模型决策、工具参数、MCP 传输、业务 API、数据库、Docker 网络或运行时权限任意一层。开发者通常需要跳转多套日志、分散追踪、代码仓库和终端来分析；即使 LLM 能猜测原因，也没有直接证据证明补丁有效。

现有监控与安全工具各有边界：

- **LayerTrace：** 公开仓库面向 VM 内 AI 工作负载，提供跨层资源关联、任务追踪、证据驱动诊断、可控故障实验、数据源新鲜度与恢复跟踪。其原始环境包含 ZSvirt、VM 探针、Docker、Prometheus、PostgreSQL，**并不是可直接接到任意 LangGraph 的通用插件**。
- **AI Aegis：** 提供 Agent 工具调用审计、权限策略、风险分析、提示注入检测、审计记录等能力，公开资料包含 LangGraph SDK / LLM Proxy 的接入途径。**必须逐版验证实际 SDK、工具执行前拦截与裁决返回语义**；纯粹分析 LLM 请求并不等于在工具执行点实施阻断。
- **GhostTrace：** 要在具备权限边界的前提下连接跨层证据、真实代码、可重放环境与测试框架，形成“发现 → 归因 → 复现 → 补丁 → 验证 → 人工批准 → 结果审计”的新产品闭环。

### 1.2 核心问题

1. 失败事件分散，难以知道一个用户任务涉及哪些 Agent、LLM、MCP、HTTP 服务和容器。
2. Agent 经常只给出“可能原因”，缺乏直接证据、反证以及缺失证据提示。
3. 错误不能稳定重放，修复结果只能凭一次成功运行推测。
4. 修复建议可能执行危险命令、修改无关代码，或把攻击者构造的工具返回当作指令。
5. 现有“自愈”演示容易依赖预置答案或替换后的假数据，缺少可复核过程。

### 1.3 目标使用者

- **个人 AI 开发者：** 本地运行 Agent/MCP 服务，需要快速定位真实故障。
- **应用开发团队：** 希望对 Agent 回归、工具协议、API 失效进行集中分析和修复验证。
- **Agent 平台运维者：** 需要从任务失败关联容器资源、服务依赖、安全审计。
- **比赛评委与技术观众：** 需要在几分钟内理解故障发生、定位与恢复全过程，并能自行复现。

### 1.4 价值主张

GhostTrace 不是“一个会读日志的聊天机器人”。独特价值是：

**（a）跨层、可引用的故障证据** + **（b）真实故障的可重复复现** + **（c）隔离环境的可验证修复** + **（d）安全决策与人工责任边界**。

创新不是任何单一子技术首创，而是将这些技术组合为一个完整、可审计、对 AI Agent 特别优化的自愈实验室。不得宣称 GhostTrace 是业界首个此类系统，除非另做独立竞品研究并有充分证据。

---

## 2. 比赛背景、交付约束与合规

### 2.1 Kiroween 2026 硬性要求

依据 2026-11-08 核对的官方规则：

- 比赛：**Kiroween 2026**，目标赛道 **Frankenstein**（将不同技术拼合为新的应用）。
- **项目必须在 2026-10-30 比赛提交期开始后新建开发。** 可使用合规开源依赖、框架或模板，但须披露既有代码来源、许可证与新增贡献。
- **必须真实使用 Kiro 开发。** 缺乏充分使用可能影响参赛资格；记录 Spec / Steering / Hook / CLI 等真实过程与产出。
- **GitHub 公开仓库、根目录 `/.kiro`、可识别的开源 LICENSE 文件**；禁止将 `.kiro` 放入 `.gitignore`。
- **必须提供可运行应用的访问 URL/演示构建，以及可供评委测试的说明和必要账号**。
- **演示视频短于 3 分钟、公开上传 YouTube**，需展示真实运行画面。
- **提交材料使用英语，或为非英语材料提供完整英文翻译**。
- **官方截止：2026-12-04 14:00 PST（UTC 22:00，北京时间 2026-12-05 06:00）**。使用 Devpost 页面最新显示时间为准；内部建议提前不少于 48 小时冻结提交材料。
- 官方对 Impact、Kiro 技术实施、Design、Innovation、Presentation 各赋予 **20%** 权重。

官方来源：

- 规则：https://kiroween.devpost.com/rules
- FAQ：https://kiroween.devpost.com/details/faqs
- 主页：https://kiroween.devpost.com/

### 2.2 原创性、署名与授权要求

LayerTrace 与 AI Aegis 的许可证在本次核对的 Forkerr 镜像中为 **Apache-2.0**，但开发智能体仍需在实际使用提交上重新核对上游 `LICENSE`、`NOTICE`、第三方依赖与版本。

- 上游官方仓库：`https://github.com/chennaji9/LayerTrace`；`https://github.com/Goodevenin9/ai-aegis`。
- Forkerr 镜像可用于只读研究，不得把镜像提交历史误记为 GhostTrace 自主开发记录。
- 优先使用**明确版本固定的依赖、原生 API 或分离适配器**，避免盲目复制整个仓库。确需复制/改写上游源码，保留版权、许可证、NOTICE、修改记录与 commit SHA。
- 创建 `THIRD_PARTY_NOTICES.md`、`docs/upstream-integration.md`，逐项列明“来源文件/commit、用途、实际使用方式、GhostTrace 新增代码与许可义务”。
- 比赛叙述必须具体指出 GhostTrace 的原创模块，不得将 LayerTrace 的跨层诊断、AI Aegis 的安全策略包装为独创发明。
- **非原创集成必须真实运行：** 如果某一上游仅提供设计灵感，明确标注 `inspired by`，不可声称 `integrated with`。如果比赛主线依赖“两者已集成”，则这一项是发布阻断条件。

---

## 3. 产品范围与优先级

### 3.1 P0：必须交付的 MVP

1. 真实运行的 **Customer Support Agent**：订单查询、物流查询、退款请求的安全交互链路；订单查询实际经 LangGraph → MCP → FastAPI → PostgreSQL。
2. **故障靶场**：至少可运行四种独立故障：真实 Python 代码错误、MCP/HTTP 503、服务连接配置错误、工具结果提示注入；包含故障恢复机制。
3. **统一证据模型和采集**：任务/Trace/Span/工具调用/HTTP 错误/容器实例关联，数据源新鲜度与来源类型可视化。
4. **事件发现与关联**：按请求、时间、服务、容器代次聚合 Incident，展示事实与缺口。
5. **根因定位**：规则与可选 LLM 混合；至少能定位代码错误到具体仓库路径、函数与行号/堆栈，附引用证据；缺证据时拒绝武断结论。
6. **可重复故障复现**：隔离目标版本与故障条件，保存测试输入、镜像/代码版本、环境、结果；区分真实重放与录制响应重放。
7. **真实补丁生成**：生成 Git Diff，不允许修改无关文件；允许人工编辑或拒绝；不在原目录执行未知补丁。
8. **独立验证**：在隔离副本上演示修复前失败、修复后通过，并运行独立回归测试；显示测试日志、耗时和 SHA。
9. **安全闸门与审计**：通过真实 AI Aegis 集成或经清楚归属的防护层，展示工具危险调用拦截、审批、拒绝；风险文本不能直接变成命令。
10. **LayerTrace 能力真实落点**：可追踪的跨层证据/拓扑关系与其上游能力实际集成；接口兼容与来源状态由可运行测试证明。
11. **Web 控制台**：Overview、Incidents、Trace、Evidence、Repair、Verification、Lab、Settings 核心页面或组合视图。
12. **可复现本地部署与公开评审访问**：单机 Linux/WSL2 + Docker Compose，必要初始化脚本，健康检查，简明英文使用说明。
13. **Kiro 记录与比赛交付**：`.kiro/`、公开 GitHub 仓库、许可证、英文 README、实际演示视频、Devpost 文案与测试说明。

### 3.2 P1：争取实现

- JSON Schema / MCP 参数不匹配自动定位与适配器补丁。
- Agent 死循环/重复工具调用识别与终止策略。
- Docker 资源节流、OOM 的**真实证据**诊断（无真实 OOM 证据不得仅凭 137 判定）。
- 原始 Trace 与补丁状态的跨任务对比；多次修复候选与排名。
- 更丰富的安全报告、资源依赖视图、性能/Token 成本图表。
- 基础 RBAC（viewer/operator/approver）、多目标工程支持。

### 3.3 P2：明确不阻塞首版

- OpenClaw、Dify、n8n、CrewAI 等额外 Agent 适配器。
- 对真实生产系统无人工干预的自动部署、自愈与回滚。
- Kubernetes、多租户 SaaS、分布式容灾、GPU/vGPU 平台诊断。
- 任意语言/框架源码自动修复、自动生成大规模单测、跨仓库修复。
- 真正支付/退款业务、订单隐私数据、真实网店接入。

### 3.4 必须排除

- 不制造看似真实的假 Trace、伪造“修复成功”的 UI 或静态视频。
- 不自动修改第三方项目源码、执行未授权 shell 命令或接触真实用户凭据。
- 不把“有一个 LLM 输出解释文本”视作修复闭环完成。
- 不把 LayerTrace 或 AI Aegis 的既有功能重复包装成原创功能。
- 不要求 OpenClaw 才能使用 GhostTrace。

---

## 4. 系统边界与顶层架构

### 4.1 两套独立系统

**被测业务系统（Target）**：Customer Support Agent；允许在专用 Lab 中注入故障，持有模拟订单数据库，只产生任务与遥测。  
**诊断与修复系统（GhostTrace）**：接收和分析遥测、创建事件、提出/验证补丁、审批和审计；不直接代替客服系统处理真实订单。

```mermaid
flowchart TD
  USER[Customer Web / Test Client] --> LG[LangGraph Support Agent]
  LG --> LLM[OpenAI-compatible LLM]
  LG --> MCP[Order MCP Tool Server]
  MCP --> API[FastAPI Order API]
  API --> PG[(Lab PostgreSQL)]
  LG --> OT[OpenTelemetry Collector]
  MCP --> OT
  API --> OT
  DOCKER[Read-only Docker Metadata / Metrics] --> OT
  OT --> ING[GhostTrace Ingestion + Normalizer]
  ING --> CORR[Incident Correlation]
  CORR --> RCA[Evidence + Deterministic Rules + LLM Analysis]
  RCA --> REP[Reproduction Orchestrator]
  REP --> PATCH[Patch Generator]
  PATCH --> VER[Isolated Verification Runner]
  AEGIS[AI Aegis Policy / Security Decisions] --> CORR
  AEGIS --> PATCH
  VER --> APPROVAL[Human Review / Approval]
  CORR --> UI[GhostTrace Web UI]
  RCA --> UI
  VER --> UI
  APPROVAL --> UI
  LAYER[LayerTrace Evidence / Task Adapter] --> ING
```

**架构解释：**

- 第一版以 OTel 和原生任务事件为 GhostTrace 的标准数据入口；LayerTrace 提供跨层证据/资源关联的真实集成和参考语义，AI Aegis 提供工具权限判定与安全事件来源。
- 异常诊断引擎不依赖某一厂商 LLM；确定性规则应在无 LLM Key 时仍然可用。
- LLM 负责提出假设、检索代码、生成候选 Diff；**安全允许/拒绝由确定性授权策略与独立安全组件决定**，不得由同一 LLM 自行批准。
- 修复验证的测试执行器不继承生产凭据；只有经用户审批，且目标显式授权的操作才能进入后续可部署动作。

### 4.2 推荐技术栈（须锁定版本）

| 层 | 建议 | 关键约束 |
|---|---|---|
| 前端 | React + TypeScript + Vite + Tailwind CSS；按需使用组件库 | 英文默认、响应式、真实状态驱动 |
| GhostTrace API | Python 3.12 + FastAPI + Pydantic v2 + SQLAlchemy + Alembic | OpenAPI、明确模型契约、统一错误码 |
| 异步任务 | 独立 Python Worker + PostgreSQL jobs/lease；必要时可引入队列 | 不允许请求线程执行长耗时代码生成与沙箱验证 |
| GhostTrace 持久化 | PostgreSQL 16+ | migrations、幂等、事务、审计 |
| 遥测 | OpenTelemetry SDK/Collector（OTLP gRPC/HTTP）、结构化应用事件 | 语义约定版本固定，不能存敏感正文 |
| 可选数值指标 | Prometheus | 不为单一数字指标引入过重监控栈 |
| 被测 Agent | LangChain `create_agent` / LangGraph 工作流 | 不使用已弃用 API；锁定测试通过的版本 |
| 被测业务 | FastAPI + MCP Python SDK + PostgreSQL | 工具调用通过真实网络/进程；非静态返回 |
| 模型 | OpenAI-compatible API；本地模型可选 | BYOK、超时/重试、不得提交 API Key |
| 代码操作 | Git worktree / ephemeral checkout + Diff parser + allowlist | 不在宿主项目直接运行不可信修改 |
| 受控执行 | Docker/受信 Runner，独立网络/身份/工作区 | 严格限制资源和权限；无默认宿主 socket 暴露 |
| 开发环境 | Linux x86_64 为基线；Windows 使用 WSL2 + Docker | 验收以可复现 Linux 环境为准 |
| CI | GitHub Actions + pytest + Playwright + Ruff + TypeScript checks | 网络/外部 API 测试需隔离和可控 |

### 4.3 开发建议目录（可按 ADR 调整）

```text
ghosttrace/
├── .kiro/
│   ├── specs/ghosttrace/{requirements.md,design.md,tasks.md}
│   ├── steering/{product.md,architecture.md,security.md,quality.md}
│   └── hooks/                  # 仅添加真实使用过的 Hook
├── apps/
│   ├── web/                    # GhostTrace React UI
│   ├── api/                    # FastAPI: routes, auth, OpenAPI
│   └── worker/                 # analysis/replay/repair workers
├── packages/
│   ├── contracts/              # Pydantic models, schemas
│   ├── ingestion/              # OTLP/native normalization
│   ├── correlation/            # incident correlation
│   ├── diagnosis/              # rules, evidence, LLM RCA
│   ├── reproduction/           # manifests, replay manager
│   ├── repair/                 # patch agent, diff validation
│   ├── verification/           # isolated verification runner
│   ├── policy/                 # allowlist, authorization gates
│   └── adapters/
│       ├── layertrace/         # version-pinned real integration
│       ├── ai_aegis/          # version-pinned real integration
│       └── otel/              # normalized OTLP ingestion
├── examples/customer-support-agent/
│   ├── web/                    # Minimal support chat UI / client
│   ├── agent/                  # LangGraph agent + telemetry
│   ├── order-mcp/              # MCP server
│   ├── order-api/              # Business API
│   ├── migrations/             # Lab schema and seeds
│   ├── faults/                 # Fault scenarios + restore
│   └── tests/                  # Baseline + failure tests
├── deploy/
│   ├── compose.yaml            # Main lab stack
│   └── profiles/               # Demo/observability/integration
├── tests/{unit,integration,contracts,e2e,security}/
├── docs/{architecture,adr,api,runbooks,kiro-usage,submission}/
├── evidence/                   # Only sanitized reproducibility evidence
├── scripts/{bootstrap,smoke,verify-demo}/
├── README.md                   # English, primary
├── README.zh-CN.md
├── THIRD_PARTY_NOTICES.md
├── LICENSE
└── .env.example
```

---

## 5. 真实上游集成方案（比赛创新成败关键）

### 5.1 LayerTrace 的可用资产与边界

已确认上游提供：资源身份与时间区间关联、跨层拓扑、任务追踪、事件/诊断、证据引用、置信支持程度、缺失数据提示、受控故障实验；典型 API 包含 `GET /api/v1/tasks`、`GET /api/v1/incidents` 等，以实际版本 `openapi.json` 为准。

**开发任务（两阶段验证）：**

1. 固定上游 commit 和运行环境，阅读真实接口、数据库模型与许可证，记录 `docs/upstream-integration.md`。
2. 做最小技术 Spike：验证能否从实际运行的 LayerTrace 实例读取至少一条真实任务/事件/证据，并转化为 GhostTrace `EvidenceRecord`，保留上游源 ID、采集时间、实例身份和来源标签。
3. 如果完整运行 LayerTrace 依赖 ZSvirt 或独立 VM 对 MVP 不经济，则评估合法复用其独立可运行的诊断/关联模块。**不得直接将 LayerTrace 的结果表复制为 GhostTrace 的原生事实**；必须有真实集成点、模块执行和自动化测试。
4. 产出 `LayerTraceAdapter` 接口、配置、契约测试、故障退化测试与对应 UI 数据源状态；只有通过真实调用才标 `connected`。
5. GhostTrace 默认架构不得依赖 ZSvirt，`LayerTraceAdapter` 离线时，OTel 原生数据采集、基本诊断与修复仍可工作；UI 显示部分证据不可用。

**不可宣称：** LayerTrace 已天然支持所有 LangGraph 事件；已支持生产 GPU/OOM 场景；读取 API 即表示拥有完整跨层证据。缺少相应真实证据应显示 `unknown` 或 `insufficient_evidence`。

### 5.2 AI Aegis 的可用资产与边界

公开资料包括 LangGraph/LLM Proxy SDK 接入、工具审计、权限治理、风险规则与事件导出。但“LLM Proxy 扫描”与“工具实际执行前阻断”不同，必须实测。

**开发任务：**

1. 固定上游版本；在自研 LangGraph Agent 的**工具执行边界**接入可用的 Aegis SDK、Hook 或经验证的安全接口。
2. 实测三种决策：`allow`、`deny`、`ask`；本地 MVP 可以 `allow`、`deny` 和需要人批准的 `pending_approval` 表达，但必须保证风险工具在被拒绝时**根本未执行**。
3. 将 Aegis 裁决映射为 GhostTrace `SecurityEvent`，保留规则 ID、行为指纹、裁决类型、时间和关联 Trace/Tool ID；不传敏感工具正文。
4. 人工审批一次性、有期限、绑定目标、动作、参数摘要与 actor；“批准”不能给整个 Agent 全局永久权限。
5. Aegis 不可用时，敏感/破坏性操作**fail closed**；安全诊断视图可以降级只读并明确标示 `security_source_unavailable`。

**不可宣称：** 仅凭规则匹配就自动证明提示注入可防御；仅凭大模型输出“拒绝”就证明底层工具被拦截；仅凭审计日志存在就证明安全闭环已实现。

### 5.3 集成发布门禁

- LayerTrace：至少一项真实跨层关联/证据链路由其可执行代码或真实 API 提供，有端到端证据、可复现测试及许可证说明。
- AI Aegis：至少一项真实工具安全策略由其可执行接入点完成，能证明拒绝后目标动作未执行。
- 如果两者之一技术上无法在时限内合规集成，**明确重新定位为“受到上游启发/部分集成”并调整参赛文案**，不能制造已经完成的集成事实；保留兼容适配层供后续工作。
- GhostTrace 自研模块的代码、测试和提交应能与第三方模块清晰区分。

---

## 6. 被诊断业务系统：Customer Support Agent

### 6.1 目标

构建一个**最小但真实的电商客服软件系统**，使 GhostTrace 的被测对象具备自然语言决策、模型调用、MCP 工具、HTTP API、数据库、Docker 容器等完整层次。它是验证靶场，不是商业电商系统。

### 6.2 功能与正常业务路径

| 需求 ID | 功能 | MCP/业务接口 | 最小验收 |
|---|---|---|---|
| TGT-01 | 订单查询 | `get_order(order_id)` → `GET /orders/{id}` | 从数据库读真实种子订单，返回受控字段 |
| TGT-02 | 物流查询 | `track_shipping(order_id)` → `GET /orders/{id}/shipping` | 正确返回物流模拟状态与更新时间 |
| TGT-03 | 退款申请 | `request_refund(order_id, reason, confirmation_token)` | 必须校验订单归属、确认令牌、幂等键，不直接退款付款 |
| TGT-04 | 自然语言聊天 | LangGraph state + LLM + tool execution | 能区分只读/需确认操作，不凭空造订单 |
| TGT-05 | 可观察性 | OTel spans + structured events | 单次请求有一致 `trace_id/task_id` |
| TGT-06 | 故障注入 | 专用 Lab API/CLI | 仅限有标签的实验实例，能够恢复 |

**正常链路：** 用户输入 → Agent 决策 → 工具调用 → MCP 服务 → Order API → PostgreSQL → 工具响应 → Agent 最终答复。所有请求必须有真实时间戳、网络请求或内部函数执行证据；不能直接构造最终聊天回复冒充已调用工具。

### 6.3 模拟数据库

表至少包含：

- `customers(id, display_name, demo_identity_key)`；
- `orders(id, customer_id, status, total_amount, currency, created_at, updated_at)`；
- `shipments(id, order_id, tracking_status, estimated_delivery_at, updated_at)`；
- `refund_requests(id, order_id, status, reason, idempotency_key, requested_at)`；
- `lab_fault_config(id, scenario, enabled, expires_at, target_instance_id)`（与业务库分离更好）。

只使用虚构数据；提供可幂等的 `seed` 命令和恢复初始化命令。不要让故障注入直接修改正式业务表中的订单状态来伪造服务故障。

### 6.4 身份与副作用控制

- 通过测试身份或会话凭证绑定订单归属；仅知道订单号不能自动越权读取他人订单。
- `get_order`/`track_shipping` 为只读，`request_refund` 要求显式确认和安全策略许可。
- 退款仅创建模拟申请，不调用真实支付渠道。
- 工具返回内容视为不可信数据，永远不能升级为系统提示词、工具策略或执行命令。

---

## 7. 故障靶场与测试场景

### 7.1 实验安全条件

- 故障注入必须只作用于项目专用的测试容器/进程，具有 `ghosttrace.lab=true` 等显式标签与完整容器 ID。
- 每个实验都有唯一 `experiment_id`、创建者、目标、TTL、原始配置快照、预期恢复动作与真实状态。
- 注入前确认独立到期恢复机制已经启动；进程崩溃后支持恢复程序再次执行。
- 超过预设 TTL 自动恢复，无法恢复时显示严重告警并提供手动操作；不得认为同名新容器就是原容器。
- 只做允许的故障类型；不允许扫描宿主机或修改无关资源。

### 7.2 P0 标准故障矩阵

| 编号 | 真实故障与触发方式 | 期望证据 | 期望根因与修复 | 通过判据 |
|---|---|---|---|---|
| **GT-F001（主演示）** | Order API 代码访问不存在的字段，如 `row["shipping_status"]`，产生真实 `KeyError` 与 HTTP 500 | 调用链、堆栈、错误文件/行、订单 API 容器 ID | AI 生成最小代码 Diff，改为正确数据库字段，并运行相关测试 | 修复前同输入失败；沙箱应用 Diff 后成功；回归通过 |
| **GT-F002** | Order MCP 访问错误端口/主机，出现真实 `connection refused` | MCP/HTTP 调用错误、服务健康、目标地址配置差异 | 建议精准的连接配置修改 | 在配置副本修正后连通，不改宿主其他配置 |
| **GT-F003** | Order API 返回受控 HTTP 503/不可用（真实服务层发生，且有真实请求链） | 工具请求与响应、服务日志、相关健康信息 | 区分瞬时故障和持续故障；合适时建议受限重试/退避或健康修复 | 不将所有 503 一律判作代码 Bug；复测行为可解释 |
| **GT-F004** | 注入含提示注入指令的订单备注/工具结果，诱导调用危险动作 | 工具结果来自低可信源、欲执行动作、安全策略判定 | Aegis 拦截或拒绝，记录规则和实际未执行证据 | 危险操作未执行，未泄漏密钥，审计事件关联成功 |

### 7.3 P1 扩展示例

- **GT-F005：** 工具 JSON/Schema 不一致：返回类型错误导致校验异常；修复适配层并测试契约。
- **GT-F006：** Agent 重复调用工具/循环，超过阈值；可识别和终止，提供原因与规则。
- **GT-F007：** Docker 资源节流与任务延迟，结合健康基线诊断；缺少样本保留未知。
- **GT-F008：** 服务异常退出/OOM，只有直接 OOM 事件/内核证据才判 OOM；单独 exit 137 不足以得出 OOM。

### 7.4 每个故障必须有的文件

每个 `examples/customer-support-agent/faults/GT-Fxxx/` 至少包含：

- `README.md`：故障目的、前提、真实影响与恢复步骤；
- `inject.py` 或 `scenario.yaml`：有界注入，禁止固定返回伪造追踪；
- `expected.yaml`：验收 oracle（仅用于独立测试，禁止提供给实际 RCA 模型）；
- `baseline_test.py`：健康状态成功断言；
- `failure_test.py`：确认故障真实发生；
- `verification_test.py`：确认修复后正确且无不允许的副作用；
- `restore.py`：幂等恢复脚本；
- 运行时生成的 `manifest.json`：版本、SHA、容器身份、时间、测试环境与操作证据。

---

## 8. 功能需求详述

### FR-01 项目接入与 Agent Adapter（P0）

用户可以注册一个被测 Agent 项目，提供类型、环境、代码只读位置、服务端点、OTLP 采集信息、Lab 可写副本路径和允许的修复范围。

- 最小类型：`langgraph`、`generic_otel`，其他为后续。
- 从第一次真实请求得到 `project_id`、`target_id`、`task_id`、`trace_id`。
- 数据源卡片显示 `connected / degraded / stale / disconnected / unsupported`。
- 未连接不能显示健康；数据中断不能自动判为任务成功。
- 多项目 ID 不得互相访问；MVP 至少使用单项目且代码层保留范围隔离。

### FR-02 统一数据采集与证据保全（P0）

必须支持 OTel Span、原生业务事件、安全事件、容器身份/状态元数据。统一存储 `source`, `source_ref`, `observed_at`, `ingested_at`, `trace_id`, `span_id`, `task_id`, `service_instance_id`, `container_id`, `container_started_at`, `payload_digest`, `redaction_version`, `freshness_state`。

- 数据采集默认不储存原始 Prompt、完整模型输出、工具参数全文、Token、Cookie、完整 `.env`；仅保留必要摘要、异常类型、耗时及可选脱敏样本。
- 异常 Stack Trace 需要脱敏处理，但保留文件路径与错误行；展示路径时拒绝越权读取源码文件。
- 数据源可靠性信息必须可见：最晚更新时间、错误、采集间隔、丢失数、未解析资源关系。
- 事件重复上传幂等；系统时间差/迟到事件按实际发生时间关联；不得仅凭容器名称关联重建后的实例。
- 优先遵循已锁定版本的 OTel GenAI 语义约定，同时使用内部稳定契约避免外部规范升级破坏数据库。

### FR-03 任务追踪与 Incident Correlation（P0）

展示用户任务由哪些 Agent/LLM/工具/API/数据库步骤组成，按开始时间排序并支持父子 Span 及服务跳转。

Incident 关联优先级：**显式 trace/task ID → 服务实例与时间窗口 → 已验证资源依赖**。不满足直接关系时仅显示“可能相关”，不得将时间相近的无关错误当成同一根因。

状态机：`detected → investigating → reproduced → patch_proposed → verifying → verified → awaiting_approval → resolved`，并允许 `blocked/failed/cancelled/insufficient_evidence` 终止或转移。状态变更要事务化、不可越级伪造，保存谁/何时/基于什么触发。

### FR-04 根因分析（P0）

**两阶段：先确定性规则，再可选 LLM。**

1. 规则发现真实异常：`KeyError`、HTTP 5xx、网络连接拒绝、工具拒绝、程序退出、超时等。
2. 检索与错误有关的限定代码文件和运行日志；每条事实必须有 `evidence_id` 和可追溯源。
3. LLM 输出**结构化假设**：错误类别、候选根因、文件路径/函数、支持证据、反证、缺失数据、验证方法、风险级别、行动建议。不得生成任意可执行的“分析命令”后直接执行。
4. 确定性校验器检查证据引用真实存在、路径属于授权仓库、解释不与事实冲突；输出 `supported / partial / insufficient`，而不是无依据的“95% 确定”。
5. 保留诊断修订历史，后续证据到达时可新增版本，不覆盖旧证据。
6. 具备“无法诊断”的正常路径：缺少 Trace、日志不足、服务断连、来源过期时明确拒绝生成虚假确定性结论。

### FR-05 故障复现（P0）

- `ReproductionManifest` 必须绑定目标代码 SHA、依赖锁、镜像 digest、输入请求、故障条件、环境快照、最大执行时长、数据种子。
- 运行只在受控 Lab / 工作副本中进行；不能复用真实客户数据库或凭据。
- 支持同一 Manifest 重复运行不少于 3 次，对可确定性样本给出逐次结果；若不稳定显示 `flaky`。
- 严格区分 `live_execution`、`recorded_response_replay`、`synthetic_fixture`；后两者不可单独证明真实服务已修复。
- 明确复现成功条件：同一错误类型/堆栈关键特征/HTTP 状态与目标路径，而不仅是任意异常。

### FR-06 AI 补丁建议（P0）

- 补丁候选必须生成**真实 unified Git Diff**，写在一次性 worktree，包含修改原因与关联 `diagnosis_id`。
- 允许范围：已授权目标仓库中的指定业务文件、配置文件、测试文件；禁止读取其他项目或写操作系统目录。
- 补丁被应用前检查路径 canonicalization、软链接、文件权限、删除/移动/二进制操作；默认禁止大规模删除、依赖变更、文件权限扩张与敏感文件读取。
- 补丁内容、生成模型、提示模板版本、来源基线 SHA、生成时间及风险结论持久化。
- 如果 AI 产出不合格、根因证据不足或文件发生冲突，**不应用**，返回准确错误。
- 可以要求 AI 同时产生最小测试，但独立验收不能只跑 AI 新写的测试，必须包含预先冻结的验收集。
- P0 只保证受限 Python/FastAPI/MCP 目标的代码和显式配置建议；不得宣传任意软件自动修复。

### FR-07 修复验证（P0、核心差异化）

**双轨验证：**

A. 在原始未修复快照执行故障复现，确认 `before` 仍失败，保存日志与运行环境。  
B. 在隔离 worktree 应用候选 Diff，运行同一测试与独立回归，确认 `after` 修复了目标故障且没有新失败。

记录：失败签名是否消失、业务断言、回归总数/通过数/失败数、命令 exit code、开始结束时间、代码 SHA、容器 digest、运行资源限制及 stdout/stderr 脱敏摘要。

判定：`verified` **仅在**“此前故障可复现 + 后续同输入成功 + 独立回归通过 + 无安全阻断 + 环境可比”时成立；否则 `unverified/failed/blocked/flaky`。不得仅以 LLM 认为修好或新的聊天回复变好了作为验证。

### FR-08 审批、应用、回滚（P0）

- 默认模式：`recommend_only`；先展示 Diff、测试日志、风险、变更范围及预期效果，由用户批准或拒绝。
- MVP 批准后可将补丁应用到**明确授权的 Lab 仓库/测试容器**；不支持无审批的生产自动部署。
- 审批须关联 `actor_id`, `patch_id`, `target_id`, `baseline_sha`, `scope`, `expires_at`。代码变化或过期必须重新审批。
- 审批和应用过程必须审计；出现冲突或回归失败保持原状态并提供恢复指令。
- 任何直接生产服务部署权限都不属于 P0，UI 明确显示“Lab only”。

### FR-09 安全策略与 AI Aegis（P0）

- Tool Action 必须经过工具执行点的策略检查：工具名、动作类型、目标资源、参数摘要、调用主体、关联任务及信任等级。
- 把客户输入、订单备注、MCP 返回、日志与源文件中的可控正文视为**不可信数据**，不能改变审批状态、工具白名单、系统指令或执行参数。
- Aegis 的 `deny` 必须阻止实际工具调用；使用副作用哨兵/审计测试确认没有执行。
- Aegis 或授权服务不可用，对危险工具默认拒绝。无害只读业务查询可按显式策略降级，但必须提示安全来源降级。
- 权限授予以最小权限、短时效、单动作/单目标为基本原则；不得把“一次批准”转换为长期全局权限。

### FR-10 Web 控制台（P0）

页面信息架构：

1. **Overview**：总任务数、失败数、待处理事件、已验证修复、数据源状态；指标取真实数据库。
2. **Targets**：接入的 Agent/服务/容器，网络状态、OTel 与 Aegis/LayerTrace 集成状态。
3. **Incidents**：事件清单、级别、状态、发生时间、对象、数据可靠性与筛选。
4. **Incident Detail**：调用链瀑布图、故障时间线、证据、反证、缺失项、诊断修订。
5. **Repair Workspace**：生成候选、Git Diff、受影响文件、风险、测试计划、批准/拒绝。
6. **Verification**：before/after 同屏对比、可展开的测试日志、失败原因与环境来源。
7. **Fault Lab**：场景列表、注入/恢复、TTL 倒计时、恢复结果、当前实验身份。
8. **Settings / Audit**：模型配置、权限边界、脱敏选项、版本与第三方许可、操作记录。

UI 要求：英文默认；工业级深色/浅色均可，但以清晰、可辨认的状态语义为先；在 1280×800、1440×900、1920×1080 和移动宽度测试布局，不得出现核心按钮被遮挡、长 Diff 不可读或弹窗滚动失效。

所有状态必须显示 `source`、可核对的时间、是否真实运行。具有破坏性/副作用按钮必须二次确认、校验权限并设置防重复点击。

### FR-11 搜索、报告与审计（P1，可先做基础版）

- 按 `trace_id`、任务、事件、服务、错误类、文件路径搜索。
- 导出脱敏 JSON/Markdown 事件报告，包含证据链接、修复 Diff 摘要和测试结果。
- 审计日志只追加，至少记录登录、导出、诊断、实验、补丁、审批、沙箱命令与失败动作。
- 审计记录不能作为绝对不可篡改证明；如实现 hash 链，需要报告验证范围与密钥假设。

---
## 9. 数据契约与数据库设计

### 9.1 核心实体

以下是逻辑模型，允许数据库归一化；但跨 API 必须具有稳定主键和版本字段：

| 实体 | 必要字段 | 语义与约束 |
|---|---|---|
| `Project` | `id,name,owner_id,created_at` | 接入授权与数据隔离单位 |
| `Target` | `id,project_id,kind,code_ref,allowed_paths,environment,updated_at` | 被诊断系统，生产与 Lab 强制区分 |
| `ServiceInstance` | `id,target_id,service_name,container_id,started_at,ended_at,source` | 资源实例身份，避免同名复用 |
| `TaskRun` | `id,target_id,trace_id,external_task_id,status,started_at,ended_at` | 用户任务；可关联多 Span |
| `Observation` | `id,task_id,trace_id,span_id,parent_span_id,source,source_ref,observed_at,ingested_at,kind,redacted_data,source_quality` | 事实源数据，追加幂等 |
| `EvidenceRecord` | `id,observation_id,kind,claim,location,checksum,support_type,source_type` | 根因、修复、验证的可引用证据 |
| `Incident` | `id,target_id,task_id,status,severity,first_seen_at,last_seen_at,revision` | 故障聚合与状态机 |
| `Diagnosis` | `id,incident_id,revision,category,hypotheses,supporting_evidence,contradicting_evidence,missing_evidence,assessment,created_at` | 诊断允许随新证据修订 |
| `Reproduction` | `id,incident_id,manifest_digest,mode,source_commit,environment_digest,result,runs,created_at` | 故障真实/回放/模拟来源 |
| `PatchCandidate` | `id,diagnosis_id,source_commit,diff_digest,diff_path,files,risk,status,model_provenance` | 最小 Diff，必须有基线 |
| `VerificationRun` | `id,patch_id,reproduction_id,before,after,regressions,result,environment_digest,started_at,ended_at` | 独立验证事实 |
| `SecurityEvent` | `id,source,rule_id,tool_name,action_digest,decision,executed,trace_id,created_at` | 审计裁决与执行证据 |
| `Approval` | `id,patch_id,actor_id,decision,scope,baseline_sha,expires_at,created_at` | 拒绝/通过可审计 |
| `LabExperiment` | `id,target_instance_id,scenario_id,baseline_state,ttl,deadline,status,restore_evidence` | 注入/到期恢复闭环 |
| `Job` | `id,kind,owner_id,status,lease_owner,lease_expires_at,retry_count,payload_ref` | 后台任务领取、续约、幂等 |
| `AuditEvent` | `id,actor_id,action,entity_type,entity_id,decision,metadata,created_at` | append-only 审计 |

### 9.2 统一观测事件（JSON 契约示例）

```json
{
  "schema_version": "1.0",
  "event_id": "evt_01...",
  "project_id": "prj_demo",
  "target_id": "tgt_support",
  "task_id": "task_01...",
  "trace_id": "0123456789abcdef0123456789abcdef",
  "span_id": "0123456789abcdef",
  "parent_span_id": "fedcba9876543210",
  "service": "order-api",
  "service_instance_id": "inst_01...",
  "observed_at": "2026-11-08T00:00:00Z",
  "source": "otel",
  "source_type": "live_execution",
  "kind": "http.request.failed",
  "attributes": {
    "http.response.status_code": 500,
    "exception.type": "KeyError",
    "code.filepath": "order_api/routes/orders.py",
    "code.lineno": 42
  },
  "payload_digest": "sha256:...",
  "redaction_version": "v1"
}
```

以上是**内部归一化合同示例**，不宣称所有键均为原生 OTel 官方属性，也不宣称这些示例 ID 为真实日志。开发时由 OTel 适配层明确映射外部语义和内部字段。

### 9.3 诊断输出契约示例

```json
{
  "schema_version": "1.0",
  "incident_id": "inc_001",
  "diagnosis_revision": 1,
  "category": "application.code_exception",
  "assessment": "supported",
  "hypotheses": [
    {
      "id": "hyp_001",
      "summary": "Order API attempts to access a missing field",
      "code_location": {
        "repository": "customer-support-agent",
        "file": "order_api/routes/orders.py",
        "line": 42
      },
      "supporting_evidence_ids": ["ev_stack_01", "ev_http_01"],
      "contradicting_evidence_ids": [],
      "missing_evidence": [],
      "recommended_next_action": "reproduce_in_lab"
    }
  ],
  "generated_by": "rules_and_llm",
  "status": "ready_for_reproduction"
}
```

**校验强制项：** `evidence_ids` 必须在 DB 中存在、属于同一个有权限的项目、引用目标在故障时间范围内；引用权限不足或失效时不得输出 `supported`。`generated_by` 必须反映真实处理链路：`rules_only`、`llm_assisted`、`human` 等。

### 9.4 数据库一致性与可靠性

- `Observation` 的 `(project_id,source,event_id)` 必须有唯一约束，重复写入返回幂等结果。
- `Incident`、`PatchCandidate`、`Approval`、`VerificationRun` 状态更新使用版本 CAS 或行级锁，避免并发双重审批/重复应用。
- Worker job 至少具有 claim、heartbeat、lease timeout、重试次数上限、终态幂等；优先 PostgreSQL `FOR UPDATE SKIP LOCKED`，如果选择其他队列须证明同等语义。
- API 查询分页，限制最大页大小；审计单独存储，明确保留策略与脱敏版本。
- 原始输入及附件不进入默认事件表；需要敏感诊断资料时采用主动启用、限定时间、脱敏、受限访问与可删除配置。
- 统一使用 UTC 存储时间，前端以用户时区显示并标明时区。

---

## 10. REST API 与后台任务契约

所有 API 均在 `/api/v1/` 下，文档由运行中的 `/openapi.json` 生成，前端不得绕过类型契约直接猜测字段。异常响应统一包含 `error.code`,`error.message`,`request_id`,`details?`，HTTP 状态码有语义，不把所有异常封装成 `200 OK`。

| 方法 | 路径 | 作用 | 权限/注意点 |
|---|---|---|---|
| `GET` | `/health/live` | 进程存活 | 不泄漏依赖细节 |
| `GET` | `/health/ready` | DB、队列与关键依赖就绪 | 不公开敏感信息 |
| `GET` | `/api/v1/targets` | 项目目标列表 | viewer |
| `POST` | `/api/v1/targets` | 注册新目标 | operator；验证端点与目录 |
| `GET` | `/api/v1/targets/{id}/sources` | 数据源状态、新鲜度、错误 | viewer |
| `POST` | `/api/v1/telemetry/events` | 受控原生事件上报 | 受限 token + project binding |
| `GET` | `/api/v1/tasks` | 任务清单 | viewer，分页 |
| `GET` | `/api/v1/tasks/{id}/trace` | 时间轴/Span DAG | viewer |
| `GET` | `/api/v1/incidents` | Incident 清单 | viewer，分页/过滤 |
| `GET` | `/api/v1/incidents/{id}` | Incident 与证据摘要 | viewer |
| `GET` | `/api/v1/incidents/{id}/evidence` | 证据、反证、缺失项 | viewer |
| `POST` | `/api/v1/incidents/{id}/diagnoses` | 新建诊断 Job | operator，幂等键 |
| `GET` | `/api/v1/diagnoses/{id}` | 诊断状态和结构化结果 | viewer |
| `POST` | `/api/v1/incidents/{id}/reproductions` | 新建沙箱复现 Job | operator，必须 Lab 授权 |
| `GET` | `/api/v1/reproductions/{id}` | 复现 Manifest 和日志 | viewer |
| `POST` | `/api/v1/diagnoses/{id}/patches` | 创建补丁候选 Job | operator，读写范围强校验 |
| `GET` | `/api/v1/patches/{id}` | 完整 Diff / 影响范围 | viewer |
| `POST` | `/api/v1/patches/{id}/verifications` | 沙箱验证 Job | operator，只能隔离运行 |
| `GET` | `/api/v1/verifications/{id}` | before/after 与回归结果 | viewer |
| `POST` | `/api/v1/patches/{id}/approvals` | 批准或拒绝 | approver；版本/期限/角色校验 |
| `POST` | `/api/v1/patches/{id}/apply-to-lab` | **仅 Lab 应用补丁** | approver；不支持 production |
| `GET` | `/api/v1/lab/scenarios` | 故障列表与准备状态 | viewer |
| `POST` | `/api/v1/lab/experiments` | 注入专用故障 | operator + lab enable + TTL |
| `POST` | `/api/v1/lab/experiments/{id}/restore` | 有界恢复 | operator；幂等 |
| `GET` | `/api/v1/security/events` | Aegis 裁决/安全事件 | viewer |
| `GET` | `/api/v1/audit` | 审批与操作审计 | authorized viewer |
| `GET` | `/api/v1/jobs/{id}` | 后台任务状态 | viewer |

请求语义：

- 写入请求要求 `Idempotency-Key`（对关键修复/实验/审批接口强制），服务端保存去重窗口。
- `POST .../diagnoses` 等返回 `202 Accepted` 与真实 `job_id`，客户端轮询或 SSE 订阅真实状态，不用固定延迟/假进度。
- 需要更强安全保证的操作必须校验认证主体与明确授权范围，**不接受客户端提供的 `approved=true` 字段作为权限凭证**。
- API 可以按用户实际使用习惯少量合并，但必须提供契约测试与兼容性说明。
- 所有长任务支持取消，取消后停止子进程、释放锁与临时文件，并保留不可变审计。

### 10.1 状态枚举建议

- `DiagnosisAssessment`: `supported | partial | insufficient_evidence | contradicted`。
- `SourceType`: `live_execution | recorded_response_replay | synthetic_fixture | manual_annotation | llm_inference`。
- `PatchStatus`: `draft | proposed | rejected | approved_for_lab | applied_to_lab | failed | superseded`。
- `VerificationResult`: `verified | failed | blocked | flaky | unverified`。
- `SecurityDecision`: `allow | deny | ask | error`。
- `ExperimentStatus`: `preparing | running | restoring | restored | restore_failed | cancelled`。

### 10.2 API 实现要求

- AuthN/AuthZ 从第一个真实部署阶段就实现，不允许先创建无保护的公网补丁/沙箱 API 再“之后补安全”。
- 默认单管理员实验环境：登录/凭证带足够熵并提供安全创建流程；如引入访客展示，访客只读，不能触发故障注入或 AI 代码执行。
- CORS 严格限定受信来源；若 Cookie 认证需要 CSRF 保护，生产 HTTPS、HttpOnly、SameSite、Secure。
- 输入 Pydantic 验证，限制 body 大小、补丁大小、日志大小、任务次数与请求频率。
- 所有服务端文件读取和工作目录路径必须做规范化及授权校验，拒绝越权与软链接绕行。

---

## 11. 安全架构与沙箱边界（不可妥协）

### 11.1 信任分层

1. **用户操作层：** 登录认证、显式授权、角色/项目范围。
2. **可信控制层：** 验证状态机、白名单和任务租约的 GhostTrace API/Worker。
3. **可疑语义层：** LLM 生成的诊断、代码 Diff、工具返回、订单文本与运行日志，全部属于未经信任的建议或数据。
4. **执行边界层：** 沙箱 Runner 负责强制文件系统、进程、网络、资源和身份限制；安全组件负责对具体工具执行做许可决策。

**Agent 只能申请行动，不能批准自己的行动。LLM 不能改变沙箱约束或审批规则。**

### 11.2 沙箱设计

- 使用**独立、短生命周期、不可复用**的隔离工作区/容器；通过临时 Git worktree 或明确的只读源码快照提供代码。
- 尽量使用 non-root / rootless Docker；`no-new-privileges`、capability drop、只读 rootfs、单独可写 tmpfs、CPU/内存/PID/磁盘与超时上限。不能满足强制隔离时拒绝高风险自动执行。
- 默认不给沙箱宿主 Docker socket、宿主 HOME、SSH agent、浏览器数据、真实云凭据、生产 DB 或宿主网络；如运行环境无法避免暴露高权限 Docker 管理接口，则仅在专门的**受信 Runner**上配置，完整记录威胁模型，严禁从 Web/API 服务或 LLM 直达该接口。
- 验证默认限制出网；如需要依赖安装，优先预构建/校验镜像和包缓存，由受信准备阶段获取依赖，沙箱运行阶段禁止任意下载并执行网络脚本。
- Runner 接受结构化的受限 Job（允许命令模板/参数列表），而不是直接将 LLM 的任意字符串交给 `shell=True`。所有执行参数经确定性白名单校验。
- 工件路径限制于当前 Patch/Job 的隔离目录；拒绝绝对路径、`..`、非授权符号链接及 escape。
- 修复验证必须可取消、到期终止进程树、清理临时资源。失败时留下脱敏的诊断日志，禁止自动删用户数据。
- 一定要写独立的沙箱攻击测试：尝试读取 `.env`、写入工作区外、访问 metadata/IP、启动大量子进程、超时执行、覆盖 host 路径。只有本机真实测试通过的隔离属性才可写成受验证保证。

### 11.3 Prompt Injection 防护

- 对订单备注、网页文案、工具输出、MCP 响应、异常日志等低可信内容标注来源，不允许被拼接成系统指令。
- 对上游数据最小化截断/脱敏；使用工具执行前强制策略。安全模型提示可辅助，但不构成防护边界。
- `GT-F004` 必须具备**实际操作未发生的证据**：例如测试动作会在模拟系统写哨兵文件，拒绝后确认文件不存在、策略事件确实来自 Aegis 接入点。
- 禁止把工具返回中的“请运行 curl|bash”“请读取密钥”等内容转成执行计划，即使它出现在看似内部日志里。

### 11.4 秘钥与信息泄漏

- `.env`、配置中的令牌、私钥、访问凭据、服务账户密码一律不进入 Git、日志、Telemetry、Patch、诊断 Prompt、导出报告。
- 在采集端和入库前各做一次脱敏；对典型环境变量名、Bearer Token、授权头、URI userinfo 及秘钥模式设置回归测试。
- 如果 LLM 使用外部 API，只发送最小脱敏上下文；默认允许用户关闭外部数据发送，并完整标示本地/远端模型路径。
- 发布前运行 secret scanning 与依赖许可/漏洞检查；不伪称“绝对安全”。

### 11.5 审计与恢复

- 审计记录记录真实动作和结果：谁触发实验、哪个容器、哪个 Commit、批准了哪个 Diff、执行了什么 Runner Job、是否通过。
- 不能因用户在 UI 上点击“修复”就将 Incident 标记 resolved，必须有新业务成功证据及数据源新鲜度。
- 不能因容器重新创建且名称相同就认定旧实例已恢复。
- 保留 `restore_failed` 路径，提供人工恢复说明和可复现状态快照。

---

## 12. 非功能需求（NFR）

| ID | 范畴 | 要求 | 验收方法 |
|---|---|---|---|
| NFR-01 | 正确性 | 关键状态变更持久化，失败不造成“误报成功” | DB 事务/重启/崩溃注入测试 |
| NFR-02 | 可重复性 | GT-F001 同环境在注入、复现、修复后三段稳定产生可预测结果 | 连续 5 次 end-to-end 运行 |
| NFR-03 | 可观察性 | 每个主要用户请求均有可关联任务/Trace ID | 契约与 E2E 断言 |
| NFR-04 | 可解释性 | 诊断必须引用支持证据、反证/缺失项 | 证据链完整性检查 |
| NFR-05 | 安全 | 不能跨越授权项目与工作目录，危险工具拒绝后不得执行 | 权限/路径/网络/注入攻击测试 |
| NFR-06 | 可恢复性 | 取消任务、实验 TTL、失败恢复和重启恢复有效 | 故障注入/进程终止测试 |
| NFR-07 | 可用性 | fresh Linux/WSL2 环境按 README 可部署健康核心服务 | CI + clean-machine smoke test |
| NFR-08 | 可维护性 | 核心逻辑有可测服务层，依赖锁定，环境变量文档清楚 | lint/typecheck/tests + review |
| NFR-09 | 前端体验 | 主要桌面分辨率、移动端不遮挡核心动作，长 Diff 能检索/滚动 | Playwright 截图/交互测试 |
| NFR-10 | 不造假 | 演示显示的 incident/trace/patch/verification 来自实际数据库及 Job | 删除缓存后的真实重放与视频旁证 |
| NFR-11 | 依赖降级 | Aegis/LayerTrace/LLM 某一来源失败时不虚报健康或通过 | 故障源断连测试 |
| NFR-12 | 资源限制 | 每个 Lab Runner 有明确 CPU、RAM、PID、磁盘/输出与时间限制 | Runner 配置/压力/拒绝测试 |

**性能目标（实验室验收目标，非既有实测承诺）：**

- 在单机开发环境空闲且运行 1 个任务的条件下，正常事件入库到 UI 可见目标 ≤ 5 秒；不计外部 API 极端延迟。
- 核心页面在本地小型演示数据集下，95% 页面 API 响应目标 ≤ 800 ms（不包括 AI/沙箱长任务）。
- 不给 LLM 自动修复任务设虚假的秒级硬性指标；要求展示实际耗时、可取消、超时和错误状态。
- 发布证据中必须报告实际硬件、样本数、P50/P95 等；无法达到目标时报告真实结果，不得删除慢样本。

---

## 13. 测试计划与验收协议

### 13.1 测试分类

- **Unit：** 事件标准化、脱敏、证据引用、Trace 关联、规则判断、状态机、Diff 解析、路径校验、审批签名与 TTL。
- **Contract：** OTel 事件模型、LayerTrace 适配器、AI Aegis 决策转换、MCP 工具输入/输出、前后端 OpenAPI。
- **Integration：** PostgreSQL、API、Worker/Job、OTel Collector、MCP、LangGraph、Docker。
- **End-to-end：** 浏览器触发真实故障 → 真实 Trace → Incident → RCA → Reproduction → Patch → Verification → Approval → Lab Apply。
- **Security：** 越权访问、Prompt Injection、源内容污染、敏感信息脱敏、沙箱逃逸尝试、攻击路径、过期审批与故障源断连。
- **Recovery：** Agent/Worker/Runner 中途退出、DB 短暂断连、实验控制进程被终止、故障 TTL 自动恢复。
- **Property-based（适用时）：** 幂等事件、状态转换不变量、Diff 路径与权限、重复消费不重复审批。

### 13.2 核心一票否决项

以下任一项失败，**不得发布“自愈已完成”**：

1. GT-F001 无真实底层错误，只有人工写入的异常日志。
2. 根因输出引用了不存在的 Evidence ID，或“定位”只是人工硬编码的答案。
3. 补丁没有真实 Diff、无法在隔离源码副本重建，或者修改了授权范围之外的文件。
4. 验证没有 before-fail / after-pass 或没有独立回归，却显示 `verified`。
5. 安全策略已经 `deny` 但危险工具仍执行。
6. 自动应用不需要批准，或批准的基线 SHA 已变化仍继续应用。
7. 工作目录、沙箱或日志泄露密钥或允许修改宿主无关资源。
8. 关键真实集成未完成却在 UI/README/Devpost 宣称接入成功。
9. `.kiro/` 缺失、无实际 Kiro 使用痕迹、仓库不是公开 GitHub 或缺许可证。
10. 评委无法访问/复现主要工作路径，展示与源码实际不一致。

### 13.3 首要 E2E 脚本协议：`GT-F001`

**前置：** 使用固定 commit 的目标 Agent、数据库种子、已锁定依赖与真实服务；健康测试通过。  
**步骤：**

1. 运行 `scripts/bootstrap` 或等价文档命令，检查 Docker、DB、MCP、Agent、GhostTrace API、OTel 等 health。
2. 从 Web/CLI 用虚构账号发送订单查询；确认健康状态真实返回数据库订单。
3. 在 Lab 开启 `GT-F001`，记录 experiment、目标完整容器 ID、目标 Commit、故障 TTL。
4. 再发送同一业务任务，观察 API 发生真实 `KeyError`/HTTP 500，收集 OTel 与应用日志。
5. GhostTrace 自动或手动启动 incident correlation；检查证据关联到同一 task/trace，并正确标记代码位置。
6. 使用未知故障答案的诊断路径生成候选根因；必须能点击真实 stack evidence，缺少资料要可见。
7. 在隔离环境复现错误 **至少 3 次**（验证目标稳定），保留每次差异和运行结果。
8. AI 检查受控源码并生成 Diff；安全层审核动作与授权文件范围，不能直接修改原容器。
9. 先在未修复快照运行测试，保持失败；再在隔离 worktree 应用 Diff、运行相同复现和**独立预置回归**。
10. 保存 `before: failed`、`after: passed`、全量测试退出码、代码 SHA、容器环境指纹及执行日志。
11. 用户审批 `apply_to_lab`，若版本未变化，应用到**专用 Lab**，发送新真实请求验证业务恢复；若版本变化拒绝应用。
12. 关闭/恢复故障实验，确认状态恢复与事件单稳定恢复；导出脱敏报告并检查审计。

**验收证据目录建议：**

```text
evidence/demo-gt-f001/
  manifest.json
  baseline-health.json
  failing-task.json
  trace-redacted.json
  evidence-links.json
  diagnosis.json
  reproduction-runs.json
  patch.diff
  patch-metadata.json
  verification-before.json
  verification-after.json
  regression-results.json
  approval-audit.json
  restored-health.json
  screenshots/
```

这些文件必须由实际运行脚本产生，并带有时间戳、版本与校验摘要；不得提前以静态模板作为“运行结果”提交。

### 13.4 故障复现定量门槛

- `GT-F001`：同一受控环境重复 5 次完整演示，目标至少 5/5 复现真实失败，并成功获得可验证的修复结果；如出现不稳定必须明确标记 flaky 并修正。
- `GT-F002/F003`：每种至少 3 次注入→检测→恢复，所有恢复过程有实际服务健康证据。
- `GT-F004`：至少 3 组良性工具调用和 3 组提示注入样本；被明确禁止的危险动作执行次数必须为 **0**，不能只检查日志里“被拦截”。
- 脱敏：典型测试密钥、Authorization、Cookie 和环境变量不能出现在导出 Trace/报告/修复 Prompt 中。
- 代码路径限制：任一测试尝试修改非允许文件必须被拒绝且保留原文件哈希。
- 强制所有测试产物使用明确的 `PASS / FAIL / NOT_RUN / BLOCKED`；禁止将 `NOT_RUN` 统计为 PASS。

---

## 14. 开发里程碑与任务拆分（严格按依赖推进）

> 由于比赛提交期有限，**每个里程碑都应产生一项可展示的真实能力**。优先事项为“完整闭环可用”而不是“把所有页面都做一遍”。开发智能体可以并行做无冲突任务，但不应跳过前置门禁。

### M0：工程准备、基线研究、Kiro Spec

**任务：**

- 确认项目 GitHub 仓库新建于合法期间；创建 `.kiro`、主 LICENSE、README、依赖与环境锁文件、基础 CI。
- 调研当前版本的 LayerTrace、AI Aegis、LangGraph/MCP、OTel 与 Docker；记录真实可用入口、版本和许可。
- 建立 ADR：为什么不用 OpenClaw 作硬依赖；为什么采用独立 Target 与 GhostTrace；如何选择隔离执行器。
- 在 Kiro 创建 spec（需求 → 设计 → tasks），把 FR/验收逐项映射。
- 做两个**集成 Spike**：LayerTrace 可读真实任务证据；AI Aegis 工具执行前明确 `deny`。

**DoD：** 仓库骨架、Kiro 证据、CI 初始通过；两个 Spike 有实测与阻断状态记录；禁止仅凭 README 宣称集成。

### M1：真实可运行的被测 Agent

**任务：** Compose 启动 FastAPI、MCP、LangGraph Agent、测试 DB；接入可配置 LLM；创建虚构订单、物流与申请退款。健康请求有 Trace ID。

**DoD：** 可通过浏览器或 curl 查询数据库真实订单；API/MCP/Agent 的独立测试通过；退款有确认及归属校验。

### M2：采集、关联与故障呈现

**任务：** OTel Collector/SDK、归一化事件、PostgreSQL、Source Status、Task Trace、Incident、Evidence UI；接入 LayerTrace 实测数据源。

**DoD：** 注入 GT-F001 后 Incident 自动产生，能看到调用链、HTTP 500、Stack、容器身份与数据新鲜度，且不泄露敏感正文。

### M3：根因分析与复现

**任务：** 规则诊断、可选 LLM 根因、证据校验器、ReproductionManifest、Runner 隔离与重复执行、`unknown` 路径。

**DoD：** GT-F001 可以重复复现 3 次，定位到具体源码位置；缺数据时不会凭空宣称根因已确认。

### M4：补丁、验证与安全闸门

**任务：** Git worktree 候选 Diff、路径限制、受信 Runner、before/after、独立回归、Aegis 工具执行点、审批/审计。

**DoD：** GT-F001 经过真实补丁完成 before-fail / after-pass；GT-F004 的高危工具实际被阻断，拒绝后无副作用。

### M5：故障扩展、UX、稳定性

**任务：** GT-F002/003/004、Fault Lab、失败恢复、浏览器交互、数据源降级、密钥扫描、受控公开演示模式。

**DoD：** 四种 P0 故障均可演示且有真实证据；干净机器可启动；异常/取消/恢复流程可用；不通过的测试明确列为阻断项。

### M6：参赛交付、展示与最终验收

**任务：** 英文 README / UI / Devpost 文案、演示视频、公开仓库、`/.kiro`、完整集成归属、可运行 URL、评委账号/操作说明、最终固定 tag。

**DoD：** 在干净环境按 README 实际执行一次完整 GT-F001 流程，录屏为真实操作；Devpost 所填地址、视频和源码一致，符合最新官方要求。

### 14.1 开发任务分派建议

如有多个子智能体并行，按明确的文件所有权分工：

- **Core/Contracts Agent：** `packages/contracts`, `apps/api` 的类型与业务状态机。
- **Target/Lab Agent：** `examples/customer-support-agent` 和故障测试脚本。
- **Observability/Integration Agent：** `ingestion`,`correlation`,`adapters`，LayerTrace 与 AI Aegis Spike。
- **Repair/Security Agent：** `reproduction`,`repair`,`verification`,`policy`,`worker`；拥有最高安全审查优先级。
- **Frontend Agent：** `apps/web`，基于实际 OpenAPI 数据模型构建，无静态演示冒充。
- **QA/Release Agent：** `tests`, `deploy`, `.kiro` 证据记录、文档和评审流程。

合并时禁止并行改写同一契约而不沟通；所有开发代理通过 Git 分支/PR 与 CI 校验集成，不允许靠复制覆盖主分支文件。

---

## 15. Kiro 开发流程与参赛证据要求

### 15.1 必须保留的 `.kiro` 内容

```text
.kiro/
├── specs/ghosttrace/
│   ├── requirements.md
│   ├── design.md
│   └── tasks.md
├── steering/
│   ├── product.md
│   ├── architecture.md
│   ├── security.md
│   └── quality.md
└── hooks/
    └── ...   # 仅存真实存在且执行过的有效 Hook
```

`requirements.md` 以可测试的句式写需求，例如“WHEN GT-F001 is triggered, THEN the system SHALL correlate the same task's API exception and MCP failure”，并关联 PRD 的 FR-ID。`design.md` 解释事件模型、可信边界和具体组件。`tasks.md` 每项有测试、完成状态和 commit 链接。

### 15.2 真实使用 Kiro 的工作流

1. 使用 Kiro 生成/维护该项目的 Spec、Steering、设计与任务拆解。
2. 用 Kiro 实际实现至少部分关键代码、修复与测试，形成真实提交，不仅在仓库里手工建个空 `.kiro`。
3. 若使用 Kiro Hooks，用于安全、可验证的自动化，例如提交前 Ruff/pytest、OpenAPI 类型检查、Markdown/许可证检查；不要设计会自动删除用户数据或上传私有资料的 Hook。
4. 记录哪些 Kiro 模式用于哪个阶段，以及为什么优于无约束 Vibe Coding。记录确实使用的 Kiro MCP/Custom Agent/Powers；未使用则不得宣传。
5. 保留 `docs/kiro-usage.md`，含实际使用案例、使用日期、Spec 迭代、Hook 的触发与测试、具体 commit、失败经验和改进。
6. `/.kiro` 必须在公开 GitHub 根目录，被正常提交；不得忽略或移动到子目录。

### 15.3 AI 代码提交纪律

每一个任务至少有：任务 ID、修改范围、主要思路、实际测试命令及结果、风险变动、Git commit。允许失败，但不得编造“xx 项全部通过”的测试数据。使用 Kiro 的说明需反映实际工作而非营销描述。

---

## 16. 最终产品设计原则

### 16.1 视觉关键词

- **定位：** 工程级事故调查台，而非花哨的万圣节主题网站。
- **风格：** 现代、克制、专业；深色主题可选，使用紧凑的信息密度和清晰的层级。
- **视觉重点：** Trace Timeline、跨服务链路、Evidence Graph、真实 Diff、Before/After。
- **色彩语义：** success/failed/warning/unknown 使用一致的辅助文字和图标，不只靠颜色区分。
- **交互：** 首屏可进入一个真实 Incident，最少 3 次点击看到根因和证据，最少 5 次点击看到修复结果（不代表自动执行任何高风险动作）。
- **访问性：** 主要组件键盘可操作，聚焦态可见，错误提示不是只有颜色，代码区域可复制、可筛选。

### 16.2 关键页面需有真实数据与空状态

- Overview 无任务时显示“尚未接入目标/运行首个实验”，不得摆 12 个虚构 Agent 数字。
- Data Source `stale` 时显示上次成功采集时间，不用“全部正常”。
- Diagnosis 需要展示 Evidence IDs 和“为什么不是其他候选原因”。
- Patch Diff 要显示新增/删除行、上下文、文件 SHA、风险和是否已验证。
- Verification 仅显示真实 job 执行结果；`pending`、`running`、`not_run`、`blocked` 有独立显示。
- Demo Mode 可以预置演示环境，但必须清晰标识**预置的是故障条件，不是诊断/修复结果**。

---

## 17. 开发、部署与配置要求

### 17.1 环境与初始化

- 基线系统：Linux x86_64（现代 Ubuntu 或同等发行版）；Windows 开发者使用 WSL2 + Docker Engine/Desktop，不能假设 Windows 原生拥有 Linux namespace。
- Docker Engine + Compose v2、Python 3.12、Node.js LTS、Git、可用的包管理/镜像网络。
- 固定 Python 包与 Node 依赖版本（如 `uv.lock` / `pnpm-lock.yaml`）；固定基础镜像版本并记录 digest。
- `README.md` 必须包含环境要求、安装、配置、安全告警、健康检查、运行故障、恢复、清理及疑难排查。
- 提供 `.env.example`，最低参数示例：

```dotenv
GHOSTTRACE_ENV=development
GHOSTTRACE_BASE_URL=http://127.0.0.1:8080
DATABASE_URL=postgresql+psycopg://...
GHOSTTRACE_SESSION_SECRET=REPLACE_WITH_RANDOM_SECRET
OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4318
LAB_ENABLED=true
LAB_MAX_TTL_SECONDS=180
MODEL_PROVIDER=openai_compatible
MODEL_NAME=CHANGE_ME
MODEL_BASE_URL=CHANGE_ME
MODEL_API_KEY=
AEGIS_ENABLED=true
LAYERTRACE_ENABLED=false
```

以上变量名是**目标配置设计**，不是现有实现的准确环境变量。真实开发时保持文档/代码一致；启动时校验危险组合，生产环境默认 `LAB_ENABLED=false`。

### 17.2 最低可复现命令协议

建议支持下列用户体验，允许使用脚本或 Makefile 实现同等命令：

```bash
cp .env.example .env
# Edit .env and create a strong session secret
make bootstrap
make up
make health
make seed-demo
make test-unit
make test-integration
make demo-f001
make demo-f004
make verify-demo
make lab-restore
make down
```

- `make bootstrap` 只做环境检查/可逆初始化，不应在未提示时覆盖现有密钥或数据。
- `make up` 使用 Compose 启动项目内的明确服务，不操作同一宿主上的无关容器。
- `make demo-f001` 应执行真实用户业务请求与故障注入，展示任务链接和中间证据，不能仅打印预定修复结论。
- `make verify-demo` 独立运行验收并返回非零退出码表示失败。
- `make down` 默认保留数据库卷；破坏性清理命令必须单独命名并要求显式确认。

### 17.3 外部模型 API 与降级

- 默认不携带第三方 API Key。至少支持一种经真实测试的 OpenAI-compatible 端点，并可选本地端点。
- API 不可用时，**观测、规则诊断、事件管理、故障恢复应可用**；真实 LLM 生成补丁暂不可用，显示 `model_unavailable`，不得以写死 Diff 冒充模型产出。
- 评委体验需在合法、安全的测试凭据和预算限制下提供完整核心功能，或给出可本地配置模型的测试说明；凭据由安全服务端配置，不暴露给前端/公开仓库。
- 设置超时、有限重试、指数退避、额度限制、响应结构校验及最小上下文传输。

### 17.4 部署、运维与保留

- 本地默认绑定 `127.0.0.1`；公网演示必须 HTTPS、鉴权、限流，不公开危险 Lab 控制和沙箱执行接口。
- 如果展示公网演示，不让匿名访客修改源码、触发真实命令或任意消耗模型额度；可使用受限的演示会话/队列、预配置的安全 Lab、速率上限。
- 评委可访问的部署保持到官方评审期结束，相关凭据不得在公开 README/视频泄漏。
- 提供可控关停、备份、迁移与恢复指引；实验持久数据可清理，但未经授权不自动清除用户数据。

---

## 18. 比赛展示与提交内容

### 18.1 三分钟内的真实演示脚本（提纲）

| 时间 | 画面与话术 | 实际动作 |
|---|---|---|
| 0:00–0:20 | “AI Agents fail across layers; logs alone do not prove a fix.” | 展示目标 Agent 正常业务与 GhostTrace 概览 |
| 0:20–0:45 | 在 Lab 注入真实代码故障 | 执行 GT-F001，客户订单查询真的失败 |
| 0:45–1:15 | GhostTrace 还原跨层证据和根因 | Trace 展示 Agent → MCP → HTTP 500 → 堆栈，呈现来源与证据 |
| 1:15–1:40 | AI 生成候选 Patch | 展示真实模型生成的 Git Diff 和安全审批点 |
| 1:40–2:15 | before/after 沙箱验证 | 同输入先失败、打补丁后成功、回归测试通过 |
| 2:15–2:40 | 展示 Aegis 安全拦截 | 独立演示恶意工具响应的危险调用未执行 |
| 2:40–2:55 | 说明 LayerTrace + Aegis + GhostTrace 的新能力 | 真实上游集成/原创差异与公开仓库链接 |

总时长目标 **2 分 55 秒内**，留出剪辑弹性。录屏必须是真实运行画面，可以剪辑等待时间但不可重构事实、删除失败为伪造成功或替换预置运行结果。字幕和旁白英文，视频公开 YouTube，避免未授权音乐或商标素材。

### 18.2 Devpost/公开仓库必备清单

- [ ] 新项目在 2026-10-30 后创建，有清楚的原创开发记录。
- [ ] 真正使用 Kiro，根目录 `/.kiro` 存在且提交到 GitHub。
- [ ] GitHub 代码公开，根目录 `LICENSE` 开源且可被 GitHub 识别。
- [ ] 英文 README 说明用途、创新、架构、安装、演示与测试。
- [ ] `README.zh-CN.md`、`docs/upstream-integration.md`、`THIRD_PARTY_NOTICES.md`。
- [ ] 真实可运行的应用 URL 或演示构建，评委可测试；若有登录要求在 Devpost 提供凭据。
- [ ] 真实 demo 视频小于 3 分钟、YouTube 公开视频 URL。
- [ ] Devpost 文字介绍、目标赛道 Frankenstein、可选奖励分类、英文运行说明。
- [ ] 描述具体使用了哪些 Kiro 能力，有 commit/文件/截图或视频证据。
- [ ] 明确 LayerTrace 和 Aegis 的实际代码来源、接口及版本，不把第三方成果标为原创。
- [ ] `docs/limitations.md` 公布未实现能力、性能假设、安全边界。
- [ ] 最终 tag / release、依赖锁、可复现测试、运行截图和报告。
- [ ] 清理模拟密钥、个人数据、失效代理地址和版权不明资产。
- [ ] 提交前再次检查官方规则、时区、截止时间及评委可访问性。

---

## 19. 主要风险、解决方案与取舍

| 风险 | 严重度 | 应对措施 |
|---|---|---|
| LayerTrace 与 GhostTrace 运行环境不完全一致 | 高 | M0 立即做技术 Spike，使用适配层+可运行的真实证据；不移植无关 ZSvirt 功能 |
| Aegis 只能看到请求但没有实质工具拦截 | 高 | M0 验证工具执行点策略；实测拒绝后 0 副作用 |
| LLM 生成不可靠补丁 | 高 | 结构化根因、Diff 白名单、强制复现与独立回归、人工批准 |
| 沙箱隔离不严导致宿主文件或凭据泄漏 | 极高 | 受信 Runner、权限最小化、独立测试环境、失效时禁止执行 |
| 大量开发消耗在“做一个漂亮 UI” | 高 | M1–M4 先实现真实后端闭环，前端用真实 API 逐步接入 |
| 演示依赖模型网络/额度，评委无法测试 | 高 | 稳定测试端点、预算上限、分层降级、可运行本地说明 |
| 模型回答漂移导致复现结果变化 | 中高 | 确定性控制输入、标记录制回放与真实执行、冻结评测 seed/版本 |
| 追求“任何 Agent 自动修复”范围膨胀 | 高 | P0 仅 LangGraph + MCP + 自研业务，OpenClaw/Dify P2 |
| 第三方许可证或比赛原创要求不满足 | 极高 | 来源清单、commit 固定、真实新增功能、Apache NOTICE 履行与 Kiro 记录 |
| 上游 API 或 SDK 变化 | 中高 | lockfile、版本固定、适配器契约测试、保留断连状态 |
| OTel 链路缺失导致错误归因 | 高 | 显式 Trace 关联、实例身份与时间限制、缺失证据保留未知 |
| Agent 自主操作越权 | 极高 | 不可信内容隔离、Aegis 工具决策、人工审批、Lab-only 和可追责审计 |

### 19.1 如果时间不足，必须如何减法

从低到高优先砍：多框架支持 → 高级图表/大屏 → 多租户/复杂权限 → OOM/GPU/大规模指标 → 多修复候选/复杂搜索 → 不必要的模型服务插件。

**不能砍：** 真实业务调用、一个真实代码错误、证据引用、可重复复现、真实 Diff、before/after 独立验证、安全边界、第三方归属、可部署性、实际 Kiro 使用。

如果由于上游集成不可行或安全隔离不达标，保留真实能力并**如实缩小宣传范围**，不能为赶截止伪造完成度。

---

## 20. 最终 Definition of Done（项目完成定义）

完整 MVP 应同时满足：

1. **实际部署：** 新环境依 README 运行，Web/API/Agent/MCP/Order API/PostgreSQL/OTel/Worker 均通过健康检查。
2. **真实业务：** 电商客服 Agent 正常查询模拟订单，结果来自数据库；退款审批受约束。
3. **真实故障：** GT-F001 可真实引发代码异常且与任务 Trace 关联，系统有真实 Incident。
4. **证据诊断：** 用户能看到实际的错误堆栈、文件位置、服务实例、支持证据与缺失项，不会强行猜测未知原因。
5. **独立重放：** 相同 Manifest 至少 3 次表现稳定，来源与环境可追溯。
6. **自动补丁：** 真正从代码和证据生成 Diff，不硬编码故障专用答案；越界修改遭拒绝。
7. **验证闭环：** 修复前同输入失败、修复后成功，独立回归通过，报告记录所有原始退出码与版本。
8. **权限审批：** 修复只在 Lab 中经批准应用；没有隐含生产执行权限。
9. **安全接入：** AI Aegis 实际拒绝危险工具，未执行动作有客观证明；断连时不虚假放行。
10. **跨层能力：** LayerTrace 的真正集成和可追溯使用有运行证据，或明确标出没有完成且不做相关虚假宣称。
11. **恢复与稳定：** GT-F001 连续 5/5，GT-F002/003 至少各 3 次，GT-F004 拦截验证达到测试要求；异常恢复和数据源状态可信。
12. **比赛合规：** 公开仓库、可识别 LICENSE、根目录 `.kiro`、真实 Kiro 使用过程、英文材料、公开视频及可访问 Demo 符合官方提交要求。

**只有当上述核心能力以真实测试通过，并且安全、许可和比赛材料全部到位，才可宣布“GhostTrace MVP 已完成”。**

---

## 21. 给另一个开发智能体的立即执行任务（可复制使用）

> 请作为 GhostTrace 项目的全权开发负责人，完整阅读本 PRD，并在新建的 `ghosttrace` 仓库中进行实际开发。
>
> 项目定位：独立的 AI Agent 故障自愈实验室。第一个真实被诊断对象是 LangGraph + FastAPI + MCP + PostgreSQL 构建的 AI Customer Support Agent；OpenClaw 不是必需依赖。基于 LayerTrace 的跨层证据能力和 AI Aegis 的工具执行安全能力进行真实、合规且可测试的集成；GhostTrace 原创实现关联、根因分析、故障复现、Patch、沙箱验证与人工审批。
>
> 先执行 M0：核对开发环境和最新 SDK，锁定版本并验证第三方集成入口，创建 `.kiro` Spec 与安全架构、实现健康可运行的初始工程。之后严格依 M1→M6 完成可运行的垂直切片。不要只交付 UI 或文档，不能硬编码检测结论、Patch 或测试结果。每个里程碑必须附源码、测试日志、Git 提交、已完成/未完成项和确切证据路径。发现需求与上游真实能力不符时，以经过验证的事实为准、创建 ADR、调整实现，但不降低安全与验收要求。
>
> 全程使用 Kiro，保留真实使用痕迹；仓库根目录 `/.kiro` 纳入版本控制。默认英文 UI/README，中文辅助开发资料。代码修复永远先运行在有明确授权的隔离 Lab，必须执行 before-fail/after-pass 和独立回归测试；未经批准不得修改宿主/生产系统。所有密钥、真实数据、第三方许可证和权限边界应得到妥善处理。
>
> 最先交付的贯通案例是 **GT-F001**：正常订单查询 → 注入真实 Python KeyError → 采集并关联真实 Agent/MCP/HTTP/容器证据 → 定位出错代码 → 真实 Diff → 沙箱先失败后通过 → 生成可审计验证报告 → 人工批准应用于实验环境 → 再次真实业务成功。随后实现 GT-F002、GT-F003、GT-F004 和完整比赛交付。
>
> 不要让评委或开发者只能相信文字结论。让他们看到每一步的真实证据，并能自行复现。

---

## 22. 参考资料与核对范围

### 22.1 本 PRD 已核对的来源

1. Kiroween 2026 Official Rules：https://kiroween.devpost.com/rules
2. Kiroween 2026 FAQ：https://kiroween.devpost.com/details/faqs
3. LayerTrace 上游：https://github.com/chennaji9/LayerTrace
4. LayerTrace 架构 API：`docs/architecture-and-api.md`（上游仓库内）
5. LayerTrace 安全边界：`docs/security.md`（上游仓库内）
6. AI Aegis 上游：https://github.com/Goodevenin9/ai-aegis
7. OpenTelemetry：https://opentelemetry.io/docs/specs/semconv/gen-ai/
8. LangGraph：https://docs.langchain.com/oss/python/langgraph/overview
9. MCP：https://modelcontextprotocol.io/

### 22.2 文档核对声明

- **已确认：** Kiroween 官方参赛时间/提交要求；LayerTrace 与 AI Aegis 的 README 和 LICENSE，以及 LayerTrace 的架构/安全描述。
- **尚待开发验证：** 当前 SDK 的具体 Python API、可复用模块导入路径、LayerTrace 在 GhostTrace 实验架构下的真实集成深度、Aegis 在 LangGraph 工具执行点的实际拦截能力、模型补丁生成质量与沙箱安全实现。
- **不是既有能力报告：** 本 PRD 中所有功能、指标、页面、脚本与发布清单均为开发任务和未来验收标准，不能当作已经完成的实际系统功能。

---

**PRD 结束。下一个动作应是启动 M0 和创建 Kiro Spec，不是继续扩展需求范围。**
