# RL-04 D2：LayerTrace 在线适配器的实验主机验收（2026-11-26，负责人授权）

> Kiro IDE。按 `.kiro/specs/layertrace-live-acceptance/d2-plan.md` 的 `336aff8` 版执行。脚本见 `d2_run.sh`：任一步失败就按回滚方案处理并停止，本次没有触发。原始目录在实验主机 `/var/lib/ghosttrace-evidence/rl04-d2-20261126T060932Z/`，本目录是它的拷贝。
> 证据文件：
> - `d2.log`：全过程；
> - `preflight.txt`；
> - `operations.log`：run_lab 的操作记录；
> - `d2-lab/`：`acceptance.py` 的逐步请求与响应、LayerTrace 原始响应、映射核对、时间线、清理记录和 `SHA256SUMS`。

## 环境

| 项 | 值 |
|---|---|
| GhostTrace | 已部署的 `336aff8`（功能代码 `8bd5777`）。本次没有部署代码，只临时修改 `.env` 并重建 api 和 worker，始终带着 `/etc/ghosttrace/compose.override.yaml` |
| LayerTrace | `2c500731c4011d1a0d510856ae82956e54cec531`，从 VPS 只读镜像 `git archive` 导出（镜像无本地改动），归档 sha256 `127f7e08c47f49df899aaf6d72ecda7894cddde1df9e54c9b6a29891b38f0802`。用 LayerTrace 自己的 Dockerfile 构建，26 秒 |
| 部署形态 | compose 项目 `layertrace-rl04`：postgres、migrate、control-plane、worker、prometheus-stub。网络 `172.30.250.0/28`，不发布端口。`MODE=replay`，`/healthz` 返回 `{"status":"ok","mode":"replay"}` |
| 连接方式 | GhostTrace api 容器接入 rl04 网络，通过 `http://layertrace-rl04:8000` 访问 LayerTrace，`LAYERTRACE_PAGE_SIZE=10` |
| 预检（06:09:32Z） | 进行中实验 0，未完成任务 0；8080 两条监听都在；`.env` sha256 与方案基准一致；可用内存 2192 MiB；磁盘可用 17 GiB |
| 配置备份 | `.env` → `.env.rl04-backup`。修改前的完整 sha256：`b64509116477c79ff5e904d8a7e29dabb5de9cd7aaeff0f73e4d0fe69930de29` |
| 种子数据 | LayerTrace 自带的 replay 场景（`story-host-pressure`、`story-oom`）。导入 GhostTrace 后标记为 `replayed` / `recorded_response_replay`，不当作线上观测 |

## 结果：步骤 0–9 全部 PASS，426 门禁 PASS

| # | 步骤 | 结果 |
|---|---|---|
| 0 | 未配置 | `layertrace_live = not_configured`（只加了临时 operator 令牌，还没有接入 LayerTrace） |
| 1 | 种子 | 1 个事故、32 个任务 |
| 2 | 第一次同步 | `ok=true`、`imported=33`，每页 10 条翻页；状态 `connected` |
| 3 | 映射 | 33 条全部与上游原始响应逐字段一致（20 个字段，`d2-lab/mapping.md`） |
| 4 | 重复同步 | `imported=0`，证据行数仍为 33 |
| 5 | 上游变化 | 新场景带来 1 个新事故；事故 `2073db2f` 状态 open→acknowledged，revision 不变；1 个任务变为 interrupted。`imported=3`，正好等于这 3 项。变化后再做一次映射，35/35 一致，旧的观察记录保留 |
| 6 | 错误令牌 | `ok=false, permission_denied`，状态 `disconnected`，没有写入；换回正确令牌后恢复；所有响应里都没有令牌 |
| 7 | 停掉控制面 | `ok=false, unavailable`，状态 `disconnected`，没有写入 |
| 8 | 超过 stale 阈值后恢复 | 断线约 2 分钟后（06:14:56Z），worker 的 sweep 把来源标为 `stale`；重启后同步 `ok=true`，状态 `connected`，记录 1 段 `data_gaps` |
| 426 | 明文门禁 | allow-list 只放网关 `172.30.250.1/32` 时，从 `172.30.250.14` 发出的请求得到 HTTP 426；之后恢复原配置 |
| 9 | 清理 | 见下表 |

时间：06:10:28Z – 06:15:37Z（步骤 0 至 finalize）。`finalize` 扫描了 22 个文件，没有发现令牌、数据库密码或带 userinfo 的 URL。对 `d2.log` 等其他文件也逐一检查过，同样没有命中。

## 恢复原配置（`d2-lab/cleanup.md`）

| 检查 | 结果 |
|---|---|
| `.env` sha256 | `b64509116477c79ff5e904d8a7e29dabb5de9cd7aaeff0f73e4d0fe69930de29`，与修改前一致 |
| GhostTrace | `layertrace_enabled = False`；`/health/ready` 200；8080 两条监听（`127.0.0.1` 和 `172.31.42.216`）都在 |
| runner | active |
| 残留 | layertrace-rl04 容器 0，rl04 网络 0，layertrace-control-plane 镜像 0，`/opt/layertrace-rl04` 已删除 |
| 审计链 | ok，2109 行 |

## 留在生产库里的痕迹（按方案保留，不删除）

- `evidence` 表多出的 `layertrace_incident` 和 `layertrace_task` 行，provenance 都是 `replayed`；
- `source_statuses` 里的 `layertrace` 一行；
- 审计里的 `layertrace.sync` 记录（审计 seq 从 2102 增加到 2109）。

## 判定

需求 2–6 都在实验主机已部署的控制面上通过：同步、逐字段映射、分页、重复同步、上游变化、错误令牌、断线、stale 后恢复，以及证据脱敏。426 门禁核对也通过。按需求 7.1 和负责人授权，**RL-04 改为 PASS**。
