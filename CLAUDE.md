# GhostTrace — 开发智能体须知

本仓库是 GhostTrace（AI Agent 故障诊断与自愈实验室）。需求基线是根目录的 `GhostTrace_PRD_v1.0_2026-11-08.md`。

**开始任何工作前，必须遵守完整项目规则：** @docs/project-rules.zh-CN.md

最关键的几条（详见规则文档）：

- `ai-aegis/` 与 `LayerTrace/` 是**只读参考上游**，不修改、不提交进本仓库；读 git 信息需要 `git -c safe.directory='*'`。
- 核心机制与算法**必须直接使用上游真实代码**（依赖直调 / 逐文件移植 / 移植改写 / 服务集成），只借思路不算；上游已有的能力不得重写。口径约为 70% 沿用、30% 原创。
- 每个核心模块文件头声明 `Provenance` 与上游来源；沿用台账在 `docs/upstream-integration.md`。
- 后端先行：GT-F001 闭环通过 API/CLI 真实跑通之前不写前端。
- 不造假、fail closed、Agent 不能批准自己的行动、未经用户同意不做任何外部副作用（推送、公网部署、付费 API）。
- 未经用户明确要求不执行 `git init` / `git commit`，从不推送。
