# D2 实验主机验收：环境变更与回滚方案（按部署版本 `336aff8` 更新，待负责人授权）

> Kiro IDE。初版写于 2026-11-25，2026-11-26 按已部署版本更新。负责人要求：「D2 实验主机部署、修改 .env 和重启 API 前，提交具体操作及回滚方案，等待我的单独授权」。
> **未获授权前，下面任何一步都不执行。**本次只做了只读预检（下文「资源与配置检查」）。
> 工具都已随 `336aff8` 部署到主机的 `/opt/ghosttrace/scripts/layertrace_live/`：
> - `run_lab.sh`：主机操作和验收钩子；
> - `compose.rl04.yaml`：LayerTrace；
> - `acceptance.py`：步骤 0–8、证据、脱敏、`finalize`。
>
> D1 预演已在 VPS 上跑通步骤 0–9（`docs/evidence/rl04-2026-11-25/`），compose 也在 VPS 上试运行过（见文末）。

## 版本

- **GhostTrace**：使用已部署的 `336aff8`（功能代码 `8bd5777`），D2 **不再部署 GhostTrace 代码**。这个版本已包含 D 的 G1–G6 修复，同步路由也已在响应前提交（P0 spec）。
- **LayerTrace**：使用 `2c500731c4011d1a0d510856ae82956e54cec531`，从 VPS 上的只读镜像执行 `git archive` 导出，主机上没有 LayerTrace 源码。

## 资源与配置检查（只读，2026-11-26T04:23:37Z）

| 项 | 结果 | 门槛 |
|---|---|---|
| 内存 | available 2175 MiB（总 3811）；api 131 MiB、worker 68 MiB、postgres 175 MiB | ≥ 1.2 GiB，否则 BLOCKED |
| 磁盘 | 根分区可用 17 GiB（使用率 55%） | ≥ 5 GiB |
| 网段 | 现有 docker 网络 `bridge` 172.17.0.0/16、`ghosttrace_backend` 172.18.0.0/16；`172.30.250.0/28` 没有路由占用 | 不冲突 |
| 残留 | 没有 `layertrace-rl04` 容器，没有 `/opt/layertrace-rl04`，没有 `layertrace-control-plane` 镜像 | 无残留 |
| `.env` | 权限 0600，sha256 `b64509116477c79ff5e904d8a7e29dabb5de9cd7aaeff0f73e4d0fe69930de29`；只有 `LAYERTRACE_ENABLED` 一个 LayerTrace 键（当前 `False`）；`GHOSTTRACE_TOKENS` 中的 actor 有 admin、operator、approver、ingest、judge-viewer | 记录基准 |
| 验收用的 Python | `/opt/ghosttrace/.venv/bin/python`，httpx 0.28.1 | 可用 |
| stale 阈值 | `ghosttrace_stale_after_seconds` = 120 | 步骤 8 约需等 2–3 分钟 |
| 基础镜像 | `python:3.12.6-slim` 未缓存，构建时需要联网拉取（digest 已固定） | 拉取失败则记 BLOCKED |

执行前会再跑一次 `run_lab.sh preflight`，确认 0 个进行中实验、0 个未完成任务、8080 两条监听都在、`.env` 的 sha256 与上表一致。任何一项不满足就停止，不做任何改动。

## 环境变更（全部可恢复）

| 对象 | 变更 | 恢复 |
|---|---|---|
| `/opt/layertrace-rl04/`（新建，0700） | LayerTrace 源码；0600 的随机值：LayerTrace 令牌、备用令牌（用于错误令牌测试）、LayerTrace 数据库密码、GhostTrace 临时 operator 令牌；`rl04.env`（0600） | `run_lab.sh down` 整体删除 |
| 镜像 `layertrace-control-plane:rl04` | 用 LayerTrace 自己的 `deploy/Dockerfile.control-plane` 构建 | `down` 删除 |
| compose 项目 `layertrace-rl04` | postgres、migrate、control-plane、worker、prometheus-stub；网络 `172.30.250.0/28`（control-plane 固定为 `.10`）；数据卷 `rl04-pg`；**不发布任何端口**；内存上限 256、384、384、64 MiB | `down -v` |
| `/opt/ghosttrace/.env`（第一阶段 `gt-env tokens`） | 先备份为 `.env.rl04-backup`（保持 0600），sha256 存到 `/opt/layertrace-rl04/env.sha256`；`GHOSTTRACE_TOKENS` 末尾追加 `rl04-operator:viewer\|operator:<随机>` | `gt-env-restore`：用备份覆盖，并核对 sha256 等于上表的值 |
| `/opt/ghosttrace/.env`（第二阶段 `gt-env full`） | 在备份基础上：`LAYERTRACE_ENABLED=true`、`LAYERTRACE_BASE_URL=http://layertrace-rl04:8000`、`LAYERTRACE_TOKEN=<LayerTrace 令牌>`、`LAYERTRACE_PAGE_SIZE=10`，并保留临时 operator 令牌 | 同上 |
| GhostTrace api、worker | 每次改 `.env` 后，带 override 执行 `up -d api worker`（镜像不变，不 `--build`），复核 `/health/ready` 和 8080 两条监听；第二阶段之后把 `ghosttrace-api-1` 接入 `layertrace-rl04_rl04` 网络 | 恢复 `.env` 后同样重建一次；网络连接会随重建断开，`down` 也会主动断开 |

整个过程 api 共重建 3 次（tokens、full、restore），每次都有几秒不可用，靶场遥测由客户端缓冲后重发。runner 不重启。

## 操作步骤

| # | 操作 | 判定 |
|---|---|---|
| 0 | `run_lab.sh preflight` | 空闲、监听、`.env` sha256 一致 |
| 1 | VPS：`git -C LayerTrace archive 2c50073` 拷到主机；`run_lab.sh prepare src.tar`；记录归档 sha256 | 目录和 0600 文件就位 |
| 2 | `run_lab.sh build` | 镜像构建成功 |
| 3 | `run_lab.sh up` | `http://172.30.250.10:8000/healthz` 返回 200，`mode=replay` |
| 4 | `run_lab.sh gt-env tokens` | api 和 worker 重建，8080 两条监听都在 |
| 5 | `acceptance.py step0` | `layertrace_live = not_configured` |
| 6 | `run_lab.sh gt-env full`（含 `link`） | 同第 4 步；api 已接入 rl04 网络 |
| 7 | `/opt/ghosttrace/.venv/bin/python scripts/layertrace_live/acceptance.py run`：GhostTrace `http://127.0.0.1:8080`，LayerTrace `http://172.30.250.10:8000`，`--page-size 10`，钩子为 `run_lab.sh lt-stop / lt-start / lt-start-alt / gt-sql` | 步骤 1–8 全部 PASS（同步、逐字段映射、重复同步、上游变化、错误令牌、断线、stale 后恢复） |
| 8 | `run_lab.sh check-426` | allow-list 之外的地址得到 426，之后恢复原配置 |
| 9 | `run_lab.sh gt-env-restore`；`run_lab.sh down`；`acceptance.py finalize`（扫描令牌并写 SHA256SUMS） | `.env` sha256 等于基准；没有 rl04 残留；api healthy，8080 两条监听都在；审计链 ok |

预计约 20–25 分钟。证据写到 `docs/evidence/rl04-<日期>/d2-lab/`，格式与 D1 相同，提交前过 `secret_scan`。

## 留在生产库里的痕迹（如实说明，不删除）

- `evidence` 表多出若干 `layertrace_incident` 和 `layertrace_task` 行，provenance 为 `replayed`，source_type 为 `recorded_response_replay`。它们只是被引用的证据，不会生成 GhostTrace 的原生事故。
- `source_statuses` 多出一行 `layertrace / http://layertrace-rl04:8000`；`audit_events` 多出 `layertrace.sync` 记录。
- 审计链只追加，按要求不篡改历史。`.env` 恢复后，`layertrace_live` 显示 `not_configured`，上述行不会再更新。

## 回滚方案

任何一步失败，或者 api 重建后 8080 少了一条监听，都按下面顺序处理，然后停止并报告：

1. `run_lab.sh gt-env-restore`：用备份覆盖 `.env`，核对 sha256，带 override 重建 api 和 worker，复核 `/health/ready` 和 8080 两条监听。
2. `run_lab.sh down`：断开网络，执行 `docker compose -p layertrace-rl04 down -v`，删除镜像和 `/opt/layertrace-rl04`。
3. 核对：
   - `docker ps -a` 和 `docker network ls` 中都没有 rl04；
   - `.env` 的 sha256 等于 `b6450911…de29`；
   - runner 在线；
   - 进行中实验为 0；
   - 审计链 ok。
4. 如果 `gt-env-restore` 本身失败（例如备份丢失），停止一切操作并报告，不手工编辑 `.env`。还有一份兜底：部署前的数据库备份 `ghosttrace-predeploy-20261126T034400Z.dump`，以及镜像 `ghosttrace:rollback-e0605a4`。D2 不改数据库结构，正常情况下用不到它们。

## 需要负责人决定的事项

1. **是否授权执行上述 D2**（第 0–9 步）。
2. **验收后是否保留 LayerTrace 接入。** 默认不保留：恢复 `.env`，删除 LayerTrace 的全部资源。

## 判定

只有第 7 步的步骤 1–8 和第 8 步的 426 核对都在主机上通过，RL-04 才改为 PASS；部分通过记为 PARTIAL，并列出通过了哪些项（需求 7.1）。

## VPS 上的 compose 试运行（2026-11-25，不涉及实验主机）

用同一个 `compose.rl04.yaml` 在 VPS 上起了一次 LayerTrace（项目名 `rl04-dry`，没有 GhostTrace）：

- 构建 37 秒，镜像 314 MB；`/healthz` 返回 `{"status":"ok","mode":"replay"}`；带令牌访问 `/api/v1/status` 得到 200；replay 场景返回 202，之后有 32 个任务；
- allow-list 内的地址得到 200；allow-list 收窄为网关 `/32` 后，同一个地址得到 426；
- 换令牌后旧令牌得到 401；`stop control-plane` 后连接被拒绝；
- `down -v` 后网络、数据卷和镜像都已删除。
