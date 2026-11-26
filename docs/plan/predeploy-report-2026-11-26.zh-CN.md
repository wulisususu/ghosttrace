# 部署前检查报告（2026-11-26）

> Kiro IDE。对应负责人第四阶段第 1–5 项。**正式数据库迁移和实验主机部署都没有执行，等待负责人确认。**

## 1. `main` 与 CI

| 项 | 结果 |
|---|---|
| `3eb5e73` CI | 45741183169，全部 success；随后 `integration/2026-11-26` 快进合并到 `main`，没有 rebase、没有 force push |
| 剩余写接口修复 `8bd5777` | 分支 CI 45743931762，全部 success；快进合并到 `main` |
| 发布版本 | **`main` = `8bd5777`**：pytest 793、sandbox 策略 22、Vitest 79、Playwright 103（均取自 CI 日志）；ruff、mypy、typecheck、build、ledger、secret scan、依赖审计通过 |

## 2. 剩余 23 个写接口

分类表在 `.kiro/specs/transaction-commit-before-response/requirements.md`「第二轮分类」，证据在 `docs/evidence/p0-commit-2026-11-26/`。只要 GhostTrace 自带的客户端在收到 2xx 后依赖这次写入，就修复：

- **修复 14 个**（12 个函数）：
  - 遥测 3 个、探针 events 和 inventory：客户端收到 ACK 后删除 spool；
  - runner 和探针注册：拿到凭证后立即使用；
  - runner 和探针吊销：响应报告已吊销，但旧凭证在提交前仍然有效；
  - identities 重关联：带幂等 key。
- **复现**：修复前有 4 个测试失败：
  - 提交失败时事件批仍被 ACK 为 202；
  - enroll-challenge 之后紧接着 register 返回 401；
  - 吊销之后旧凭证仍能 claim；
  - 路由守卫失败。

  修复后 9/9 通过。
- **不改 6 个**：`security/decide`（系统内没有调用方，R14 不依赖它写的行）、runner provision、runner 和探针心跳（共 3 个路由）、targets。另有 3 个路由不访问数据库。

## 3. 复用比例

负责人接受全仓 57.6 %、核心 65.1 % 的比例，已记入 ADR-0018、任务 27.1、`upstream-integration.md` 和 limitations，没有为调整比例改动任何代码。任务 27 中的其他决定仍然待定。

## 4. 部署准备（实验主机，证据在 `docs/evidence/predeploy-2026-11-26/`）

| 项 | 结果 |
|---|---|
| 空闲 | 进行中实验 0，未完成任务 0，未完成 lab apply 0 |
| 备份 | `ghosttrace-20261126T024157Z.dump`，SHA-256 `211f8136…f730971`，0600 |
| 备份有效性 | 在独立临时库 `pg_restore` 成功。30 张表中 26 张逐行一致，审计链末尾（seq 2088）一致。其余 4 张的差异已确认来自备份之后的遥测和心跳 |
| 0005 | 在临时库上依次 upgrade、downgrade、upgrade，数据逐表不变；降级能恢复 0004 的取值集合；存在 `contained` 事故时降级被拒绝 |
| 发布镜像 | 从 `8bd5777` 构建成功（29 秒）。e0605a4 到 8bd5777 之间依赖和 `deploy/` 没有变化，只新增迁移 0005 |
| 回滚镜像 | 当前镜像另外打上标签 `ghosttrace:rollback-e0605a4` |
| 资源 | 内存可用约 2.1 GiB，根分区可用 20 GiB |

## 5. 正式部署方案（待确认）

前提：负责人确认；再次确认空闲；在迁移**之前**重新执行一次 `pg_dump` 并记录 SHA-256。上面那份备份是演练用的，此后生产库还在写入。

1. **检出**：`git -C /opt/ghosttrace checkout --detach 8bd5777`。提交已作为 `refs/remotes/release/main` 存在主机上。如果有本地改动，checkout 会失败，此时停止。
2. **Runner 依赖**：`uv sync --frozen --no-dev`（依赖没有变化，预期不安装任何包）。
3. **控制面**：严格按 runbook 的单机流程执行：

   ```bash
   docker compose --env-file .env -f deploy/compose.yaml \
     -f /etc/ghosttrace/compose.override.yaml up -d --build api worker
   ```

   `migrate` 服务会执行 0005。这一步就是**正式数据库迁移**。
4. **Runner**：`systemctl restart ghosttrace-runner`。
5. **验收**：
   - `migrate` 退出码 0，`alembic_version` 为 0005；
   - api healthy，`/health/live` 和 `/health/ready` 都返回 200；
   - `ss -ltn` 中 8080 必须同时有 `127.0.0.1` 和内网 IP 两条监听；
   - worker 日志没有错误；
   - `lab-runner-1` online、心跳更新；
   - 在靶场容器内访问 `http://<内网 IP>:8080/health/live`，确认遥测端口连通；
   - 审计链 `verify` 为 ok。
6. **记录**：部署后的提交号、镜像 ID，以及上述每一项检查的输出。

## 6. 回滚方案

**R1 应用回滚**（部署后发现问题，且还没有任何事故进入 `contained`）：

1. 用发布镜像执行 `alembic downgrade 0004`。临时库已验证：数据不变；存在 `contained` 事故时会拒绝降级。
2. `docker tag ghosttrace:rollback-e0605a4 ghosttrace:dev`。
3. 检出 `e0605a4`，执行 `uv sync --frozen --no-dev`。
4. 带 override 执行 `up -d --no-build api worker`。此时 `migrate` 会以 0004 为 head 运行，不做任何改动。
5. 重启 runner，按第 5 节的检查重新验收。

**R2 数据回滚**（数据库损坏时）：

1. 停掉 api 和 worker。
2. 用部署前的新备份执行 `pg_restore --clean`。这是破坏性操作，只在负责人明确同意后执行。备份有效性已在临时库验证。

**已验证**：备份能恢复；0005 的升级、降级、再升级都可行；回滚镜像已保留；发布镜像能构建。
**未验证**：在生产上实际切回旧镜像。这需要停机，没有演练。

## 7. 部署后验收（逐项授权）

| 项 | 要求 |
|---|---|
| A | 只生成 dry-run 报告交负责人审核；实际协调另行授权 |
| B | R12 真实恢复验证（`/health` 请求）和 R14 安全复核都会写状态，需另行授权 |
| C | 线上评委只读验收，令牌通过环境变量提供 |
| D2 | 执行前提交环境变更和回滚方案（`d2-plan.md` 按 `8bd5777` 更新），等授权 |
| 冒烟 | GT-F001、GT-F002、GT-F004 真实冒烟，每个实验都要完整恢复 |
| 审计 | 审计链完整性校验 |

## 8. 文档

本次更新了以下文档：

- `development-progress.md` 补上 11-12 至 11-26 的汇总：发布版本、CI 和测试数，历史分支的测试数原样保留；
- ADR-0018；
- P0 spec 的第二轮内容；
- limitations。

RL 状态没有变化，RL-04、RL-05、RL-12 仍是 NOT_RUN。
