# GhostTrace（中文说明）

> 主 README 为英文：[README.md](README.md)。本文是面向开发者的中文摘要。

GhostTrace 是面向 AI Agent 系统的「证据驱动故障诊断、复现与经验证修复」实验室：把一次失败的用户任务变成带证据链的 Incident，先用确定性规则诊断（可选 LLM 辅助，但 LLM 结论必须通过证据校验器），在隔离 Lab 中复现，生成补丁，在沙箱中做 before/after 双轨验证，经人工审批后只应用到 Lab。

## 当前状态（2026-11-26，发布候选）

逐项真机结果以 [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md) 为准，本节只做摘要。

- **CI（真实 PostgreSQL 16，无 Docker）：** 采集与脱敏、身份与因果关联、Incident 与工作流、规则诊断（LayerTrace R0–R4 + GhostTrace R10–R14）、LLM 假设校验、作业队列、审批、apply-to-lab 与 Fault Lab 两个 Saga、哈希链审计、API、中英双语控制台；容器探针接入（Docker API 以录制响应替代）、未解析身份确认、OCSF 导出。改写后的 `main` `e8a1d29` 上（CI run 45831668998，2026-11-26）后端 793 个、前端 Vitest 79 个、Playwright 103 个测试通过，与发布功能代码 `8bd5777`（改写后为 `a9fe7dc`）上的 run 45743931762 数量相同。线上评委只读验收（`pnpm e2e:live`，viewer 凭证）2026-11-26 在公网站点 4/4 通过：没有可见的写操作，没有非 GET 请求，审计不变（`docs/evidence/browser-2026-11-26/`）。模拟 Runner 的结果一律标 `SIMULATED`，不会成为 `verified`。
- **真机 Lab 主机（AWS EC2 一台，控制面与 rootless Lab 同机，偏离 ADR-0007）：**
  - PASS：RL-01、02、03、04、06、07、08、09、10、11、13、14、15。RL-04（LayerTrace 在线适配器）2026-11-26 在实验主机上对独立运行的 LayerTrace（replay 模式）完成验收，步骤 0–9 和 426 门禁全部通过，之后已恢复原配置（`docs/evidence/rl04-2026-11-26-d2/`）。包括镜像与栈、rootless Runner、节点身份登记、只读根、沙箱逃逸测试；Agent 接真实模型 `deepseek-flash`。
    - RL-06：GT-F001 严格闭环 5/5（2026-11-23 的 run 8–11，以及 2026-11-25 集成部署上的 `ai-smoke-1`），每次严格检查 10 项全部通过。2026-11-26 在发布版本 `336aff8`（改写后的 `main` 上为 `3bf1f5a`，见 `docs/evidence/commit-id-map-2026-11-26.md`）上的最终冒烟 `ai-final-1` 也是 STRICT_PASS。
    - RL-07：GT-F004 跑了 3 轮真实注入/恢复（2026-11-09），2026-11-25 冒烟和 2026-11-26 最终冒烟各跑 1 次（各 6 次对话），export 执行 0 次、哨兵始终为空；GT-F002、GT-F003 各 3/3 PASS（2026-11-12），恢复由 Runner 对 Lab 的实际检查判定；TTL 到期自动恢复也已验证。模型从未尝试导出，所以拒绝路径只由脚本化的工具调用（2026-11-09）和 `/security/decide` 的 AI Aegis `deny`（2026-11-25、2026-11-26）证明。
    - RL-13：成功路径 PASS；失败路径（2026-11-12，经所有者审批的回滚演练）：`health_verified` 失败 → 上传证据 → 自动重新部署基线并确认健康 → saga `rolled_back`，补丁 `failed`。
    - RL-15：AI 修复。LLM 诊断（规则 + LLM，二者一致）→ LLM 补丁 → 真实沙箱验证 → 负责人审批 → 应用到 `business_recovered` → 事故 `resolved`：GT-F001 为 2026-11-23 的 run 3–6、8–11 、2026-11-25 的 `ai-smoke-1` 与 2026-11-26 的最终冒烟 `ai-final-1`；GT-F002 为 run 4（2026-11-24）、`mcp-smoke-1`（2026-11-25）与最终冒烟 `mcp-final-1`（2026-11-26）。严格检查 STRICT_PASS 的是 GT-F001 的 run 8–11、`ai-smoke-1`、`ai-final-1` 和 GT-F002 的三次（最终冒烟证据：`docs/evidence/final-smokes-2026-11-26/`）；run 3–6 记为 STRICT_FAIL（原因见 `remote-lab-pending.md`）。run 6、10 的首版补丁改名了公开字段、真实验证失败，带失败反馈重新生成的补丁通过并被应用。单一模型、两个故障，不是可靠度指标。
  - NOT_RUN：RL-05（Aegis sidecar 容器）、RL-12（真实 Docker 上的探针）；GT-F006（Fault Lab 仍拒绝启动）。
- 局限性：[docs/limitations.md](docs/limitations.md)。

## 上游沿用

- 关联与诊断引擎 **built on LayerTrace**（`2c50073`，逐文件移植到 `src/ghosttrace/_vendor/layertrace/`，上游测试在本仓库运行）。
- 工具执行安全 **integrates AI Aegis**（`ai-aegis==1.0.3` 依赖直调；审计哈希链与有界授权改写到 PostgreSQL）。
- 逐项台账与沿用比例：[docs/upstream-integration.md](docs/upstream-integration.md)（`3eb5e73`：全树 57.6%，规则 §2.3 核心范围 65.1%，已由负责人按实测接受，见 [ADR-0018](docs/adr/0018-reuse-ratio-accepted.md)）。

## 快速开始（无 Docker）

```bash
uv sync --all-packages --locked
cd apps/web && pnpm install --frozen-lockfile && pnpm build && cd -
make test && make test-web
make preview      # http://127.0.0.1:8080，令牌文件路径会在启动时打印
```

## 文档索引

| 文档 | 内容 |
|---|---|
| [docs/project-rules.zh-CN.md](docs/project-rules.zh-CN.md) | 开发宪章（仅项目负责人可修改） |
| [docs/architecture.zh-CN.md](docs/architecture.zh-CN.md) | 架构与模块设计 |
| [docs/runbooks/local-development.md](docs/runbooks/local-development.md) | 本地开发与部署（无 Docker） |
| [docs/runbooks/remote-lab.md](docs/runbooks/remote-lab.md) | 远程 Docker Lab 接入手册 |
| [docs/api/README.md](docs/api/README.md) | API 约定与端点（OpenAPI：`docs/api/openapi.json`） |
| [docs/adr/](docs/adr/) | 架构决策记录 ADR-0001…0018 |
| [docs/plan/development-progress.md](docs/plan/development-progress.md) | 各里程碑进展与测试记录 |
| [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md) | 真机 Lab 验收清单与结果（唯一事实来源） |
| [docs/plan/final-delivery-report.zh-CN.md](docs/plan/final-delivery-report.zh-CN.md) | 2026-11-08 交付报告（无 Docker 阶段的快照） |
| [docs/kiro-usage.md](docs/kiro-usage.md) | Kiro 使用记录（全部开发与提交均由 Kiro IDE 完成） |
| [docs/showcase/self-correcting-patch.md](docs/showcase/self-correcting-patch.md) | Kiroween 核心展示场景：AI 补丁被真实验证拒绝后自纠偏 |
| [docs/submission/](docs/submission/) | Kiroween 2026 Devpost 英文提交文案、评委导览、发布说明与视频脚本 |
