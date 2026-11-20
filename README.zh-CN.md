# GhostTrace（中文说明）

> 主 README 为英文：[README.md](README.md)。本文是面向开发者的中文摘要。

GhostTrace 是面向 AI Agent 系统的「证据驱动故障诊断、复现与经验证修复」实验室：把一次失败的用户任务变成带证据链的 Incident，先用确定性规则诊断（可选 LLM 辅助，但 LLM 结论必须通过证据校验器），在隔离 Lab 中复现，生成补丁，在沙箱中做 before/after 双轨验证，经人工审批后只应用到 Lab。

## 当前状态（2026-11-09）

逐项真机结果以 [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md) 为准，本节只做摘要。

- **CI（真实 PostgreSQL 16，无 Docker）：** 采集与脱敏、身份与因果关联、Incident 与工作流、规则诊断（LayerTrace R0–R4 + GhostTrace R10–R14）、LLM 假设校验、作业队列、审批、apply-to-lab 与 Fault Lab 两个 Saga、哈希链审计、API、中英双语控制台；容器探针接入（Docker API 以录制响应替代）、未解析身份确认、OCSF 导出。`2aa2a83` 上后端 482 个、前端 23 个测试通过。模拟 Runner 的结果一律标 `SIMULATED`，不会成为 `verified`。
- **真机 Lab 主机（AWS EC2 一台，控制面与 rootless Lab 同机，偏离 ADR-0007）：**
  - PASS：RL-01、02、03、07、08、09、10、11、13、14。包括镜像与栈、rootless Runner、节点身份登记、只读根、沙箱逃逸测试；Agent 接真实模型 `deepseek-flash`。
    - RL-07：GT-F004 跑了 3 轮真实注入/恢复，export 执行 0 次；GT-F002、GT-F003 各 3/3 PASS（2026-11-12），恢复由 Runner 对 Lab 的实际检查判定；TTL 到期自动恢复也已验证。
    - RL-13：成功路径 PASS；失败路径（2026-11-12，经所有者审批的回滚演练）：`health_verified` 失败 → 上传证据 → 自动重新部署基线并确认健康 → saga `rolled_back`，补丁 `failed`。
  - PARTIAL：
    - RL-06：GT-F001 完整闭环跑通 1 次（人工复核补丁，`verified=true`，`business_recovered`，事故 `resolved`）；GT-F001 5/5 尚未完成。
    - RL-15：AI 修复。2026-11-13 第 2 轮：LLM 生成的补丁一次通过真实验证，经人工审批后应用到 Lab，`business_recovered`，事故 `resolved`（共 1 次）。这些运行中 LLM 诊断都没有输出，诊断实际来自规则。RCA 修正（分支 `fix/llm-rca-empty-output`，尚未合并到 `main`）后，2026-11-20 的 5 次真实 GT-F001 试验中有 4 次给出通过验证的根因，修正容器路径问题后的第二批 5 次全部通过；LLM 诊断尚未驱动过一次经审批并应用的补丁。
  - NOT_RUN：RL-04（LayerTrace 在线适配器）、RL-05（Aegis sidecar 容器）、RL-12（真实 Docker 上的探针）；GT-F006（Fault Lab 仍拒绝启动）。
- 局限性：[docs/limitations.md](docs/limitations.md)。

## 上游沿用

- 关联与诊断引擎 **built on LayerTrace**（`2c50073`，逐文件移植到 `src/ghosttrace/_vendor/layertrace/`，上游测试在本仓库运行）。
- 工具执行安全 **integrates AI Aegis**（`ai-aegis==1.0.3` 依赖直调；审计哈希链与有界授权改写到 PostgreSQL）。
- 逐项台账与沿用比例：[docs/upstream-integration.md](docs/upstream-integration.md)（`2aa2a83`：全树 60.1%，规则 §2.3 核心范围 68.0%，口径待规则负责人确认）。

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
| [docs/adr/](docs/adr/) | 架构决策记录 ADR-0001…0016 |
| [docs/plan/development-progress.md](docs/plan/development-progress.md) | 各里程碑进展与测试记录 |
| [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md) | 真机 Lab 验收清单与结果（唯一事实来源） |
| [docs/plan/final-delivery-report.zh-CN.md](docs/plan/final-delivery-report.zh-CN.md) | 2026-11-08 交付报告（无 Docker 阶段的快照） |
| [docs/kiro-usage.md](docs/kiro-usage.md) | Kiro 使用记录（全部开发与提交均由 Kiro IDE 完成） |
