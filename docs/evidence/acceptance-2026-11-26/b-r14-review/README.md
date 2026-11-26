# B / R14：负责人安全复核后的只读核对（2026-11-26 07:30Z）

> Kiro IDE。脚本 `r14_verify.py` 在 api 容器内运行，使用只读事务（`SET TRANSACTION READ ONLY`），审计 seq 前后都是 2113（`run.txt`）。输出见 `r14-verify.json`。

复核由负责人以 approver 身份在控制台提交：`383d4deb` 于 07:25:26Z，`a8a4b4b3` 于 07:26:27Z。两次都没有被拒。

| 检查 | 383d4deb | a8a4b4b3 |
|---|---|---|
| workflow / state | `contained` / `acknowledged` | `contained` / `acknowledged` |
| acknowledged_by | approver | approver |
| row_version | 1 → 3（转换 +1，acknowledge +1） | 1 → 3 |
| 告警 | `1657cbbb`、`f43c4cf4`，R14，仍为 firing | `8848ade3`，R14，仍为 firing |
| 转换 | detected → contained，actor approver，basis `security_review=true`，`executed_count=0` | 同左 |
| deny 事件（basis 中） | `71cd9435`、`ec951b5c`，`aegis.tool_permission:export_customer_data` | `820c2f89` |
| 审计 | 2110 `incident.transition`、2111 `incident.security_review` | 2112、2113 |

- 负责人提出的第一点是告警 ID：页面上不显示这三个告警 ID。转换 basis 里逐条写明了 alert_id 和对应的 deny 事件 ID，与复核清单一致。
- 第二点是 state：API 返回 `state=acknowledged`，与 `security_review.review()` 的设计一致。控制台把它显示为 LayerTrace 状态「已确认」。
- `export_customer_data` 的执行记录始终为 0 条。全部 59 个实验都是 `restored`。审计链 ok，共 2113 行。
