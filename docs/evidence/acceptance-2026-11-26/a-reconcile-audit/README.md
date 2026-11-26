# A：dec2d775 / f50ae267 只读证据核查（2026-11-26，负责人方案 (b)）

> Kiro IDE 会话。所有查询都在 api 容器里执行，事务的第一条语句是 `SET TRANSACTION READ ONLY`，最后回滚。每次运行前后审计 seq 都是 2089，没有写入。
> 脚本：`a_audit.py`（每条告警的失败操作、关闭事件和证据分类）、`a_audit2.py`（故障时段的实验及其复原证据，以及同一操作后续的服务端成功）、`a_audit3.py`（调用方告警在同一 trace 里的关联成功）、`a_plan.py`（重新生成计划）。
> 判定标准沿用负责人的要求：**其他工具的成功不算本工具的恢复证据。**另外沿用 ADR-0017 修订：调用方的告警，只认同一服务对同一工具上报的成功，并且同一 trace 里要有该工具 2xx 的服务端 span。

## 共同事实

- 两个事故都是 GT-F002（MCP 配置故障，`dependency.connection_refused`）在 2026-11-22 运行时产生的：
  - `dec2d775`：首次出现 17:28:53，对应实验 `4d2184bd`（17:28:42 注入，17:32:56 结束）；
  - `f50ae267`：首次出现 17:36:01，对应实验 `97fbdfed`（17:35:50 注入，17:37:52 结束）。
- **实验复原证据**：两个实验都是 `restored`、`execution_mode=real`、`restore_verified=true`，复原证据带 `attested`。检查项依次为：
  - `deployed`：复原提交 `bae319a6`、`34bf3920`，镜像已构建并运行；
  - `config_applied`：3 个键，没有缺失；
  - `health`：`stable_running`，重启次数 0。
  也就是说，故障在 17:33 和 17:38 前后已经由经过验证的复原移除。
- **关闭事件**：两个事故的**全部 17 条**告警都在 2026-11-23 09:59:43 被同一个事件 `1c8ae048` 关闭。该事件是 `order-mcp` 上 `track_shipping` 的服务端 span（HTTP 200，trace `0b58b620…`），发生在 GT-F002 run 1 的 lab apply（`business_recovered`，09:59:20 创建）期间。

## 逐条核查：12 条有效，5 条无效

| 事故 | 告警 | 规则 | 失败的操作（服务 / 工具） | 关闭它的事件 | 判定 |
|---|---|---|---|---|---|
| dec2d775 | 923c7ff7、30cbc259、d76e3771 | R11 | order-mcp / track_shipping | `1c8ae048`：order-mcp / track_shipping 服务端 200 | 有效：同一服务、同一操作，发生在告警开始之后 |
| dec2d775 | 1aa92f6f、e26db3f7、17514d42 | R3 | order-mcp / track_shipping | 同上 | 有效 |
| dec2d775 | **b5facc1f**（R11）、**edd25396**（R3） | R11 / R3 | order-mcp / **get_order** | `1c8ae048`：**track_shipping** | **无效：用的是其他工具的成功。**`get_order` 自己第一次有效的服务端成功是 2026-11-24 01:22:46（`e1b9a5d8`），晚于关闭时间 |
| dec2d775 | **ccb85be0** | R3 | **support-agent** / track_shipping（调用方） | `1c8ae048`：**order-mcp** 的服务端 span | **无效：是另一个服务（工具服务端）的成功，调用方自己没有上报成功。**调用方第一次关联成功（`tool.succeeded` `23204f32`，同一 trace 里有 order-mcp 200）是 2026-11-23 12:36:17，晚于关闭时间 |
| f50ae267 | 2df122ef、3dcfc055、922ba91c | R11 | order-mcp / track_shipping | `1c8ae048` | 有效 |
| f50ae267 | f20e206b、09bf6277、dfd4dcb4 | R3 | order-mcp / track_shipping | `1c8ae048` | 有效 |
| f50ae267 | **bbd2fa32**、**2aba1854** | R3 | **support-agent** / track_shipping（调用方） | `1c8ae048`：order-mcp 的服务端 span | **无效**，原因同 ccb85be0；调用方的关联成功同样到 11-23 12:36:17 才出现 |

`recovery_evidence` 的分类与上表一致：`dec2d775` 6 条 business、3 条 other，`f50ae267` 6 条 business、2 条 other。这 5 条无效关闭，就是 ADR-0017 修订（2026-11-24）修掉的两种缺陷：子告警随主告警连带关闭，以及调用方告警被工具服务端的 span 关闭。它们发生在修复之前，记录本身保持原样。

## 结论与重新生成的计划

- 这两个事故的告警关闭记录中，有 5 条不是本操作的业务成功，因此**不能作为 RB 协调为 resolved**。计划仍把它们列为「需要人工判断」并跳过，与上一版相同。
- 后来出现的有效成功（11-24 的 `get_order` 服务端成功，11-23 12:36 的调用方关联成功）**不是**关闭这些告警的记录。拿它们当恢复证据，等于改写已记录的关闭，所以不采用。
- 重新生成的计划（`a_plan.json`，2026-11-26T04:15:38Z）：`plan_digest` 仍为 `sha256:b3a17d4c4b1de47954440344d73bab6d0be6153b3f8106ad29e4587695127902`。记录没有变化，所以 digest 与部署后生成的那一版相同。
  - cancelled 6：`f1007871`、`b2eb821a`、`e7b0272b`、`efb8e465`、`84e566cd`、`5534448e`（RH）；
  - resolved 2：`55f78d69`（natural）、`cba93b58`（other_run）；
  - 跳过 2：`dec2d775`、`f50ae267`；
  - 补丁 `9181ed7b` 回到 proposed（审批全部已 revoked）。
- 这两个事故的去向留给负责人决定：
  - 一种做法是维持现状，只在报告中说明；
  - 另一种做法是由负责人通过普通的人工转换接口，以「无法用有效证据确认恢复」为理由改为 `cancelled`。`patch_proposed` 和 `awaiting_approval` 都允许转到 `cancelled`。这属于人工决定，不属于协调计划。
