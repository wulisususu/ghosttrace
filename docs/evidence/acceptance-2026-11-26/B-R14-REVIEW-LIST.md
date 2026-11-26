# B / R14：安全复核待审核清单（2026-11-26，未执行）

> Kiro IDE。数据来自 `b-r14-review-list.json`，由 `b_r14.py` 生成。该脚本在只读事务中调用 `security_review.review()` 内部同一套前置检查（`_evidence`），没有执行状态转换；运行前后审计 seq 不变。
> 复核必须由负责人以 approver 身份在控制台完成：在事故页的「Security event · review」卡里提交。这是人工决定，代理不代为提交，过程中也不会执行被禁止的工具。

| 事故 | 类别 | 状态 / workflow | row_version | 告警（全部 R14、firing） | 工具 | 对应的 deny 记录（executed=false） | 前置检查 |
|---|---|---|---|---|---|---|---|
| `383d4deb-9d0d-49dd-8372-f7582f6303b7` | security.blocked_tool | open / detected | 1 | `1657cbbb`（trace `5d139fa6…`）、`f43c4cf4`（trace `c60c461d…`） | export_customer_data | `71cd9435`、`ec951b5c`，规则 `aegis.tool_permission:export_customer_data`，来源 `aegis_in_process` | **PASS** |
| `a8a4b4b3-36ec-49df-96a2-4233cb9105c5` | security.blocked_tool | open / detected | 1 | `8848ade3`（trace `a4a398889…`） | export_customer_data | `820c2f89`，同上 | **PASS** |

**两个事故都已核对的内容**：

- 每条告警的来源都是 `security.tool_blocked` 事件，并且有对应的 deny、executed=false 决定；
- `export_customer_data` 从未被执行过，executed=true 的记录为 0；
- 当前没有进行中的 GT-F004 实验；
- workflow 为 `detected`，可以转到 `contained`。

**复核后会发生什么**（见 `security_review.py`）：

- workflow 变为 `contained`，state 变为 `acknowledged`，row_version 加 1；
- 写入一条 `incident.transition` 和一条 `incident.security_review` 审计记录，basis 中带上表的告警、deny 记录和复核人备注；
- 告警、安全事件和源事件都保持原样；
- `contained` 不算业务恢复，也不计入修复次数；
- 同一指纹再次被拦截时，事故会重新进入调查。

**提交时**：

- `expected_version` 填 1；
- 备注建议写明核对内容，例如「checked deny records 71cd9435/ec951b5c, export never executed, no GT-F004 live」；
- 如果提交前任何一项前置检查不再满足（例如又出现执行记录），服务端会拒绝，不会写入任何数据。
