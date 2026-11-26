# 步骤 9：清理记录（D1，VPS）

- 开始：2026-11-25T18:48:37Z；`run_local.sh down` 退出码 0
- 残留进程（LayerTrace serve/worker、GhostTrace api/worker、Prometheus stub）：0
- 残留监听端口（58000/58091/59090/55434）：0
- LayerTrace PostgreSQL 容器 `rl04-lt-pg`：剩余 0 个
- 状态目录 `var/rl04`（令牌、数据库、日志）：removed
- 结束：2026-11-25T18:48:39Z

D1 不涉及实验主机，没有 `.env` 需要恢复。
