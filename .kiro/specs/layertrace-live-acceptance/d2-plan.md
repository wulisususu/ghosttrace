# D2 实验主机验收：操作与回滚方案（待负责人授权）

> Kiro IDE，2026-11-25。负责人要求：「D2 实验主机部署、修改 .env 和重启 API 前，提交具体操作及回滚方案，等待我的单独授权」。
> 本文件就是这份方案。**未获授权前，下面任何一步都不执行。**只读预检（第 0 步）也等授权后与正式操作一起做。
> 工具：`scripts/layertrace_live/run_lab.sh`（主机操作）、`compose.rl04.yaml`（LayerTrace）、`acceptance.py`（步骤 0–8 与证据）。
> D1 预演已在 VPS 上用同一个 `acceptance.py` 跑通步骤 0–9（`docs/evidence/rl04-2026-11-25/`）。

## 需要负责人决定的事项

1. **部署哪个版本。** D 的代码要先上实验主机。主机当前是 `e0605a4`。可选：
   - (a) A、B、C、D 都合并进 `main` 后部署 `main`。这次部署会执行 B 的迁移 `0005_incident_contained`，因此需要 B 的迁移授权同时到位；
   - (b) 只部署 D 合并后的 `main`（A、B、C 尚未合并时）。D 没有迁移。
   部署本身按 runbook 单机流程执行（`up -d --build api worker` 加 override，复核 8080 两条监听），前提是 0 个进行中的实验、0 个未完成任务，并记录部署后的提交号。
2. **验收后是否保留 LayerTrace 接入。** 默认不保留：恢复 `.env`（`LAYERTRACE_ENABLED` 回到原值），删除 LayerTrace 全部资源。

## VPS 上的 compose 试运行（2026-11-25，不涉及实验主机）

用同一个 `compose.rl04.yaml` 在 VPS 上起了一次 LayerTrace（项目名 `rl04-dry`，没有 GhostTrace），结果：
- 构建 37 秒，镜像 314 MB；`/healthz` 返回 `{"status":"ok","mode":"replay"}`；带令牌读 `/api/v1/status` 得到 200；
- replay 场景 `story-host-pressure` 返回 202，之后能读到 32 个任务；
- 426 门禁：网段内的地址在默认 allow-list（`/28`）下得到 200；allow-list 收窄为网关 `/32` 后，同一个地址得到 426；
- 换令牌后旧令牌得到 401；`stop control-plane` 后连接被拒绝；
- 运行中的容器内存：worker 58 MiB、postgres 35 MiB、prometheus-stub 13 MiB（当时控制面已停止）；
- `down -v` 后网络、数据卷、镜像都已删除。

## 前置条件（任何一项不满足：停止，记 BLOCKED，不做任何改动）

- `run_lab.sh preflight` 输出：进行中实验 0、未完成任务 0；`available` 内存 ≥ 1.2 GiB（2026-11-25 只读查看为 2.1 GiB）；根分区可用 ≥ 5 GiB（当时 20 GiB）；8080 两条监听都在；不存在 `layertrace-rl04` 项目和 `/opt/layertrace-rl04`。
- 记录 `.env` 的 sha256，作为恢复时的比对基准。

## 操作步骤

| # | 操作 | 改动内容 | 预计影响 |
|---|---|---|---|
| 1 | `git archive 2c50073` 从 VPS 只读镜像导出 LayerTrace 源码，拷到主机，`run_lab.sh prepare src.tar` | 新建 `/opt/layertrace-rl04`（0700）：源码、0600 的令牌和数据库密码 | 无 |
| 2 | `run_lab.sh build` | 用 LayerTrace 自己的 `deploy/Dockerfile.control-plane` 构建 `layertrace-control-plane:rl04` | 构建期间 CPU 占用升高；VPS 试构建 37 秒，镜像 314 MB（主机 2 vCPU，预计更慢） |
| 3 | `run_lab.sh up` | 新 compose 项目 `layertrace-rl04`：postgres、migrate、control-plane、worker、prometheus-stub；独立网络 `172.30.250.0/28`；**不发布任何端口**；内存上限合计约 1.1 GiB | GhostTrace 不受影响 |
| 4 | `run_lab.sh gt-env tokens` | 备份 `.env` → `.env.rl04-backup`；只给 `GHOSTTRACE_TOKENS` 追加临时的 `rl04-operator:viewer|operator`；按 runbook 重建 api 和 worker，复核 8080 两条监听 | api 重启约数秒 |
| 5 | `acceptance.py step0` | 只读：`layertrace_live = not_configured` | 无 |
| 6 | `run_lab.sh gt-env full` | 在备份基础上再写 `LAYERTRACE_ENABLED=true`、`LAYERTRACE_BASE_URL=http://layertrace-rl04:8000`、`LAYERTRACE_TOKEN`、`LAYERTRACE_PAGE_SIZE=10`；重建 api 和 worker；把 api 容器接入 `rl04` 网络 | api 重启约数秒 |
| 7 | `/opt/ghosttrace/.venv/bin/python scripts/layertrace_live/acceptance.py run`（步骤 1–8）：GhostTrace `http://127.0.0.1:8080`，LayerTrace `http://172.30.250.10:8000`，令牌文件都在 `/opt/layertrace-rl04/`，钩子为 `run_lab.sh lt-stop / lt-start / lt-start-alt / gt-sql`，`--page-size 10` | 步骤 6–8 只重启 LayerTrace 的控制面；GhostTrace 侧只有 `layertrace.sync` 审计记录和 `layertrace_*` 证据行 | 约 10 分钟，其中步骤 8 要等约 2–3 分钟让来源变成 stale |
| 8 | `run_lab.sh check-426` | 控制面临时只放行网关地址 `172.30.250.1/32`，用 LayerTrace 镜像从 `172.30.250.14` 请求，必须得到 426，然后恢复原配置 | 只影响 LayerTrace |
| 9 | 清理：`run_lab.sh gt-env-restore`（sha256 必须和第 0 步一致，之后重建 api、worker 并复核 8080），`run_lab.sh down`（断开网络，删除 compose 项目、数据卷、镜像和 `/opt/layertrace-rl04`），`acceptance.py finalize` | 恢复到操作前 | api 重启约数秒 |

证据写到 `docs/evidence/rl04-<日期>/d2-lab/`，格式与 D1 相同，提交前过 `secret_scan`。

## 留在生产库里的痕迹（如实说明）

- `evidence` 表会多出若干 `layertrace_incident` / `layertrace_task` 行。它们是被引用的证据，不是 GhostTrace 原生事故，来源标注为 `replayed` / `recorded_response_replay`。
- `source_statuses` 会多出一行 `layertrace / http://layertrace-rl04:8000`，`audit_events` 会多出 `layertrace.sync` 记录。
- 这些记录**不删除**：审计链只追加，按负责人「不篡改历史证据」的要求保留。`.env` 恢复后 `layertrace_live` 显示 `not_configured`，这些行不会再被更新。

## 回滚方案

任何一步失败，或者 api 重建后 8080 少了一条监听，都按下面顺序回滚，然后停止并报告：

1. `run_lab.sh gt-env-restore`：用备份覆盖 `.env`，比对 sha256，按 runbook 重建 api 和 worker，复核 `/health/ready` 和 8080 两条监听。
2. `run_lab.sh down`：断开 api 与 `rl04` 网络（api 重建后本来就会断开），`docker compose -p layertrace-rl04 down -v`，删除镜像和 `/opt/layertrace-rl04`。
3. 核对：`docker ps -a` 中没有 `layertrace-rl04` 容器；`docker network ls` 中没有 `layertrace-rl04_rl04`；`.env` 的 sha256 与第 0 步一致；runner 在线；进行中实验仍为 0。
4. 如果 `gt-env-restore` 本身失败（例如备份文件丢失）：停止一切操作并报告，不手工编辑 `.env`。

## 风险

- **内存**：主机 3.8 GiB，GhostTrace 已占用约 1.7 GiB。LayerTrace 各容器都设了内存上限；如果 `available` 低于 1.2 GiB，就不启动。
- **重启 api**：一共重建 3 次（第 4、6、9 步）。每次都按 runbook 带 override 并复核 8080 两条监听，避免重演 11-22 的遥测绑定事故。
- **构建需要联网**：基础镜像固定 digest，Python 依赖由 LayerTrace 的 pyproject 固定版本。如果主机拉取失败，记 BLOCKED，不改用其他来源。
- **判定**：只有步骤 1–8 和 426 核对全部在主机上通过，RL-04 才改为 PASS；部分通过记 PARTIAL 并列出通过项（需求 7.1）。
