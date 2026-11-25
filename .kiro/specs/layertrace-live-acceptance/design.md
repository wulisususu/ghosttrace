# Design — RL-04 LayerTrace 在线适配器真实验收

## 代码修复（GhostTrace 自有代码，vendored 保持不动）

| 缺口 | 修改 |
|---|---|
| G1 | `importer.sync_snapshot`：把 `diagnoses()` 循环放进 try。出现任何 `LayerTraceError` 都回滚本轮写入（用 savepoint，`session.begin_nested()`），返回 `ok=false` 和 `stage: "diagnoses"`，并调用 `record_source_error`。 |
| G2 | `client._get`：捕获 `ValueError`/`JSONDecodeError`，记为 `contract_violation`。 |
| G3 | `client.incidents(cursor=)`、`client.tasks(cursor=)`；importer 跟随 `next_cursor` 翻页，最多 `LAYERTRACE_MAX_PAGES`（默认 10）页。达到上限时在结果里标 `truncated: true`，不静默丢弃。 |
| G4 | `integrations_status`：`layertrace_live` 读 `SourceStatus(source_type="layertrace")`，按 `PRD_STATE` 映射。`last_probe()` 只作为补充细节。 |
| G5 | 事故的 `source_ref` 加上 state：`layertrace:incident:{id}:rev:{rev}:state:{state}`。仍然只追加，旧行保留，表示历史观察。 |
| G6 | `_validate`：错误信息改用 `exc.errors(include_input=False)`，只保留 `loc` 和 `type`。 |
| 并发 | 迁移加唯一索引 `uq_evidence_project_source_ref`，冲突时跳过（`ON CONFLICT DO NOTHING`）。迁移前先只读检查有没有重复。 |

契约测试补充以下场景：connection refused、5xx、非 JSON 响应、`diagnoses` 中途失败时回滚、多页、state 变化后重新导入、并发不产生重复、状态在进程重启后保持。

## 真实环境：两个阶段

**D1 预演（不碰实验主机）**：在 VPS `srv-01` 上，用 `scripts/layertrace_live/run_local.sh` 起两套服务。
- **LayerTrace**：从 `/opt/projects/ghosttrace/LayerTrace`（只读）复制到临时目录，独立 venv 执行 `pip install -e .`，数据库用 pgserver 或本机 PostgreSQL 16，依次运行 `layertrace migrate`、`layertrace serve` 和 worker，只监听 127.0.0.1。
- **GhostTrace**：`main` 加本分支，用 `e2e_server` 或 `dev_preview` 的方式启动，配置 `LAYERTRACE_*`。
- **步骤**：按下表全部跑一遍，用来修正 D2 的脚本并发现新问题。
- **定性**：这是真实进程，但不是部署版本的控制面，所以只算 PARTIAL 的证据，不能作为 RL-04 PASS 的依据。

**D2 验收（实验主机，需负责人授权，串行执行）**：
- **LayerTrace 部署**：用上游 `deploy/compose.yaml`，起独立的 compose 项目 `layertrace-rl04`，只启动 postgres、migrate、control-plane 和 worker，Prometheus 用 cold_smoke 的 stub。
  - 运行在宿主 rootful Docker 上，与 GhostTrace 控制面同机，但网络、数据库和令牌都独立。
  - 监听 `<内网 IP>:8000`；`PLAINTEXT_CLIENT_CIDRS` 设为 GhostTrace api 容器所在网段。
- **GhostTrace 配置**：在 `/opt/ghosttrace/.env` 增加 `LAYERTRACE_ENABLED`、`LAYERTRACE_BASE_URL`、`LAYERTRACE_TOKEN`。改之前备份并记录 sha256，然后按 runbook 带 override 重建 api 和 worker，确认 8080 端口两条监听都在。
- **收尾**：验收结束后停掉并删除 `layertrace-rl04`，GhostTrace 恢复 `LAYERTRACE_ENABLED=false`（或按负责人决定保留），再核对 `.env` 的 sha256 与备份一致。

## 验收步骤（D1、D2 相同；每一步都存请求、响应和时间）

| # | 步骤 | 判定 |
|---|---|---|
| 0 | GhostTrace 未配置 LayerTrace | `layertrace_live = not_configured` |
| 1 | 启动 LayerTrace，健康检查 `/healthz` 返回 200；跑种子场景，worker 完成投影 | LayerTrace `/api/v1/incidents` 和 `/tasks` 非空 |
| 2 | 第一次同步 | `ok=true`，`imported>0`，状态为 `connected` |
| 3 | 映射核对 | 每条 Evidence 与 LayerTrace 原始响应逐字段一致（需求 2.2） |
| 4 | 第二次同步 | `imported=0`，Evidence 行数不变 |
| 5 | 制造上游变化：新的场景事件，以及事故经 60 s 门禁后 resolved | 只导入变化的行，`state` 新值可见 |
| 6 | 换错误令牌同步 | `permission_denied`，令牌不出现在任何输出中 |
| 7 | 停掉 LayerTrace 控制面后同步 | `ok=false unavailable`，状态 `disconnected`，没有写入 |
| 8 | 等待超过 stale 阈值，重启 LayerTrace 再同步 | `ok=true`、`connected`，`data_gaps` 有记录 |
| 9 | 清理 | compose 项目已删除，`.env` 已恢复（sha256 一致），GhostTrace 健康 |

种子数据先尝试 replay 场景（`POST /api/v1/scenarios/{name}:run {"mode":"replay"}`）。要在 D1 实测两点：prod 模式是否允许 replay；fixture 名称是否可用。如果不可用，就改用 cold_smoke 式的公开 API 合成事实，并在证据和 Evidence 中如实标注为合成数据。

## 为什么不采用其他方案

- **只在 CI 里跑**：CI 能证明代码路径，但证明不了部署版本的控制面能连上一个独立实例；RL-04 写的就是"against a running LayerTrace control plane"。
- **直接在实验主机上跑、不做预演**：实验主机资源有限（2 vCPU、3.8 GiB），而且是串行执行的共享资源。先在 VPS 上预演可以减少主机操作的次数和时长。
- **把 LayerTrace 的事故导成 GhostTrace 原生事故**：会跳过 GhostTrace 自己的证据链。保持现有设计，只导入为被引用的证据。

## 风险

- **资源**：LayerTrace 的 postgres 加两个 Python 进程大约占几百 MB。执行前查看 `free` 和 `df`；内存不够就停止，并报告 BLOCKED。
- **控制面重启**：沿用 runbook 的 override 流程，重启后复核 8080 端口的两条监听，避免重演 11-22 的遥测绑定事故。
- **426 TLS 门禁**：在 D1 中确认 `PLAINTEXT_CLIENT_CIDRS` 的写法。
- **上游依赖与 Python 版本**：LayerTrace 依赖锁定在它自己的 pyproject 中，使用独立 venv，不影响 GhostTrace 的 `uv.lock`。
