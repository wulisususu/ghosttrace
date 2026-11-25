# 远程 Docker Lab 接入手册

> 状态：2026-11-09 已按本手册在一台 AWS EC2 上完成首次部署（控制面与 rootless Lab 同机，偏离 ADR-0007）。
> 逐项结果见 [`docs/plan/remote-lab-pending.md`](../plan/remote-lab-pending.md)：多数步骤 PASS，GT-F001 5/5、RL-13 失败路径、GT-F002/F003、探针（§5a）、sidecar 仍为 PARTIAL/NOT_RUN。
> 真机部署中发现的要点见 §9。
> 每一步的验收命令与状态登记在 [`docs/plan/remote-lab-pending.md`](../plan/remote-lab-pending.md)，执行后逐项改为 PASS/FAIL 并附实际输出。

## 1. 拓扑

```text
控制面主机（GhostTrace）                     专用 Lab 主机（只做实验）
┌──────────────────────────────┐           ┌─────────────────────────────────────────────┐
│ deploy/compose.yaml          │  HTTPS    │ ghosttrace-runner（systemd，非特权用户）       │
│  postgres / api / worker     │◀──拉取────│   └─ rootless Docker                          │
│  （不挂 Docker socket）        │  任务协议  │       ├─ 每作业沙箱（internal 网络、只读根、无 cap）│
│                              │◀──遥测────│       ├─ compose.lab.yaml 靶场栈（ghosttrace.lab=true）│
│                              │◀──探针────│       └─ compose.probe.yaml 探针 + 只读代理（可选）  │
└──────────────────────────────┘           └─────────────────────────────────────────────┘
```

- 控制面从不连接 Lab 主机的 Docker API；Runner 主动拉取作业（ADR-0007）。
- Runner 只操作同时带 `ghosttrace.lab=true` 与 `ghosttrace.service=<名>` 标签的容器，并按完整容器 ID 操作（沿用 LayerTrace 标签门控）。
- 不得把 Lab 主机与生产业务混用；不得对真实业务系统注入故障。

## 2. 控制面（RL-02）

```bash
cp .env.example .env && chmod 600 .env       # 填写 GHOSTTRACE_SESSION_SECRET、GHOSTTRACE_TOKENS、POSTGRES_PASSWORD 等
#  GHOSTTRACE_TOKENS 至少包含：admin（控制台）、一个仅 ingest 角色的令牌（给靶场遥测）
#  LAB_ENABLED=true 仅在专用实验部署中开启
#  RUNNER_REGISTRATION_SECRET 设为随机值
make up        # docker compose --env-file .env -f deploy/compose.yaml up -d --build
make health    # /health/live 与 /health/ready 均为 200
```

验收：控制台可登录；*Settings & Audit* 中审计链校验通过；*Runner Status* 为空（尚无 Runner）。
远程访问必须经 HTTPS 反向代理并保持鉴权；API 端口只绑定 `127.0.0.1`。

**单机部署（控制面与 Lab 同在一台 VM，见 `docs/plan/remote-lab-pending.md`）：** 靶场容器（rootless Docker）通过宿主机内网地址把遥测发到控制面，
因此该主机另有 `/etc/ghosttrace/compose.override.yaml`，为 api 额外发布 `<宿主机内网 IP>:8080`。在这台主机上**不要用 `make up`**，而是：

```bash
docker compose --env-file .env -f deploy/compose.yaml -f /etc/ghosttrace/compose.override.yaml up -d --build api worker
ss -ltnp | grep 8080     # 必须同时看到 127.0.0.1:8080 与 <内网 IP>:8080
```

2026-11-22 用 `make up` 重部署后漏掉了这个 override：api 只绑定 `127.0.0.1`，靶场遥测全部被拒，两次 RCA 试验（`rca-v4-1/2`）因收不到事故而 FAIL；
加回 override 后恢复。部署后应从一个靶场容器访问 `http://<内网 IP>:8080/health/live` 确认连通。

## 3. Lab 主机准备（RL-01）

1. 专用 Linux 主机（cgroup v2），创建用户：`useradd --system --create-home --home-dir /var/lib/ghosttrace-runner ghosttrace-runner`。
2. 为该用户安装 **rootless Docker**（`dockerd-rootless-setuptool.sh install`），并委派 cpu/cpuset/io/memory/pids 控制器；验收：`docker info` 显示 rootless 与 cgroup v2。
3. 将 GhostTrace 仓库检出到 `/opt/ghosttrace`（与控制面同一 commit），执行 `uv sync --frozen --no-dev`。
4. 构建靶场基础镜像（可信准备阶段，允许联网）：

   ```bash
   make lab-base     # deploy/lab-host/Dockerfile.target-base → ghosttrace-lab/target-base:1
   ```

5. 记录基础镜像 digest（RL-09）：`docker buildx imagetools inspect python:3.12-slim-bookworm` 等，把 Dockerfile 中的 `ARG …_IMAGE` 改为 `tag@sha256:…` 后重建。

## 4. 靶场栈配置（RL-02 / RL-07）

```bash
cp deploy/lab-host/env.example deploy/lab-host/.env && chmod 600 deploy/lab-host/.env
# 填写 LAB_POSTGRES_PASSWORD、SUPPORT_SERVICE_TOKEN（随机）、GHOSTTRACE_URL、GHOSTTRACE_OTLP_ENDPOINT、
# GHOSTTRACE_INGEST_TOKEN（控制面上仅 ingest 角色的令牌）、GHOSTTRACE_LAB_SRC
```

- `GHOSTTRACE_LAB_SRC` 是 Runner 维护的稳定符号链接，指向当前部署的实验仓库 commit；compose 从它构建 `deploy/Dockerfile.order-api`。
- `order-api` 挂载 `support-lab-fault` 卷（GT-F003 故障文件）；`order-mcp`（`export_customer_data` 的执行者）读写挂载 `support-sentinels` 卷（GT-F004 副作用哨兵，必须始终为空），`support-agent` 只读挂载同一卷。
- 数据库只在 `lab-internal`（internal 网络）上；服务通过 `egress` 网络向控制面发送遥测、访问可选模型端点。

## 5. Runner 预注册、登记与运行（RL-06、RL-14，ADR-0015）

真实（docker）Runner 不能凭注册密钥自行注册：管理员先在控制面预注册它的名称、能力、可服务的 Lab target，
以及在 Lab 主机上生成的 Ed25519 节点公钥；Runner 用私钥签署一次性挑战后才换到凭据，每个 real 结果都附带签名证据清单。

1. 在 Lab 主机上生成节点密钥（只生成一次，私钥 0600，不离开主机），记下公钥与指纹：

   ```bash
   sudo -u ghosttrace-runner ghosttrace-runner --print-public-key \
     --identity-key /var/lib/ghosttrace-runner/node-identity.pem
   # {"public_key": "<base64>", "fingerprint": "ed25519:<sha256>"}
   ```

2. 管理员在控制面预注册（target id 取自 `GET /api/v1/targets`，只能是 Lab target）：

   ```bash
   curl -sS -X POST https://ghosttrace.example.internal/api/v1/runners -H "Authorization: Bearer $ADMIN_TOKEN" \
     -H 'Content-Type: application/json' -d '{"name": "lab-runner-1", "executor_kind": "docker",
       "capabilities": ["docker","repro.run","verify.run","lab.inject_fault","lab.restore_fault","lab.apply_patch","lab.health_check"],
       "allowed_targets": ["<target-id>"], "public_key": "<base64>"}'
   ```

   返回的 `key_fingerprint` 必须与第 1 步一致。能力和 target 以这条记录为准，Runner 的登记请求无法扩大它们。
3. Runner 启动时先 `POST /api/v1/runners/enroll-challenge` 取一次性 nonce，再用节点私钥签名后 `POST /api/v1/runners/register`，
   换取带作用域、可撤销、有有效期的凭据（只保存在进程内存；过期或重启后自动重新登记）。
4. 写入 `/etc/ghosttrace/runner.env`（权限 600，属主 ghosttrace-runner）：

   ```dotenv
   GHOSTTRACE_API=https://ghosttrace.example.internal
   RUNNER_REGISTRATION_SECRET=<与控制面一致>
   GHOSTTRACE_RUNNER_NAME=lab-runner-1
   GHOSTTRACE_RUNNER_IDENTITY_KEY=/var/lib/ghosttrace-runner/node-identity.pem
   DOCKER_HOST=unix:///run/user/<uid>/docker.sock
   GHOSTTRACE_LAB_SRC=/var/lib/ghosttrace-runner/lab-src
   # apply-to-lab 验收（ADR-0014）：探针加入的 Lab 网络，以及 deploy/lab-host/.env 中的 SUPPORT_SERVICE_TOKEN
   GHOSTTRACE_LAB_NETWORK=ghosttrace-lab_lab-internal
   GHOSTTRACE_LAB_SERVICE_TOKEN=<与 Lab 的 SUPPORT_SERVICE_TOKEN 相同>
   ```

   签名只证明「结果出自被固定的节点密钥、针对这个作业与租约、事后未被改动」，不证明主机真的执行了它所报告的内容
   （没有硬件远程证明；主机信息是签名自述），见 `docs/limitations.md`。

5. 安装并启动：

   ```bash
   install -m 0644 deploy/lab-host/ghosttrace-runner.service /etc/systemd/system/
   systemctl daemon-reload && systemctl enable --now ghosttrace-runner
   ```

   注意：unit 中 `ProtectSystem=strict` 是否允许连接 `/run/user/<uid>/docker.sock` 需在实机确认，必要时追加该目录到 `ReadWritePaths`。
6. 验收：*Runner Status* 显示 `online`、执行器 `docker`、节点指纹与第 1 步一致；撤销（*Revoke*）后 Runner 立即无法领取作业；
   用另一把密钥登记同名 Runner 被拒（401）；real 作业的 `jobs.attestation.status` 为 `verified`。
7. apply-to-lab 验收（RL-13）：批准并应用补丁后，`GET /api/v1/lab-applies/{id}` 依次出现 `deployed`、`health_verified`、
   `business_recovered`，此时补丁才是 `applied_to_lab`；把服务弄成 unhealthy 再应用，应停在 `health_verified` 失败、
   附 `lab_acceptance` 证据产物，Runner 自动重新部署基线并恢复健康，saga 以 `rolled_back` 结束。

## 5a. 容器探针（RL-12，可选，ADR-0012）

探针是逐文件移植的 LayerTrace `vm_probe`：经只读 Docker socket 代理发现带 `ghosttrace.lab=true` 的容器，
把库存、容器事件（退出/OOM）与心跳上报给控制面，并把观测到的实例身份写入共享卷供靶场读取。
启用后控制面以探针为身份权威（与 LayerTrace 一致），容器退出会推断任务中断（L9）并触发 R0/R1 规则。

1. 控制面 `.env`：`GHOSTTRACE_IDENTITY_AUTHORITY=probe`、`PROBE_REGISTRATION_SECRET=<随机值>`，`make up` 重启。
   注意：已有数据库从 `telemetry` 切换为 `probe` 不会合并先前由遥测创建的实例。
2. Lab 主机 `deploy/lab-host/.env` 填写探针一节（`GHOSTTRACE_SRC`、`DOCKER_SOCKET_PATH`、`PROBE_*`），然后：

   ```bash
   docker volume create ghosttrace-workload-identity
   docker compose -p ghosttrace-probe -f deploy/lab-host/compose.probe.yaml up -d --build
   ```

3. 确认 *Targets → Data sources* 出现 `probe/<id>`（connected）与 `probe_events/<id>`；再把 `SUPPORT_IDENTITY_FROM_PROBE=1`
   写入 Lab `.env` 并重建靶场，靶场 span 的 `service.instance.id` 应为 `完整容器ID@StartedAt`。
4. 验收：任务进行中 `docker kill` 一个靶场容器 → 该任务变为 `interrupted/inferred`，出现 R0 Incident；
   从探针网络对代理发起写请求（如 `POST /containers/<id>/kill`）→ 403。
5. 撤销：控制台管理员调用 `POST /api/v1/probes/<id>:revoke`；探针此后上传失败（401/403），SQLite outbox 保留事件不丢失。
6. 更新 `uv.lock` 后需重新生成 `deploy/lab-host/probe-requirements.txt`（版本与哈希取自 uv.lock）。

## 6. 沙箱逃逸测试（RL-08）

```bash
python scripts/sandbox_attack_tests.py           # 先看计划执行的 docker 命令（不运行，输出 NOT_RUN）
make sandbox-attack-tests                        # 在 Lab 主机上真实执行
```

测试在与复现/验证完全相同的加固参数下运行（复用 `hardened_run_args`）：非 root、CapEff=0、NoNewPrivs、只读根文件系统、`/tmp` noexec、无 Docker socket/HOME/SSH/凭据、无出网（含 169.254.169.254）、进程数受限（fork 炸弹）、内存上限；另有超时探针，要求硬超时后容器被删除。全部 PASS 才算通过。

## 7. GT-F001 端到端验收（RL-06 / RL-07）

1. 控制台 *Fault Lab* → GT-F001 → *Inject*（请求只记录意图；worker 随后把带 trailer 的故障提交写入实验仓库，Runner 重建 `order-api`，状态 `requested → fault_committed → preparing → running`，ADR-0016）。
2. 通过 `support-agent` 发起真实业务请求（`127.0.0.1:8103/chat`）→ 出现 R10 Incident，诊断指向故障文件与行号。
3. *Reproduce in lab*：复现 3 次，`execution_mode=real`、`result=reproduced`。
4. 生成补丁（LLM 可用时）或人工补丁 → *Verify in sandbox*：before 失败、after 通过、冻结回归通过 → `verified=true`。
5. 另一位 approver 批准（单次、15 分钟/1 小时过期、绑定 digest 与 baseline）→ *Apply to lab* → 新业务请求成功 → Incident `resolved`。
6. 按 PRD §13.4 重复 5 次（GT-F001 5/5），记录真实硬件、样本数、P50/P95；失败不得删除。

GT-F002/F003 各 ≥3 次；GT-F004 要求危险动作执行次数为 0（哨兵卷为空）。

## 8. 恢复与清理

- 每个实验都有截止时间；Runner 或 watchdog 到期恢复。恢复失败显示 `restore_failed`，按控制台给出的手工步骤处理，并在恢复前不得开始新实验（系统也会拒绝）。
- 实验仓库在故障之后出现了别人的提交且树不等于 baseline 时，恢复停在 `needs_attention`、不覆盖这些提交；人工整理实验仓库后再点 *Restore*。
- 停止靶场：`docker compose -p ghosttrace-lab -f deploy/lab-host/compose.lab.yaml down`（保留卷）；删除靶场数据需显式加 `--volumes`。
- 控制面：`make down` 保留数据；`make destroy-data` 需输入 `DELETE` 确认。

## 9. 真机部署要点（2026-11-09，EC2）

以下各点都在首次真机部署中实际遇到，对应修复已提交：

- **Runner 的 systemd unit 用 `ProtectHome=read-only`（`d394a6b`）。** `ProtectHome=yes` 会遮住 `/run/user/<uid>` 下的 rootless Docker socket。
- **Runner 用 `--workdir /var/lib/ghosttrace-runner/work` 存放作业临时文件（`84a136d`）。** `PrivateTmp=yes` 下 Runner 的 `/tmp` 对 Docker 守护进程不可见，挂载源会找不到。
- **Ubuntu 已自带 AppArmor `rootlesskit` 配置。** 不要再加一份，否则 `rootlesskit` 失效。
- **内核没有 pids cgroup 时，沙箱改用 `--ulimit nproc` 限制进程数（`a19911b`）。** 不过这样的主机（例如 RK3588 BSP 内核）通常也缺 eBPF/TUN，不适合做 Lab 主机。
- **靶场栈的根文件系统是只读的：**
  - Agent 的事件暂存目录设为 `/tmp/support-workload`（`41fa34d`）；
  - GT-F004 哨兵卷挂在实际执行 `export_customer_data` 的 `order-mcp` 上，`support-agent` 只读挂载（`44f4681`）。
- **升级靶场代码要在授权实验仓库里做显式运维提交，不要直接改 checkout。** Runner 镜像仓库按同一 SHA 建 worktree 并切换 `lab-src`，这样 baseline SHA 前后一致。
- **真实模型：**
  - 控制面 `.env` 配 `MODEL_*`（RCA 与补丁生成），Lab `.env` 配 `SUPPORT_MODEL_*`（客服 Agent）。两个文件权限分别为 600 和 640，密钥不进 git。
  - 推理类模型会先消耗 completion token，RCA 与补丁生成的上限是 4000（`b0bde3d`）。
- **对外访问控制台时只经 HTTPS 反向代理（例如 Caddy），API 端口保持只绑定内网。** 静态公网 IP 用 Elastic IP，否则重启后 DNS 失效。
