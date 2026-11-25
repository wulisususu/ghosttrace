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

### 实现时的调整（2026-11-25，Kiro IDE）

| 项 | 原设计 | 实际实现 | 原因 |
|---|---|---|---|
| G1 | savepoint 包住写入 | 先读完整个上游快照（含所有分页和每个事故的诊断）再写；写入仍放在 `begin_nested()` 里 | 中途失败时根本没有写入发生，回滚范围更小；结果带 `stage`（status / incidents / tasks / diagnoses） |
| 并发 | 唯一索引 `uq_evidence_project_source_ref` + 迁移 | 写入前取事务级 advisory lock（`pg_advisory_xact_lock`，键 `GTLT`），锁内按 `source_ref` 判重 | 需求 3.3 允许二选一。不加迁移就不会和 B 的 `0005` 抢版本号；生产 `evidence` 表也不需要先做重复检查。测试：3 个并发会话只插入一次，去掉锁后该测试 3/3 失败 |
| G4 | `layertrace_live` 按 `PRD_STATE` 映射 | 读当前 base URL 对应的 `SourceStatus` 行：`stale`/`unavailable` 优先；否则最近一次调用的 `error_code` 为 `unavailable`/`permission_denied` 时显示 `disconnected`，其他错误显示 `degraded`；没有行时显示 `disconnected`（尚未同步）。`IntegrationStatus.status` 增加 `stale` | `record_source_error` 只把状态改成 `degraded`，单看 `state` 无法满足需求 4.1 的 `disconnected` |
| G6 | `errors(include_input=False)` | 同上，另外去掉 url 和 context，只留 `loc` 和 `type`，最多 10 条 | — |
| 分页 | 只有 `LAYERTRACE_MAX_PAGES` | 另加 `LAYERTRACE_PAGE_SIZE`（默认 50，上限 200 与 LayerTrace 一致） | 让验收能在真实 API 上用小页（10）实际翻页 |
| 来源标注 | — | 事故 `provenance` 按上游 `status.mode`：`replay` → `replayed`；任务仍取 `status_provenance` | `IncidentSummary` 没有 provenance 字段，原代码一律标成 `observed`，会把回放数据当成线上观测 |
| base URL | — | 带 userinfo 的 `LAYERTRACE_BASE_URL` 被拒绝（409 `layertrace_misconfigured`） | base URL 会作为来源标识显示在控制台（需求 6.2） |
| 提交时序 | — | 同步路由返回前显式 `commit()` | 见下方「范围外发现」 |

### 范围外发现（未修改，等负责人决定）

`get_session` 是请求作用域的 yield 依赖，FastAPI 0.162 在响应发出之后才执行其中的 `commit()`。因此客户端可能先收到 200，紧接着的读取却看不到刚写入的数据；如果提交失败，客户端已经被告知成功。D1 中同步路由因此出现两次误判，已在该路由内显式提交。其他写操作路由有同样的时序，修复方式（例如 `Depends(get_session, scope="function")` 或统一在路由内提交）影响面较大，不在 D 的范围内。

## 真实环境：两个阶段

**D1 预演（不碰实验主机）**：在 VPS `srv-01` 上，用 `scripts/layertrace_live/run_local.sh` 起两套服务。
- **LayerTrace**：从 `/opt/projects/ghosttrace/LayerTrace`（只读）复制到临时目录，独立 venv 执行 `pip install -e .`，依次运行 `layertrace migrate`、`layertrace serve` 和 worker，只监听 127.0.0.1，`MODE=replay`（`/api/v1/status` 报告 `replay`，GhostTrace 据此把事故标为 `replayed`）。数据库实测：pgserver 缺 `btree_gist`，改用 LayerTrace compose 固定的 `postgres:16.4-alpine3.20` 镜像容器，只发布在 127.0.0.1。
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
| 5 | 制造上游变化：新的场景事件；restore 第一个场景后等待自然恢复，replay 数据没有恢复事件时改用 LayerTrace 公开接口 `POST /incidents/{id}:acknowledge`（D1 实测：自然恢复不会发生） | 只导入变化的行，`state` 新值可见 |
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
