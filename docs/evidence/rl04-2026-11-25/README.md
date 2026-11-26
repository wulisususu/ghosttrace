# RL-04 LayerTrace 在线适配器验收证据（2026-11-25）

> Kiro IDE 会话，工作包 D。本目录目前只有 **D1 预演**（VPS `srv-01`，不涉及实验主机）。
> D1 是真实进程，但不是部署版本的控制面，按设计只算预演证据，**不能**作为 RL-04 PASS 的依据。
> RL-04 在 `docs/plan/remote-lab-pending.md` 中仍为 NOT_RUN，等待 D2（实验主机，需负责人单独授权）。

## D1 环境（`d1-rehearsal/`）

| 组件 | 实际运行方式 |
|---|---|
| LayerTrace | 只读镜像 `2c500731c4011d1a0d510856ae82956e54cec531`（无本地改动）复制到临时目录，独立 venv（Python 3.12，fastapi 0.115.0、pydantic 2.9.2），`layertrace serve` 加 `python -m apps.control_plane.worker` 两个进程，`MODE=replay`，只监听 127.0.0.1:58000 |
| LayerTrace 数据库 | LayerTrace 自己 `deploy/compose.yaml` 固定的 `postgres:16.4-alpine3.20@sha256:5660c2cb…` 容器，只发布在 127.0.0.1。pgserver 缺少 `btree_gist` 扩展，LayerTrace 迁移需要它，所以没用 pgserver |
| Prometheus | 本地桩，`/api/v1/alerts` 返回空列表（与上游 `cold_smoke.py` 的做法相同） |
| GhostTrace | 本分支工作区（`221bc68` 加未提交的 G1–G6 修复，即随后提交的代码），`GHOSTTRACE_ENV=production`，uvicorn API 加 `ghosttrace-worker`，独立 pgserver 集群（仅 unix socket），`LAYERTRACE_PAGE_SIZE=10` |
| 种子数据 | LayerTrace 自带的 replay 场景 `story-host-pressure`（第 1 步）和 `story-oom`（第 5 步），经 `POST /api/v1/scenarios/{name}:run {"mode":"replay"}` 写入。事实来源全部是 `replayed`，GhostTrace 侧对应 `provenance=replayed`、`source_type=recorded_response_replay`，没有当作线上观测数据 |
| 令牌 | 运行时随机生成，只存在于 0600 文件；证据写入前替换为 `***`，`finalize` 再扫描一遍（令牌、会话密钥、数据库密码均未出现，URL 无 userinfo） |

驱动脚本：`scripts/layertrace_live/run_local.sh`（环境）和 `scripts/layertrace_live/acceptance.py`（步骤 0–8 与 `finalize`）。

## D1 结果：步骤 0–9 全部 PASS

| # | 步骤 | 结果 | 关键数据 |
|---|---|---|---|
| 0 | 未配置 LayerTrace | PASS | `layertrace_live = not_configured` |
| 1 | 启动与种子 | PASS | `/healthz` 200，`mode=replay`；上游 1 个事故、32 个任务 |
| 2 | 第一次同步 | PASS | `ok=true`，`imported=33`，`seen={incidents:1, tasks:32}`；任务按每页 10 条翻了 4 页；状态 `connected` |
| 3 | 映射核对 | PASS | 33/33 条逐字段一致，见 `mapping.md`（20 个字段，含 provenance、source_type、时间范围、top_candidate） |
| 4 | 第二次同步 | PASS | `imported=0`，证据行数 33 不变，上游两次快照之间无变化 |
| 5 | 上游变化 | PASS | 新场景加 1 个事故；事故 `9eebe53a` 状态 open→acknowledged，诊断 revision 仍为 1（G5 的情形）；1 个任务变为 `interrupted`。`imported=3`，正好等于新增或变化的 3 项；旧观察保留（append-only），变化后再次映射 35/35 一致 |
| 6 | 错误令牌 | PASS | LayerTrace 换成另一个令牌重启后同步返回 `ok=false, error=permission_denied, stage=status`，来源 `error_code=permission_denied`，状态 `disconnected`，无写入；换回令牌后恢复；所有响应中都没有令牌 |
| 7 | 停掉控制面 | PASS | `ok=false, error=unavailable`，状态 `disconnected`，证据行数不变 |
| 8 | 超过 stale 阈值后恢复 | PASS | 停机约 135 秒后 GhostTrace worker 的 staleness sweep 把来源标为 `stale`（18:48:06Z）；重启 LayerTrace 后同步 `ok=true`，状态 `connected`，记录 1 段 `data_gaps` |
| 9 | 清理 | PASS | 见 `cleanup.md`：进程 0、端口 0、容器 0、状态目录已删除 |

时间线见 `timeline.jsonl`，每一步的请求与响应见 `steps/`，上游原始响应见 `layertrace-raw/`，文件校验和见 `SHA256SUMS`。

## D1 中发现并修复的问题

- **同步响应先于提交返回**：`get_session` 是请求作用域的 yield 依赖，FastAPI 0.162 在响应发出之后才执行它的 `commit()`。第一次预演中，同步刚返回 `imported=33`，紧接着读取 `/integrations` 仍看不到来源状态（步骤 2），恢复后仍显示 `stale`（步骤 8）。修复：同步路由在返回前显式提交。其他写操作路由存在同样的时序，不在本工作包范围内，没有改动，记在 `.kiro/specs/layertrace-live-acceptance/design.md` 的「范围外发现」中，等负责人决定。
- **步骤 5 无法等到自然恢复**：replay 场景不含恢复事件，LayerTrace 不会自行把事故改为 resolved（第一次预演在 restore 后等了 300 秒，最终预演等了 120 秒，都没有变化）。改为调用 LayerTrace 自己的公开接口 `POST /incidents/{id}:acknowledge`，产生真实的上游状态变化。设计里写的「60 秒门禁后 resolved」在 replay 数据上不可行，已在 design.md 中更正。
- **事故来源标注**：LayerTrace 的 `IncidentSummary` 没有 provenance 字段。原代码把所有事故都标成 `observed`。现在按上游 `status.mode` 标注：`replay` 模式标为 `replayed`。

## D1 没有覆盖的内容（如实列出）

- **426 明文门禁**：D1 走 loopback，LayerTrace 总是允许，所以 `PLAINTEXT_CLIENT_CIDRS` 没有被真实检验。留到 D2 的预检。
- **同步中途断线（G1）和非 JSON 响应（G2）**：只在契约测试中覆盖（mock transport，真实 PostgreSQL），没有在真实进程上制造。
- **并发同步不重复（3.3）**：只在契约测试中覆盖（真实 PostgreSQL，3 个并发会话；去掉 advisory lock 后该测试 3/3 失败）。
- **部署形态**：D1 不是容器部署，也不是实验主机上的 GhostTrace 控制面。
