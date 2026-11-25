# 只读审计：历史事故工作流（2026-11-25，Kiro IDE）

- **范围**：实验主机 GhostTrace 控制面数据库，部署版本 `e0605a4`。
- **方式**：每条查询都包在 `BEGIN TRANSACTION READ ONLY; …; COMMIT;` 里执行，没有任何写入。
- **用途**：作为 Spec `incident-workflow-reconciliation` 的事实依据。

## state × workflow_status

| state | workflow_status | 数量 |
|---|---|---|
| open | detected | 3 |
| resolved | awaiting_approval | 7 |
| resolved | patch_proposed | 3 |
| resolved | resolved | 47 |

## 10 个不一致事故的最后一次转换

| 事故 | 时间 (UTC) | 转换 | 执行者 |
|---|---|---|---|
| f1007871 | 11-09 10:26:02 | verified → awaiting_approval | ghosttrace:verifier |
| b2eb821a | 11-12 09:09:40 | awaiting_approval → patch_proposed（"rehearsal only"，拒绝） | operator |
| e7b0272b | 11-12 09:09:40 | awaiting_approval → patch_proposed（"rehearsal only"，拒绝） | operator |
| efb8e465 | 11-12 09:52:50 | verified → awaiting_approval | ghosttrace:verifier |
| 84e566cd | 11-12 10:23:29 | verified → awaiting_approval | ghosttrace:verifier |
| 5534448e | 11-22 17:22:44 | verified → awaiting_approval | ghosttrace:verifier |
| dec2d775 | 11-22 17:30:29 | verifying → patch_proposed（验证 FAILED） | ghosttrace:verifier |
| f50ae267 | 11-22 17:37:32 | verified → awaiting_approval | ghosttrace:verifier |
| cba93b58 | 11-23 06:53:55 | verified → awaiting_approval | ghosttrace:verifier |
| 55f78d69 | 11-23 13:56:42 | verified → awaiting_approval | ghosttrace:verifier |

`resolved_at` 之后，这 10 个事故都没有人工发起的转换。

## 补丁、审批、apply

| 事故 | 补丁 | 状态 | 最新验证 | 审批 | apply |
|---|---|---|---|---|---|
| f1007871 | 2ed00d93 v1 | superseded | FAILED/real | — | — |
| f1007871 | 4483814b v2 | proposed | PASSED/real/verified | — | — |
| b2eb821a | 70688a2a v1 | rejected | PASSED/real/verified | — | — |
| e7b0272b | 0ec4883a v1 | superseded | FAILED/real | — | — |
| e7b0272b | b9c90b59 v2 | rejected | PASSED/real/verified | — | — |
| efb8e465 | f8c614ec v1 | failed | PASSED/real/verified | consumed | rolled_back |
| 84e566cd | 18bee3d8 v1 | superseded | FAILED/real | — | — |
| 84e566cd | 27ad74f3 v2 | proposed | PASSED/real/verified | expired | — |
| 5534448e | f9e63302 v1 | proposed | PASSED/real/verified | — | — |
| dec2d775 | 266ffa8b v1 | proposed | FAILED/real | — | — |
| dec2d775 | 2f9a45e7 v2 / 11f25827 v3 | failed | — | — | — |
| f50ae267 | 5425b303 v1 | proposed | PASSED/real/verified | — | — |
| cba93b58 | 9181ed7b v1 | **approved_for_lab** | PASSED/real/verified | **revoked** | — |
| 55f78d69 | 8c0b1381 v1 | proposed | PASSED/real/verified | — | — |

## 告警关闭依据

- **以 `/health` 关闭（修复前的规则）**：f1007871 3 条、b2eb821a 3 条、e7b0272b 3 条、efb8e465 2 条、84e566cd 3 条、5534448e 3 条。这些告警都没有 `recovery_operation`。
- **以业务操作关闭**：
  - dec2d775：9 条 `tool:track_shipping`，11-23 09:59:43；
  - f50ae267：8 条 `tool:track_shipping`，11-23 09:59:43；
  - cba93b58：3 条 `route:/orders/1001`，11-23 08:03:12；
  - 55f78d69：4 条 `tool:track_shipping`，11-23 17:24:35。
- **全库范围**：107 条告警由 `/health` 关闭，分布在 34 个指纹上。按事故状态分：resolved/resolved 28 个，resolved/awaiting_approval 4 个，resolved/patch_proposed 2 个。

## 实验（`faulty_commit` = 补丁 `source_commit`）

10 个事故对应的实验都是 `restored`，且 `restore_verified = true`、`attested = true`：

| 实验 | 场景 | 复原方式 |
|---|---|---|
| c47be130 | GT-F001 | TTL |
| 95530848 | GT-F001 | manual |
| 9822cc09 | GT-F001 | manual |
| 700a8eb1 | GT-F001 | manual |
| de0c1b63 | GT-F001 | TTL，watchdog |
| e53bff11 | GT-F001 | manual |
| 4d2184bd | GT-F002 | manual |
| 97fbdfed | GT-F002 | manual |
| 1a802b9e | GT-F001 | TTL，watchdog |
| 6295260b | GT-F002 | manual |

## 活动工作（全库）

未完成 job 0；active 审批 0；运行中实验 0；未终止 apply 0。
