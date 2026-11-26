# 部署前准备证据（2026-11-26，实验主机，负责人授权的准备步骤）

> Kiro IDE 会话。生产数据库只做读取和 `pg_dump`。恢复和迁移演练都在独立的临时容器 `gt-restore-drill` 上进行，该容器位于 internal 网络、不发布端口，演练结束后已删除。正在运行的 api、worker、runner 和 compose 都没有改动。

## 空闲确认（02:41:57Z）

`idle.txt`：进行中实验 0，未完成任务 0。更早一次只读查看（02:40:27Z）还显示：未完成的 lab apply 0，alembic `0004`，数据库 232 MB，审计 2088 行，runner `active`，8080 有两条监听，检出 `e0605a4`、无本地改动。

## 备份

- 文件：`/var/backups/ghosttrace/ghosttrace-20261126T024157Z.dump`，`pg_dump -Fc`，22,119,340 字节，权限 0600。所在目录 0700，属主 root。
- SHA-256：`211f813608dafd71a310b31e3f05348458f0f5b0aae93fe0a22abaf48f730971`（`ghosttrace-20261126T024157Z.dump.sha256`）。
- 备份时的 alembic 版本：`0004`（`alembic-prod.txt`）。

## 恢复演练（`backup.log`、`diff.txt`）

用生产库同一镜像（`postgres@sha256:5660c2cb…`）起临时实例，`pg_restore --exit-on-error` 退出码 0。

| 检查 | 结果 |
|---|---|
| 表集合 | 30 张表，与生产一致 |
| 逐表行数与内容摘要（每行 `md5(row::text)` 排序后再取 md5） | 26 张表完全一致。其余 4 张（`events`、`resources`、`runners`、`source_statuses`）有差异：备份之后生产库仍在接收遥测和 runner 心跳。`events` 多出 2 行，其余 3 张行数相同、内容不同（最近时间戳更新） |
| 审计链末尾 | 恢复库与生产库都是 seq 2088，`row_hash` 都是 `1ddb7ffc…`，完全一致 |

上述 4 张表的差异已用只读查询确认：备份开始后，生产库新增了 19 条事件，3 个资源的 `last_seen` 被更新，`lab-runner-1` 的心跳时间更新到 02:44:47Z，otel 来源状态更新到 02:44:42Z。差异全部来自备份之后的正常写入，不是备份缺失。

## 0005 演练（`drill0005.log`、`ck-*.txt`）

迁移由发布版本 `8bd5777` 的镜像执行。镜像从实验主机仓库中该提交的 `git archive` 构建，标签 `ghosttrace:release-8bd5777`，镜像 `sha256:43828b6f…`，构建 29 秒；compose 不使用这个标签。对象只有临时库。

| 步骤 | 结果 |
|---|---|
| 恢复后 | 版本 0004；`ck_incidents_incident_workflow` 有 12 个取值 |
| upgrade head | 版本 0005，约束增加 `contained`，共 13 个取值 |
| downgrade 0004 | 版本 0004，取值恢复为原来的 12 个。约束文本只在 PostgreSQL 的括号格式上与原文不同 |
| upgrade head | 版本 0005，约束与第一次 upgrade 完全一致 |
| 数据 | 三次迁移后，29 张业务表（不含 `alembic_version`）的行数和内容摘要都与恢复后的状态逐表一致 |
| 降级保护 | 在临时库把 1 个事故设为 `contained` 后，downgrade 被拒绝（`incident(s) are 'contained'`），版本保持 0005 |

`drill0005.log` 中的 `column "created_at" does not exist` 来自第一次脚本的降级保护步骤，那一步用错了列名。改用 `first_seen` 后重跑通过，见日志末尾。

## 回滚准备

当前运行的镜像 `e05478c866f6` 已另外打上标签 `ghosttrace:rollback-e0605a4`（`ghosttrace:dev` 不变）。备份文件保留在主机上，不进 git，不离开主机。
