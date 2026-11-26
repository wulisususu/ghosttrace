# B / R12：support-agent `/health` 真实恢复验证（2026-11-26，负责人授权）

> Kiro IDE。脚本见 `r12.sh`，执行于主机 `/var/lib/ghosttrace-evidence/r12-20261126T041809Z/`，本目录是它的拷贝。按现行恢复规则和门禁执行，没有新增或改动任何规则，也没有手工写库。

| 步骤 | 结果 |
|---|---|
| 预检 | 进行中实验 0；`ghosttrace-lab-support-agent-1` 已运行 2 天；agent 的模型配置项都在（只列出键名） |
| 处理前 | 告警 `9c5687b7`（R12）`firing`，annotations 只有 `event_type: http.unavailable`；事故 `e26ca776` 为 `open / detected`，row_version 1；最后一次 `/health` 服务端 span 停在 2026-11-09 |
| 请求（04:18:09Z） | 用一次性容器发 `GET http://support-agent:8103/health`：网络 `ghosttrace-lab_lab-internal`，uid 10001，`--cap-drop ALL`，`--read-only`，不带任何凭据。返回 `200 {"service":"support-agent","model":"available","security":{"provider":"aegis_in_process","status":"available","registry_tools":4},"telemetry":{"task_events":true,"otlp":true}}` |
| 遥测 | support-agent 的服务端 span `7a3c7300`：`/health`、HTTP 200、04:18:10.737Z |
| 告警（10 秒内） | `resolved`，ends_at 04:18:10.737Z，`recovery_operation=route:/health`，`recovery_service=support-agent`，`recovery_event_id=7a3c7300`。关闭它的是同一服务、同一操作、在告警开始之后的成功 |
| 门禁（约 60 秒） | 04:19:10.787Z 事故状态为 `resolved / resolved`，row_version 2 |
| 转换 | `detected → resolved`，actor `ghosttrace:recovery`，理由「recovered without a repair: alerts resolved by successes of their own operations; stable window passed, sources fresh」。basis 记录了该告警、`recovery_event_id`、`recovery_operation`，以及 `duration_seconds=1455739`（从 11-09 开始约 16.8 天） |
| 审计 | 只新增 1 行：seq 2090 `ghosttrace:recovery incident.transition e26ca776 resolved`；审计链校验 ok（2090 行） |
| 新的 R12 | 0 条 |

这是一次「没有修复的恢复」：服务早已正常，只是自 11-09 以后再没人请求过 `/health`，所以告警一直没关。它不计入修复，也没有补丁。
