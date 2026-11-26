# Implementation Plan — RL-04 LayerTrace 在线适配器真实验收

> `[x]` 表示已完成并附证据，`[ ]` 表示未完成。分支 `feat/layertrace-live-acceptance`，从 `main` 的 `d4eb06a` 切出。
> 本分支可以独立开发。实验主机上的操作必须和 A、B、C 的主机操作错开，串行进行。

- [x] 0. 代码调研（2026-11-25，Kiro IDE）：适配器的现状和 G1–G6 缺陷见 requirements.md；上游镜像 `2c500731` 与 vendored 契约一致
- [x] 1. D1 预演环境（VPS，不碰实验主机）：用独立 venv 启动 LayerTrace，实测种子方式（replay 或 cold_smoke 式）和 426 门禁
  - 种子：replay 场景在 `MODE=replay` 下可用（`story-host-pressure`、`story-oom`），采用 replay，不用合成事实
  - pgserver 缺 `btree_gist`，LayerTrace 数据库改用其 compose 固定的 postgres 镜像
  - 426 门禁：D1 走 loopback 无法检验；在 VPS 上用 `compose.rl04.yaml` 试运行时验证（allow-list 外 426，内 200）
  - _Requirements: 1_
- [x] 2. 修复 G1–G6 并解决并发去重：契约测试补齐（16 个，真实 PostgreSQL）；并发改用 advisory lock，无迁移（见 design.md「实现时的调整」）
  - _Requirements: 2.3, 3.2, 3.3, 4.3, 4.4, 5.2, 6.3_
- [x] 3. 编写 `scripts/layertrace_live/` 的预演与验收脚本：`acceptance.py`（步骤 0–8、证据、脱敏、`finalize`）、`run_local.sh`（D1）、`run_lab.sh` 加 `compose.rl04.yaml`（D2）
  - _Requirements: 6.1, 6.2_
- [x] 4. 在 D1 上完整跑验收表的步骤 0–9，结果只作为预演证据：0–9 全部 PASS，`docs/evidence/rl04-2026-11-25/`
  - D1 中发现：同步响应先于提交返回（已在同步路由内修复；其他路由记为范围外发现）；replay 数据不会自然恢复（步骤 5 改用 acknowledge）
  - _Requirements: 2–5_
- [x] 5. 本地全量检查（VPS：ruff、mypy、ledger、secret scan、web、pytest 761 passed）；推送 `b67025c`；远端 CI 45680937025 PASS；2026-11-26 合并进 `integration/2026-11-26`（在 A、B、C 之后，无冲突），集成 CI 45738680851 通过。同步路由的显式提交已被 P0 spec `transaction-commit-before-response` 的函数作用域会话取代
- [x] 6. D2 实验主机验收（负责人授权，2026-11-26 06:09–06:15Z，按 `d2-plan.md` 的 `336aff8` 版执行）：预检通过；`.env` 先备份并记录 sha256；带 compose override；步骤 0–9 和 426 门禁全部 PASS；恢复原配置（`.env` sha256 一致，`layertrace_enabled=False`，没有 rl04 残留），审计链 ok；`docs/evidence/rl04-2026-11-26-d2/`
  - _Requirements: 1–6_
- [x] 7. 判定 RL-04：**PASS**（负责人授权：「全部满足验收标准后，允许将 RL-04 改为 PASS」）；已同步 `remote-lab-pending.md`、README（中英文）、limitations、`ghosttrace` tasks 4.5 和 35
  - _Requirements: 7.1_
