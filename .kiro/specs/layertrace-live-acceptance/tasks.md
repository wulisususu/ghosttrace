# Implementation Plan — RL-04 LayerTrace 在线适配器真实验收

> `[x]` 表示已完成并附证据，`[ ]` 表示未完成。分支 `feat/layertrace-live-acceptance`，从 `main` 的 `d4eb06a` 切出。
> 本分支可以独立开发。实验主机上的操作必须和 A、B、C 的主机操作错开，串行进行。

- [x] 0. 代码调研（2026-11-25，Kiro IDE）：适配器的现状和 G1–G6 缺陷见 requirements.md；上游镜像 `2c500731` 与 vendored 契约一致
- [ ] 1. D1 预演环境（VPS，不碰实验主机）：用独立 venv 启动 LayerTrace，实测种子方式（replay 或 cold_smoke 式）和 426 门禁
  - _Requirements: 1_
- [ ] 2. 修复 G1–G6 并解决并发去重：完成迁移，补齐契约测试
  - _Requirements: 2.3, 3.2, 3.3, 4.3, 4.4, 5.2, 6.3_
- [ ] 3. 编写 `scripts/layertrace_live/` 的预演与验收脚本：每一步自动记录请求、响应和时间，写入证据前先做脱敏
  - _Requirements: 6.1, 6.2_
- [ ] 4. 在 D1 上完整跑验收表的步骤 0–9，结果只作为预演证据
  - _Requirements: 2–5_
- [ ] 5. 本地全量检查；推送分支；跑远端 CI；申请合并
- [ ] 6. D2 实验主机验收（需负责人授权）：确认空闲；部署合并后的 main；检查资源；启动 `layertrace-rl04`；备份 `.env` 后再修改；跑步骤 0–9；清理并核对 sha256
  - _Requirements: 1–6_
- [ ] 7. 判定 RL-04：全部通过记 PASS，部分通过记 PARTIAL 并列明哪些通过；同步 `remote-lab-pending.md`、README、limitations、`ghosttrace` tasks 4.5 和 35
  - _Requirements: 7.1_
