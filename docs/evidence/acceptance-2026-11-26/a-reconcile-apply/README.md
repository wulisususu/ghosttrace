# A：历史事故协调执行记录（2026-11-26 06:07Z，负责人授权）

> Kiro IDE。脚本见 `a_exec.py`，执行于实验主机 `/var/lib/ghosttrace-evidence/reconcile-20261126/`，本目录是它的拷贝。所有操作都走 GhostTrace 自己的 API。令牌只在进程内从 `.env` 读取，没有打印，也没有写入文件。脚本会检查每个响应里都不包含令牌。

## 执行顺序与结果

| 步骤 | 结果 |
|---|---|
| 执行前审计 seq | 2090 |
| 1. 重新读取计划（operator，`GET /reconciliation/incidents`） | `plan_digest` = `sha256:b3a17d4c4b1de47954440344d73bab6d0be6153b3f8106ad29e4587695127902`，与负责人审核的完全一致。计数：resolved 2、cancelled 6、跳过 2、补丁回到 proposed 1（`plan-before.json`）。digest 不一致时脚本会立即停止 |
| 2. 执行计划（admin，`POST /reconciliation/incidents:apply`，带完整 digest 和 Idempotency-Key） | HTTP 200，8 个事故、1 个补丁（`apply-response.json`）。服务端在行锁下重新计算计划，只有 digest 相同才会写入 |
| 3. 执行后的计划 | 只剩 `dec2d775` 和 `f50ae267` 两个跳过项（`plan-after-apply.json`） |
| 4. 人工取消 `dec2d775`（operator，`POST /incidents/{id}/transitions`，`to_status=cancelled`，`expected_version=6`） | HTTP 200，`patch_proposed → cancelled`，row_version 7 |
| 5. 人工取消 `f50ae267`（`expected_version=7`） | HTTP 200，`awaiting_approval → cancelled`，row_version 8 |
| 6. 最终计划 | 空：没有待协调的事故，也没有待回退的补丁（`plan-final.json`） |
| 7. 审计链（`GET /audit/integrity`） | `ok: true`，2102 行，没有被篡改的行（`audit-integrity.json`） |

## 审计新增 12 行（`audit-new.txt`，seq 2091–2102）

| seq | actor | 动作 | 对象 | 结果 |
|---|---|---|---|---|
| 2091、2093、2094、2096、2097、2098 | `ghosttrace:reconcile` | incident.transition | 5534448e、84e566cd、b2eb821a、e7b0272b、efb8e465、f1007871 | cancelled（RH） |
| 2092、2095 | `ghosttrace:reconcile` | incident.transition | 55f78d69、cba93b58 | resolved（RB） |
| 2099 | `ghosttrace:reconcile` | patch.reconciled | 9181ed7b | proposed |
| 2100 | `admin` | reconcile.applied | `sha256:b3a17d4c…` | applied |
| 2101、2102 | `operator` | incident.transition | dec2d775、f50ae267 | cancelled |

## 处理后的状态（`incidents-after.txt`、`patch-9181ed7b.txt`）

- **RH 6 个**：state 仍为 `resolved`，workflow 改为 `cancelled`，没有声称业务恢复。
- **RB 2 个**：workflow 改为 `resolved`，转换 basis 写明是谁的改动（`55f78d69` 为 natural，`cba93b58` 为 other_run）。
- **人工取消的 2 个**：workflow 改为 `cancelled`，没有标为 resolved。理由原文见 `cancel-*.json`，明确记录了三点：
  - 历史恢复证据不合格：哪些告警被其他工具或其他服务的成功关闭，以及关闭它们的事件 `1c8ae048`，发生在 ADR-0017 修复之前；
  - GT-F002 实验 `4d2184bd` 和 `97fbdfed` 已经验证复原并签名；
  - 修复流程不再需要。
- **补丁 `9181ed7b`**：`proposed`，version 1，row_version 3。
- `state=resolved` 但 workflow 尚未结束的事故：0 个。
- 告警、恢复证据、实验和补丁的历史行都没有改动。所有变化都以新的转换记录和审计记录追加。
