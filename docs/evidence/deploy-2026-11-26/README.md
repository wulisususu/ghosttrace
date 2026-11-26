# 正式部署证据（2026-11-26，实验主机，负责人授权）

> Kiro IDE 会话。部署脚本 `/tmp/gt-lab-deploy.sh`：任何一项关键检查失败都会立即停止，不做自动回滚。全部原始输出在主机 `/var/lib/ghosttrace-evidence/deploy-20261126T034400Z/`，本目录是它的完整拷贝（`deploy.log` 是逐步记录）。

## 版本

| 项 | 值 |
|---|---|
| 部署版本 | `main` = `336aff8590dd876aff7f6ae07b7dfe0f951dc202` |
| 功能代码版本 | `8bd5777`。脚本已核对：两者在 `src`、`apps`、`examples`、`deploy`、`pyproject.toml`、`uv.lock`、`alembic.ini`、`rules`、`policies` 下没有差异 |
| 部署前 | 检出 `e0605a4`（`pre-head.txt`），镜像 `sha256:e05478c8…`，alembic `0004` |
| 部署后 | 检出 `336aff8`（detached），api 和 worker 镜像 `sha256:c0986299…`（`post-images.txt`），alembic `0005` |
| 回滚镜像 | `ghosttrace:rollback-e0605a4` = `e05478c8…`（部署前检查时已打标签） |

## 步骤与结果（03:44:00Z – 03:45:13Z，全部 PASS）

| # | 检查 | 结果 |
|---|---|---|
| 1 | 空闲 | 进行中实验 0，未完成任务 0，未完成 lab apply 0；检出无本地改动 |
| 1 | 部署前审计链 | `verify` ok，共 2088 行 |
| 1 | 记录快照 | 3065 行：实验、补丁、审批、lab apply、验证、复现、诊断、任务、事故转换的逐行 md5，事故的状态字段，审计 seq ≤ 2088 的 `row_hash` |
| 2 | 备份 | `/var/backups/ghosttrace/ghosttrace-predeploy-20261126T034400Z.dump`，22,173,484 字节，0600；SHA-256 `028fc992206e998a8b8ce4eb05e9ddf317230dc79beb57a5d498ac113493a488`；`pg_restore --list` 可读（190 行目录） |
| 3 | 检出与 runner venv | `git checkout --detach 336aff8`；`uv sync --frozen --no-dev`：检查了 54 个包，没有安装或删除任何包 |
| 4 | 控制面 | 按 runbook 单机流程执行 `docker compose --env-file .env -f deploy/compose.yaml -f /etc/ghosttrace/compose.override.yaml up -d --build api worker` |
| 4 | 迁移 | `migrate` 退出码 0；`alembic_version` = `0005`；`ck_incidents_incident_workflow` 包含 `contained` |
| 4 | API | 容器 healthy；`/health/live` 200；`/health/ready` 200（database ok、schema ok） |
| 4 | 8080 监听 | `127.0.0.1:8080` 和 `172.31.42.216:8080` 两条都在 |
| 4 | Worker | 运行中；部署后日志里没有 ERROR 或 Traceback |
| 5 | Runner | `systemctl restart`，状态 active。重新登记依次为 enroll-challenge 201、register 201、heartbeat 200（`runner.log`）；`lab-runner-1` online，执行器 docker，重启后有新心跳 |
| 6 | 靶场到控制面 | 在 `ghosttrace-lab-support-agent-1` 容器内访问 `http://172.31.42.216:8080/health/live`，返回 200 |
| 6 | 靶场遥测 | 新 api 启动（03:44:52Z）后已收到 `otel:order-api` 的事件（`telemetry-after.txt`） |
| 6 | 公网 | `https://gt.wulisu.top/health/live` 200，`https://gt.wulisu.top/` 200 |
| 7 | 部署后审计链 | `verify` ok，共 2089 行。新增的一行是 seq 2089 `runner:lab-runner-1` `runner.register`，即 runner 重启后的重新登记（`audit-new.txt`） |
| 7 | 原有记录 | 3065 行快照全部不变，没有缺失或改动（`snapshot-missing-or-changed.txt` 为空） |

## A 的 dry-run 报告（`reconcile-dry-run.json`）

调用的是 API 的 `GET /api/v1/reconciliation/incidents` 背后同一个函数 `build_plan`，在 api 容器里执行。事务的第一条语句是 `SET TRANSACTION READ ONLY`，最后回滚；执行前后审计 seq 都是 2089，没有写入。

- 生成时间 2026-11-26T03:47:35Z；`plan_digest` = `sha256:b3a17d4c4b1de47954440344d73bab6d0be6153b3f8106ad29e4587695127902`；文件 SHA-256 `77518ad3…9429ea3`。
- 计数：resolved 2，cancelled 6，跳过 2，补丁回到 proposed 1。

| 事故 | workflow | 分类 | 建议 | 依据（摘要） |
|---|---|---|---|---|
| `f1007871` `b2eb821a` `e7b0272b` `efb8e465` `84e566cd` `5534448e` | awaiting_approval / patch_proposed | RH | cancelled | 恢复门禁在 `fb2fdb0` 之前的规则下，凭 `/health` 成功通过，这不是业务恢复的证据；故障已由经过验证和签名的恢复移除 |
| `55f78d69` | awaiting_approval | RB | resolved | 业务已恢复，但不是本事故的补丁所致：恢复时没有 lab apply，也没有其他实验在运行（natural） |
| `cba93b58` | awaiting_approval | RB | resolved | 业务已恢复，发生在另一次运行期间（other_run）：事故 `0d32…` 的补丁 `95ac12d7` 的 lab apply `a9a3f225` |
| `dec2d775` `f50ae267` | patch_proposed / awaiting_approval | 跳过 | 不变 | 需要人工判断：部分告警的恢复证据是 `other`，详见下文 |
| 补丁 `9181ed7b`（事故 `cba93b58`） | approved_for_lab | — | proposed | 它的审批全部已 revoked |

**与第一阶段审计的差别（如实说明）**：审计时 RB 有 4 个（`dec2d775`、`f50ae267`、`cba93b58`、`55f78d69`）。这次计划只把其中 2 个归为 RB。`dec2d775` 和 `f50ae267` 各有若干告警被同一个事件 `1c8ae048`（2026-11-23T09:59:43Z）关闭，而这个事件的恢复证据被归为 `other`，不是该告警自己操作的业务成功。具体有两种情况：

- `dec2d775` 有 2 条告警失败的是 `tool:get_order`，却被一次 `tool:track_shipping` 事件关闭。这正是 ADR-0017 修订（2026-11-24）修掉的子告警连带关闭。
- 两个事故各还有 1–2 条 `track_shipping` 告警（`dec2d775` 的 `ccb85be0`，`f50ae267` 的 `bbd2fa32` 和 `2aba1854`）被同一事件关闭，`recovery_evidence` 的分类结果是 `other`，不是 `business`。具体原因要查这个事件的记录才能确定，本次没有查。

按 A 的规则，只要有不是 business 的证据就跳过并报告，所以这两个事故维持原状。第一阶段审计只统计了关闭事件的操作名，没有逐条核对证据类型，因此当时把它们计为 RB。负责人当时同意的是「RB 4 个协调为 resolved」。实际执行前，需要负责人确认按这份计划只处理 2 个，还是先核查 `1c8ae048`。

**实际协调尚未执行**：`POST /api/v1/reconciliation/incidents:apply` 需要负责人另行授权，并携带上面这个 `plan_digest`。如果记录在此期间发生变化，apply 会因 digest 不符而拒绝执行。
