# GhostTrace（中文说明）

> 主 README 为英文：[README.md](README.md)。本文是面向开发者的中文摘要。

GhostTrace 是面向 AI Agent 系统的「证据驱动故障诊断、复现与经验证修复」实验室：把一次失败的用户任务变成带证据链的 Incident，先用确定性规则诊断（可选 LLM 辅助，但 LLM 结论必须通过证据校验器），在隔离 Lab 中复现，生成补丁，在沙箱中做 before/after 双轨验证，经人工审批后只应用到 Lab。

## 当前状态（2026-11-08）

- **已实现并测试（真实 PostgreSQL 16，无 Docker）：** 采集与脱敏、身份与因果关联、Incident 与工作流、规则诊断（LayerTrace R0–R4 + GhostTrace R10–R14）、LLM 假设校验、作业队列、审批、哈希链审计、API、中英双语控制台（默认英文，可切换中文）；Lab 主机容器探针接入（移植的 LayerTrace `vm_probe` ↔ 真实应用，Docker API 以录制响应替代）、未解析身份确认、OCSF 导出。后端 392 个测试、前端 23 个测试通过。
- **以模拟 Runner 验证流程：** 复现/验证/Lab 操作的状态机。模拟结果一律标 `SIMULATED`，永远不会成为 `verified`，也不能被批准。
- **NOT_RUN：** 真实 Docker 沙箱、靶场栈、沙箱逃逸测试、镜像构建（开发阶段不安装/不启动 Docker）。清单与验收命令见 [docs/plan/remote-lab-pending.md](docs/plan/remote-lab-pending.md)。
- **BLOCKED：** 真实 LLM（未配置模型端点）。
- 局限性：[docs/limitations.md](docs/limitations.md)。

## 上游沿用

- 关联与诊断引擎 **built on LayerTrace**（`2c50073`，逐文件移植到 `src/ghosttrace/_vendor/layertrace/`，上游测试在本仓库运行）。
- 工具执行安全 **integrates AI Aegis**（`ai-aegis==1.0.3` 依赖直调；审计哈希链与有界授权改写到 PostgreSQL）。
- 逐项台账与沿用比例：[docs/upstream-integration.md](docs/upstream-integration.md)（全树 63.4%，规则 §2.3 核心范围 72.2%，口径待规则负责人确认）。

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
| [docs/adr/](docs/adr/) | 架构决策记录 ADR-0001…0012 |
| [docs/plan/development-progress.md](docs/plan/development-progress.md) | 各里程碑进展与测试记录 |
| [docs/plan/final-delivery-report.zh-CN.md](docs/plan/final-delivery-report.zh-CN.md) | 最终交付与验收报告 |
| [docs/kiro-usage.md](docs/kiro-usage.md) | Kiro 使用记录（如实记录：`732bb2e` 及之前由 Claude Code 开发；2026-11-09 起使用 Kiro IDE） |
